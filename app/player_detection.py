"""Finds which media players are installed on this PC.

StreamGaffer only shows players that are actually here, so nobody has to
wade through settings for programs they do not use. A player is found, in
this order, from:

1. a folder the user typed in by hand (always wins),
2. the usual install folders,
3. what Windows itself records (the "uninstall" list and App Paths),
4. a wider search of the PC's drives - only ever run after the user asks
   for it, and remembered afterwards.

Only a fixed list of known program names is ever accepted or run. A folder
the user types is searched for those names; it is never taken as "run this".
"""

import json
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from app.file_version import read_file_version
from app.product_identity import user_data_root

try:  # Windows only; the tests pass their own stand-in.
    import winreg
except ImportError:  # pragma: no cover
    winreg = None


SOURCE_MANUAL = "manual"
SOURCE_DEFAULT = "default"
SOURCE_WINDOWS = "windows"
SOURCE_SEARCH = "search"


class PlayerLocationError(ValueError):
    """The folder the user typed in cannot be used; the message says why
    in plain words."""


@dataclass(frozen=True)
class PlayerDefinition:

    identifier: str
    name: str
    executables: tuple
    # (environment variable, folder under it)
    folders: tuple
    uninstall_names: tuple = ()
    # "player" is a program people watch in. "server_client" is the desktop
    # app of a media server (Jellyfin, Emby, Plex), which can also be used
    # from a browser or another device, so it never has to be installed here.
    kind: str = "player"
    # (major, minor, patch). An older install is found but flagged: it is
    # present, yet StreamGaffer cannot work with it.
    minimum_version: tuple | None = None


_PROGRAM_FILES = ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")


def _under_program_files(*parts):

    return tuple((root, "\\".join(parts)) for root in _PROGRAM_FILES)


PLAYERS = (
    PlayerDefinition(
        "stremio",
        "Stremio",
        ("stremio-shell-ng.exe",),
        (("LOCALAPPDATA", "Programs\\Stremio"),),
        ("Stremio",),
    ),
    PlayerDefinition(
        "nuvio",
        "Nuvio",
        ("Nuvio.exe",),
        _under_program_files("Nuvio")
        + (
            ("LOCALAPPDATA", "Programs\\Nuvio"),
            ("LOCALAPPDATA", "Nuvio"),
        ),
        ("Nuvio",),
    ),
    PlayerDefinition(
        "mpc-hc",
        "MPC-HC",
        ("mpc-hc64.exe", "mpc-hc.exe"),
        _under_program_files("MPC-HC")
        + _under_program_files("K-Lite Codec Pack", "MPC-HC64"),
        ("MPC-HC", "Media Player Classic - Home Cinema"),
        "player",
        (2, 8, 2),
    ),
    PlayerDefinition(
        "mpc-be",
        "MPC-BE",
        ("mpc-be64.exe", "mpc-be.exe"),
        _under_program_files("MPC-BE") + _under_program_files("MPC-BE x64"),
        ("MPC-BE", "Media Player Classic - Black Edition"),
    ),
    PlayerDefinition(
        "vlc",
        "VLC",
        ("vlc.exe",),
        _under_program_files("VideoLAN", "VLC"),
        ("VLC media player",),
    ),
    PlayerDefinition(
        "mpv",
        "mpv",
        ("mpv.exe",),
        _under_program_files("mpv")
        + (
            ("LOCALAPPDATA", "Programs\\mpv"),
            ("USERPROFILE", "scoop\\apps\\mpv\\current"),
            ("ChocolateyInstall", "bin"),
        ),
        ("mpv",),
    ),
    PlayerDefinition(
        "potplayer",
        "PotPlayer",
        ("PotPlayerMini64.exe", "PotPlayerMini.exe"),
        _under_program_files("DAUM", "PotPlayer"),
        ("PotPlayer",),
    ),
    PlayerDefinition(
        "kodi",
        "Kodi",
        ("kodi.exe",),
        _under_program_files("Kodi"),
        ("Kodi",),
    ),
    PlayerDefinition(
        "jellyfin-media-player",
        "Jellyfin Media Player",
        ("JellyfinMediaPlayer.exe", "Jellyfin Media Player.exe"),
        _under_program_files("Jellyfin", "Jellyfin Media Player")
        + _under_program_files("Jellyfin Media Player")
        + (
            ("LOCALAPPDATA", "Jellyfin\\Jellyfin Media Player"),
            ("LOCALAPPDATA", "Jellyfin Media Player"),
        ),
        ("Jellyfin Media Player",),
        "server_client",
    ),
    PlayerDefinition(
        "emby-theater",
        "Emby Theater",
        ("EmbyTheater.exe", "EmbyClientWinUI.exe"),
        _under_program_files("Emby", "Emby Theater")
        + (
            ("LOCALAPPDATA", "Emby\\Emby Theater"),
            ("LOCALAPPDATA", "Microsoft\\WindowsApps"),
        ),
        ("Emby Theater",),
        "server_client",
    ),
    PlayerDefinition(
        "plex",
        "Plex",
        ("Plex.exe", "Plex HTPC.exe"),
        _under_program_files("Plex", "Plex")
        + _under_program_files("Plex", "Plex HTPC")
        + (("LOCALAPPDATA", "Plex"),),
        ("Plex HTPC", "Plex"),
        "server_client",
    ),
)

PLAYERS_BY_ID = {player.identifier: player for player in PLAYERS}

_UNINSTALL_KEYS = (
    r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
    r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
)
_APP_PATHS_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"

# Folders a wider search never goes into: Windows itself, bin folders and
# things that are huge and never hold a player.
_SEARCH_SKIP = {
    "windows",
    "$recycle.bin",
    "system volume information",
    "programdata",
    "node_modules",
    "appdata",
    "winsxs",
    "recovery",
    "config.msi",
}
_SEARCH_DEPTH = 4
_SEARCH_SECONDS = 40
_SEARCH_FOLDER_LIMIT = 40000


class PlayerLocationStore:
    """Remembers folders the user typed in, and players a wider search
    found, in StreamGaffer's own data folder."""

    def __init__(self, path=None):

        self.path = (
            Path(path)
            if path is not None
            else user_data_root() / "data" / "player_locations.json"
        )
        self._lock = threading.Lock()

    def _read(self):

        empty = {"manual": {}, "found": {}, "seen": None, "ticks": {}}

        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return empty

        if not isinstance(data, dict):
            return empty

        seen = data.get("seen")

        return {
            "manual": {
                str(key): str(value)
                for key, value in (data.get("manual") or {}).items()
            },
            "found": {
                str(key): str(value)
                for key, value in (data.get("found") or {}).items()
            },
            # None means "never recorded", which is different from "none
            # seen yet": see PlayerLocationStore.seen().
            "seen": (
                [str(item) for item in seen]
                if isinstance(seen, list)
                else None
            ),
            # The steps a person has ticked off on a player's setup page.
            "ticks": {
                str(key): [str(item) for item in value]
                for key, value in (data.get("ticks") or {}).items()
                if isinstance(value, list)
            },
        }

    def _write(self, data):

        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(data, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        os.replace(temporary, self.path)

    def manual(self):

        with self._lock:
            return self._read()["manual"]

    def found(self):

        with self._lock:
            return self._read()["found"]

    def set(self, section, identifier, executable):

        with self._lock:
            data = self._read()
            data[section][identifier] = str(executable)
            self._write(data)

    def seen(self):
        """Players the person has already been told about, or None if this
        has never been recorded (an install that predates the notice)."""

        with self._lock:
            return self._read()["seen"]

    def mark_seen(self, identifiers):

        with self._lock:
            data = self._read()
            current = list(data["seen"] or [])

            for identifier in identifiers:
                if identifier not in current:
                    current.append(str(identifier))

            data["seen"] = current
            self._write(data)

    def ticks(self, identifier):
        """The setup-page steps ticked off for one player."""

        with self._lock:
            return list(self._read()["ticks"].get(identifier, []))

    def set_ticks(self, identifier, keys):

        with self._lock:
            data = self._read()
            data["ticks"][identifier] = [str(key) for key in keys]
            self._write(data)

    def clear(self, identifier, section=None):

        with self._lock:
            data = self._read()

            for name in ("manual", "found"):
                if section in (None, name):
                    data[name].pop(identifier, None)

            self._write(data)


def _is_file(path):

    try:
        return Path(path).is_file()
    except OSError:
        return False


def _find_in_folder(definition, folder):
    """The first of the player's known program names inside `folder`, or in
    a folder directly beneath it (people point at the folder above)."""

    folder = Path(folder)

    try:
        if not folder.is_dir():
            return None
    except OSError:
        return None

    names = [name.casefold() for name in definition.executables]

    for name in definition.executables:
        candidate = folder / name

        if _is_file(candidate):
            return candidate

    try:
        children = sorted(
            child for child in folder.iterdir() if child.is_dir()
        )[:200]
    except OSError:
        return None

    for child in children:
        for name in definition.executables:
            candidate = child / name

            if candidate.name.casefold() in names and _is_file(candidate):
                return candidate

    return None


class PlayerDetector:

    def __init__(
        self,
        store=None,
        environment=None,
        registry=None,
        which=None,
        drives=None,
        clock=None,
        version_reader=None,
        cache_seconds=0,
    ):

        self.store = store or PlayerLocationStore()
        self.environment = (
            dict(environment) if environment is not None else os.environ
        )
        # None means the real Windows registry; False means "do not read
        # it" (what the tests use).
        self._registry = (
            winreg
            if registry is None
            else (None if registry is False else registry)
        )
        self._which = which or shutil.which
        self._drives = drives
        self._clock = clock or time.monotonic
        self._version_reader = version_reader or read_file_version
        # Detection reads files and the registry, and the dashboard asks
        # often. 0 means never reuse an answer (what tests use).
        self._cache_seconds = cache_seconds
        self._cache = None
        self._cache_at = 0.0

    # -- the usual places -------------------------------------------------

    def _default_candidates(self, definition):

        seen = []

        for variable, folder in definition.folders:
            root = self.environment.get(variable)

            if not root:
                continue

            for name in definition.executables:
                path = Path(root) / folder / name

                if path not in seen:
                    seen.append(path)

        return seen

    def _default_path(self, definition):

        for path in self._default_candidates(definition):
            if _is_file(path):
                return path

        if definition.identifier == "mpv":
            on_path = self._which("mpv.exe")

            if on_path and _is_file(on_path):
                return Path(on_path)

        return None

    # -- what Windows records ---------------------------------------------

    def _registry_subkeys(self, hive, key):

        registry = self._registry
        found = []

        try:
            with registry.OpenKey(hive, key) as opened:
                index = 0

                while True:
                    try:
                        found.append(registry.EnumKey(opened, index))
                    except OSError:
                        break

                    index += 1
        except OSError:
            return []

        return found

    def _registry_value(self, hive, key, name=""):

        registry = self._registry

        try:
            with registry.OpenKey(hive, key) as opened:
                value, _kind = registry.QueryValueEx(opened, name)
        except OSError:
            return None

        return value if isinstance(value, str) else None

    def _windows_path(self, definition):

        registry = self._registry

        if registry is None:
            return None

        hives = (registry.HKEY_LOCAL_MACHINE, registry.HKEY_CURRENT_USER)

        for hive in hives:
            for name in definition.executables:
                recorded = self._registry_value(
                    hive, f"{_APP_PATHS_KEY}\\{name}"
                )

                if recorded:
                    path = Path(recorded.strip('"'))

                    if path.name.casefold() == name.casefold() and (
                        _is_file(path)
                    ):
                        return path

        wanted = [name.casefold() for name in definition.uninstall_names]

        for hive in hives:
            for base in _UNINSTALL_KEYS:
                for subkey in self._registry_subkeys(hive, base):
                    key = f"{base}\\{subkey}"
                    display = self._registry_value(hive, key, "DisplayName")

                    if not display or not any(
                        display.casefold() == text
                        or display.casefold().startswith(text + " ")
                        for text in wanted
                    ):
                        continue

                    location = self._registry_value(
                        hive, key, "InstallLocation"
                    )
                    found = (
                        _find_in_folder(definition, location.strip('"'))
                        if location
                        else None
                    )

                    if found:
                        return found

                    icon = self._registry_value(hive, key, "DisplayIcon")

                    if icon:
                        icon_path = Path(
                            icon.split(",")[0].strip().strip('"')
                        )

                        if icon_path.name.casefold() in [
                            name.casefold() for name in definition.executables
                        ] and _is_file(icon_path):
                            return icon_path

        return None

    # -- the answer ---------------------------------------------------------

    def _locate(self, definition, manual, found):

        problem = None
        typed = manual.get(definition.identifier)

        if typed:
            if _is_file(typed):
                return Path(typed), SOURCE_MANUAL, None

            problem = (
                f"The location you gave for {definition.name} "
                f"({typed}) no longer has the program in it."
            )

        path = self._default_path(definition)

        if path:
            return path, SOURCE_DEFAULT, problem

        path = self._windows_path(definition)

        if path:
            return path, SOURCE_WINDOWS, problem

        remembered = found.get(definition.identifier)

        if remembered and _is_file(remembered):
            return Path(remembered), SOURCE_SEARCH, problem

        return None, None, problem

    def _version_status(self, definition, path):
        """(version text, problem text) for a player that has a minimum
        version; (None, None) for the rest."""

        if definition.minimum_version is None or path is None:
            return None, None

        version = self._version_reader(path)
        match = re.match(r"^(\d+)\.(\d+)\.(\d+)", version or "")

        if not match:
            return version, None

        number = tuple(int(part) for part in match.groups())

        if number >= definition.minimum_version:
            return version, None

        minimum = ".".join(str(part) for part in definition.minimum_version)

        return version, (
            f"{definition.name} {version} is installed, but StreamGaffer "
            f"needs {definition.name} {minimum} or newer. Install "
            f"{definition.name} {minimum} or newer (it is free), then press "
            "Detect players again."
        )

    def forget_answers(self):

        self._cache = None

    def detect(self, fresh=False):
        """One row per known player; nothing here is slow or needs
        permission. A recent answer is reused unless `fresh` is asked for
        (the Detect players button always asks)."""

        now = self._clock()

        if (
            not fresh
            and self._cache is not None
            and self._cache_seconds
            and now - self._cache_at < self._cache_seconds
        ):
            return [dict(row) for row in self._cache]

        rows = self._detect_now()
        self._cache = [dict(row) for row in rows]
        self._cache_at = now
        return rows

    def _detect_now(self):

        manual = self.store.manual()
        found = self.store.found()
        rows = []

        for definition in PLAYERS:
            path, source, problem = self._locate(definition, manual, found)
            version, too_old = self._version_status(definition, path)
            rows.append(
                {
                    "id": definition.identifier,
                    "name": definition.name,
                    "kind": definition.kind,
                    "installed": path is not None,
                    "path": str(path) if path else None,
                    "source": source,
                    "problem": too_old or problem,
                    "version": version,
                    "outdated": too_old is not None,
                }
            )

        return rows

    def installed_ids(self):

        return {row["id"] for row in self.detect() if row["installed"]}

    # -- typed-in folders ---------------------------------------------------

    def resolve_typed_location(self, identifier, text):
        """The program inside the folder (or file) the user typed, or a
        PlayerLocationError saying in plain words what is wrong."""

        definition = PLAYERS_BY_ID.get(identifier)

        if definition is None:
            raise PlayerLocationError("StreamGaffer does not know that player.")

        cleaned = str(text or "").strip().strip('"').strip()

        if not cleaned:
            raise PlayerLocationError(
                f"Type the folder {definition.name} is installed in."
            )

        if cleaned.startswith("\\\\") or not (
            len(cleaned) >= 3 and cleaned[1] == ":" and cleaned[2] in "\\/"
        ):
            raise PlayerLocationError(
                "Give the full path on this PC's own drive, for example "
                "C:\\Apps\\" + definition.name + "."
            )

        path = Path(cleaned)

        try:
            if path.is_file():
                if path.name.casefold() in [
                    name.casefold() for name in definition.executables
                ]:
                    return path

                raise PlayerLocationError(
                    f"That file is not {definition.name}. StreamGaffer "
                    "looks for "
                    + " or ".join(definition.executables)
                    + "."
                )

            if not path.is_dir():
                raise PlayerLocationError(
                    "That folder does not exist on this PC."
                )
        except OSError:
            raise PlayerLocationError("StreamGaffer cannot open that folder.")

        found = _find_in_folder(definition, path)

        if found is None:
            raise PlayerLocationError(
                f"{definition.name} was not found in that folder. "
                "StreamGaffer looks for "
                + " or ".join(definition.executables)
                + ", in the folder you give or one level inside it."
            )

        return found

    def set_manual_location(self, identifier, text):

        path = self.resolve_typed_location(identifier, text)
        self.store.set("manual", identifier, path)
        self.forget_answers()
        return path

    def forget_manual_location(self, identifier):

        self.store.clear(identifier, "manual")
        self.forget_answers()

    # -- the wider search (only when asked) -----------------------------------

    def _fixed_drives(self):

        if self._drives is not None:
            return [Path(drive) for drive in self._drives]

        drives = []

        try:
            import ctypes

            mask = ctypes.windll.kernel32.GetLogicalDrives()

            for index in range(26):
                if not mask & (1 << index):
                    continue

                root = f"{chr(65 + index)}:\\"

                # 3 = a fixed disk. Not network, removable or optical drives.
                if ctypes.windll.kernel32.GetDriveTypeW(root) == 3:
                    drives.append(Path(root))
        except (AttributeError, OSError):
            return []

        return drives

    def search_drives(self, identifiers=None):
        """Looks through this PC's own drives for players that were not
        found. Slow, so only run when the user has asked for it. Anything
        found is remembered. Returns {id: path} for the new finds."""

        wanted = [
            definition
            for definition in PLAYERS
            if identifiers is None or definition.identifier in identifiers
        ]
        names = {}

        for definition in wanted:
            for name in definition.executables:
                names[name.casefold()] = definition

        started = self._clock()
        visited = 0
        results = {}

        for drive in self._fixed_drives():
            stack = [(drive, 0)]

            while stack:
                if (
                    self._clock() - started > _SEARCH_SECONDS
                    or visited > _SEARCH_FOLDER_LIMIT
                ):
                    break

                folder, depth = stack.pop()
                visited += 1

                try:
                    entries = list(os.scandir(folder))
                except OSError:
                    continue

                for entry in entries:
                    try:
                        if entry.is_file(follow_symlinks=False):
                            definition = names.get(entry.name.casefold())

                            if (
                                definition is not None
                                and definition.identifier not in results
                            ):
                                results[definition.identifier] = Path(
                                    entry.path
                                )
                        elif (
                            depth < _SEARCH_DEPTH
                            and entry.is_dir(follow_symlinks=False)
                            and entry.name.casefold() not in _SEARCH_SKIP
                            and not entry.name.startswith(".")
                        ):
                            stack.append((Path(entry.path), depth + 1))
                    except OSError:
                        continue

        for identifier, path in results.items():
            self.store.set("found", identifier, path)

        self.forget_answers()

        return results


def apply_to_controllers(rows, controllers):
    """Hands each controller the program location found here, so a player
    kept in an unusual folder still launches and reports as installed.

    `controllers` maps a player id to its controller. Controllers work out
    their own location once, when StreamGaffer starts, so this is how a
    later find (or a folder typed in) reaches them without a restart.
    """

    for row in rows:
        controller = controllers.get(row["id"])

        if controller is None or not hasattr(controller, "executable"):
            continue

        if row["installed"]:
            controller.executable = Path(row["path"])
