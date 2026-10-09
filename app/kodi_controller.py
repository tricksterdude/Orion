import os
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psutil
import requests

from app.local_configuration import local_configuration
from app.network_address import (
    PUBLIC_HOST,
    host_address_problem,
    is_local_network_url,
)
from app.nuvio_controller import WindowsWindowActivator
from app.secure_settings import SecureSettingsError, SecureSettingsStore
from app.windows_port_reservations import (
    port_reservations as default_port_reservations,
    reserved_port_problem,
)


class KodiConfigurationError(RuntimeError):
    pass


# Shared across every KodiController instance, keyed on the configured
# host - the same module-level-store pattern already used for MPC-BE's
# slave session and Jellyfin's pending-track-selection store, needed
# for the same reason: the mobile API's own module-level singleton and
# ProviderManager's separately-constructed instance are genuinely
# different objects, so per-instance caching here would miss most
# callers.
#
# Found live 2026-10-02: even with is_reachable()'s own 0.5s timeout
# correctly bounding each individual network probe (confirmed by
# timing 20 real calls against Richard's actual, genuinely-unreachable
# configured host - every one landed at ~0.515s, never longer), the
# mobile app fires bursts of 20-30+ concurrent /api/mobile/players
# requests at once. Each one independently re-probing Kodi piles up
# real aggregate blocking I/O under that burst, pushing some of those
# concurrent requests past the client's own 10s timeout even though no
# single probe ever ran long. Caching collapses a whole burst down to
# roughly one real probe per refresh window, regardless of how many
# requests arrive inside it.
_reachability_lock = threading.Lock()
_reachability_cache = {}


def _reset_reachability_cache():
    """Test-only - module-level state persists across every test
    block in a single file run, same gotcha as Jellyfin's own
    pending-selections store."""

    with _reachability_lock:
        _reachability_cache.clear()


class KodiController:

    REQUEST_TIMEOUT = 3.0
    DEFAULT_USERNAME = "kodi"
    PASSTHROUGH_INFO_BOOLEAN = "Player.Passthrough"
    REFRESH_RATE_SETTING = "videoplayer.adjustrefreshrate"
    PROCESS_NAMES = {"kodi.exe"}
    # How long cached_is_reachable()'s result stays fresh before the
    # next caller pays for a real probe - short enough that the
    # mobile apps still see a state change (Kodi launched, or turned
    # off) within a couple of polls, long enough to collapse a whole
    # burst of concurrent requests down to about one real network
    # probe. See _reachability_cache's own comment above for why this
    # exists at all.
    REACHABILITY_CACHE_SECONDS = 2.0
    # Only localhost/127.0.0.1/::1 - a configured host that merely
    # resolves to this machine's own LAN IP is deliberately NOT
    # treated as loopback here. Launching has to be certain it would
    # start the same Kodi the configured host actually controls, not
    # some unrelated local install that happens to share the PC.
    LOOPBACK_HOSTNAMES = {"localhost", "127.0.0.1", "::1"}
    # See NuvioController.LAUNCH_SETTLE_SECONDS / MpcHcController's
    # own copy - same shared WindowsWindowActivator, same
    # process-scan detection gap, same fix: trust the process this
    # controller just spawned itself for a grace window instead of a
    # second click racing the scan and spawning a duplicate.
    LAUNCH_SETTLE_SECONDS = 15

    # Unlike Jellyfin/Plex, Kodi is a single-user local player, not a
    # shared server - there is no other client's session to
    # accidentally pick up, so no local-session safety filter is
    # needed here.

    def __init__(
        self,
        configuration=None,
        secure_settings=None,
        session=None,
        environment=None,
        process_iter=None,
        process_launcher=None,
        executable=None,
        window_activator=None,
        port_reservations=None,
    ):

        self.port_reservations = (
            port_reservations
            if port_reservations is not None
            else default_port_reservations
        )

        self.configuration = (
            configuration or local_configuration
        )
        self.secure_settings = (
            secure_settings or SecureSettingsStore()
        )
        self.session = session or requests
        self.environment = (
            dict(environment)
            if environment is not None
            else os.environ
        )
        self.process_iter = process_iter or psutil.process_iter
        self.process_launcher = process_launcher or subprocess.Popen
        self.window_activator = (
            window_activator or WindowsWindowActivator()
        )
        self.executable = (
            Path(executable)
            if executable is not None
            else self.installed_path(self.environment)
        )
        self._recent_launch_process = None
        self._recent_launch_at = None

    @staticmethod
    def validate_username(value):

        name = str(value or "").strip()

        if len(name) > 128 or any(
            ord(character) < 32 for character in name
        ):
            raise KodiConfigurationError(
                "The Kodi username is invalid."
            )

        return name

    @classmethod
    def validate_host(cls, value, resolve=True):

        raw = str(value or "").strip()

        if not raw:
            return ""

        candidate = raw

        if not candidate.lower().startswith(
            ("http://", "https://")
        ):
            candidate = f"http://{candidate}"

        parsed = urlsplit(candidate)

        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path not in ("", "/")
        ):
            raise KodiConfigurationError(
                "Enter a valid Kodi address, like "
                "192.168.1.50:8080."
            )

        # A host name is resolved and checked too, not just a
        # literal IP, so a name pointing at an internet server can't
        # be used to send the stored key or password off the local
        # network.
        problem = host_address_problem(
            parsed.hostname,
            resolve=resolve,
        )

        if problem == PUBLIC_HOST:
            raise KodiConfigurationError(
                "The Kodi installation must use a local network "
                "address."
            )

        if problem is not None:
            raise KodiConfigurationError(
                "Enter a valid Kodi address."
            )

        return raw

    def _host(self):

        try:
            media = self.configuration.read("media")
            playback = media.get("playback") or {}
        except Exception:
            return ""

        return str(playback.get("kodi_host") or "").strip()

    def _base_url(self):

        host = self._host()

        if not host:
            return ""

        if not host.lower().startswith(
            ("http://", "https://")
        ):
            host = f"http://{host}"

        host = host.rstrip("/")

        # "localhost" resolves to BOTH ::1 and 127.0.0.1 on Windows,
        # and urllib3 retries each resolved address with its own full
        # connect timeout when the first one doesn't answer - found
        # live 2026-10-02, timed directly against Richard's own real
        # "localhost:8080": every connection attempt took ~1.0s, not
        # the expected ~0.5s, exactly double. Rewritten to the literal
        # loopback address here, in the URL actually used to connect,
        # not in what's stored or shown in Setup - Richard's own saved
        # "localhost:8080" keeps reading back the way he typed it.
        parsed = urlsplit(host)

        if (parsed.hostname or "").casefold() == "localhost":
            netloc = (
                f"127.0.0.1:{parsed.port}"
                if parsed.port
                else "127.0.0.1"
            )
            host = urlunsplit(
                (parsed.scheme, netloc, parsed.path, "", "")
            )

        return host

    def _username(self):

        try:
            media = self.configuration.read("media")
            playback = media.get("playback") or {}
        except Exception:
            return self.DEFAULT_USERNAME

        return (
            str(playback.get("kodi_username") or "").strip()
            or self.DEFAULT_USERNAME
        )

    def _password(self):

        try:
            return self.secure_settings.get(
                self.secure_settings.KODI_PASSWORD
            ) or ""
        except SecureSettingsError:
            return ""

    def _auth(self):

        # Kodi's own webserver has no authentication at all unless a
        # password is deliberately set in its Services settings - an
        # empty password here means "don't send credentials", not
        # "send an empty one".
        password = self._password()

        return (
            (self._username(), password)
            if password
            else None
        )

    def is_configured(self):

        return bool(self._base_url())

    def _call(self, method, params=None, timeout=None):

        base_url = self._base_url()

        # Re-checked right before the stored key or password is sent:
        # a saved host name may since have been re-pointed at an
        # internet address.
        if not base_url or not is_local_network_url(base_url):
            return None

        payload = {
            "jsonrpc": "2.0",
            "method": method,
            "id": 1,
        }

        if params is not None:
            payload["params"] = params

        try:
            response = self.session.post(
                f"{base_url}/jsonrpc",
                json=payload,
                auth=self._auth(),
                timeout=(
                    timeout
                    if timeout is not None
                    else self.REQUEST_TIMEOUT
                ),
            )
        except Exception:
            return None

        if response.status_code != 200:
            return None

        try:
            document = response.json()
        except ValueError:
            return None

        if not isinstance(document, dict) or "result" not in document:
            return None

        return document["result"]

    def is_reachable(self, timeout=None):

        return self._call("JSONRPC.Ping", timeout=timeout) == "pong"

    def port_problem(self):
        """None, or why Kodi cannot open its own port on this PC:
        Windows has reserved it. See reserved_port_problem() in
        app/windows_port_reservations.py. A Kodi on another device
        opens its port there and is never checked."""

        return reserved_port_problem(
            self.port_reservations,
            self._base_url(),
            "Kodi",
            lambda number: (
                "In Kodi, open Settings > Services > Control and change "
                f"the web server port to {number}, then change Kodi's "
                f"address in StreamGaffer's Setup to localhost:{number}."
            ),
        )

    def cached_is_reachable(self, timeout=None, max_age=None):
        """Same answer as is_reachable(), but from a short-lived shared
        cache instead of a fresh probe on every call - see
        _reachability_cache's own comment for why this exists. Doesn't
        guard against two callers racing a probe at the exact moment
        the cache goes stale (both would each do their own real probe
        rather than one waiting on the other) - an acceptable
        trade-off, since those still run in parallel rather than
        piling up serially, and it avoids the extra complexity of a
        per-host single-flight lock for a race window this narrow.
        """

        base_url = self._base_url()
        max_age = (
            self.REACHABILITY_CACHE_SECONDS
            if max_age is None
            else max_age
        )
        now = time.monotonic()

        with _reachability_lock:
            cached = _reachability_cache.get(base_url)

            if cached is not None and (now - cached[1]) < max_age:
                return cached[0]

        value = self.is_reachable(timeout=timeout)

        with _reachability_lock:
            _reachability_cache[base_url] = (value, time.monotonic())

        return value

    def _video_playerid(self, timeout=None):

        players = self._call("Player.GetActivePlayers", timeout=timeout)

        if not isinstance(players, list):
            return None

        video_player = next(
            (
                player
                for player in players
                if isinstance(player, dict)
                and player.get("type") == "video"
            ),
            None,
        )

        return (
            video_player.get("playerid")
            if video_player is not None
            else None
        )

    def toggle_pause(self):

        playerid = self._video_playerid()

        if playerid is None:
            return False

        # Kodi's own real JSON-RPC method - "toggle" flips whichever
        # state it's actually in, so this doesn't need to track or
        # report the current pause state itself the way Jellyfin's
        # separate Pause/Unpause commands do.
        result = self._call(
            "Player.PlayPause",
            {"playerid": playerid, "play": "toggle"},
        )

        return result is not None

    # Kodi's own menu-navigation methods - it is built to be driven
    # this way, so unlike the other players nothing has to pretend to
    # be a keyboard, and it works for a Kodi on another device too.
    NAVIGATION_METHODS = {
        "up": "Input.Up",
        "down": "Input.Down",
        "left": "Input.Left",
        "right": "Input.Right",
        "select": "Input.Select",
        "back": "Input.Back",
    }

    def navigate(self, direction):

        method = self.NAVIGATION_METHODS.get(direction)

        if method is None:
            return False

        return self._call(method) is not None

    def set_audio_track(self, index):

        playerid = self._video_playerid()

        if playerid is None:
            return False

        try:
            index = int(index)
        except (TypeError, ValueError):
            return False

        if index < 1:
            return False

        # Kodi's own JSON-RPC "stream" index is zero-based, unlike the
        # 1-based "Nth track" convention every other player here uses -
        # confirmed live (2026-09-28) that sending position 1 unshifted
        # landed on the real 2nd track.
        result = self._call(
            "Player.SetAudioStream",
            {"playerid": playerid, "stream": index - 1},
        )

        return result is not None

    def set_subtitle_track(self, index):

        playerid = self._video_playerid()

        if playerid is None:
            return False

        try:
            index = int(index)
        except (TypeError, ValueError):
            return False

        # Kodi has no "-1 disables" convention of its own - unlike every
        # other player here, subtitles are a separate on/off switch from
        # which one is selected, so -1 (the convention every other
        # controller in this codebase uses for "off") maps to Kodi's own
        # "off" rather than a stream index.
        if index < 0:
            subtitle = "off"
        else:
            if index < 1:
                return False

            # Same zero-based shift as set_audio_track() above.
            subtitle = index - 1

        result = self._call(
            "Player.SetSubtitle",
            {
                "playerid": playerid,
                "subtitle": subtitle,
                "enable": index >= 0,
            },
        )

        return result is not None

    def tracks(self):

        playerid = self._video_playerid()

        if playerid is None:
            return None

        properties = self._call(
            "Player.GetProperties",
            {
                "playerid": playerid,
                "properties": [
                    "audiostreams",
                    "subtitles",
                    "currentaudiostream",
                    "currentsubtitle",
                    "subtitleenabled",
                ],
            },
        )

        if not isinstance(properties, dict):
            return None

        current_audio_index = (
            properties.get("currentaudiostream") or {}
        ).get("index")

        # Kodi keeps a subtitle selected even while display is off - only
        # count it as genuinely selected when subtitles are actually shown.
        current_subtitle_index = (
            (properties.get("currentsubtitle") or {}).get("index")
            if properties.get("subtitleenabled")
            else None
        )

        def labelled(streams, current_index):

            if not isinstance(streams, list):
                return []

            return [
                {
                    "index": position,
                    "label": str(stream.get("name") or "").strip(),
                    "selected": stream.get("index") == current_index,
                }
                for position, stream in enumerate(streams, start=1)
                if isinstance(stream, dict) and stream.get("name")
            ]

        return {
            "audio": labelled(
                properties.get("audiostreams"), current_audio_index
            ),
            "subtitle": labelled(
                properties.get("subtitles"), current_subtitle_index
            ),
        }

    def now_playing(self, timeout=None):
        """An optional short timeout for the mobile catalog's own
        "is anything playing" check - found live 2026-10-02 alongside
        the same issue for Jellyfin/Emby/MPC-BE: an unreachable Kodi
        paid the full REQUEST_TIMEOUT here too, on every single
        /api/mobile/players poll, one of several contributors to an
        ~8s Quick Launch load. Real callers (tracks()/toggle_pause()/
        set_audio_track() etc.) are untouched - they keep calling
        _video_playerid() with no override, same generous timeout as
        before.
        """

        playerid = self._video_playerid(timeout=timeout)

        if playerid is None:
            return None

        item_result = self._call(
            "Player.GetItem",
            {
                "playerid": playerid,
                "properties": [
                    "title",
                    "file",
                    "streamdetails",
                    "runtime",
                ],
            },
            timeout=timeout,
        )

        properties = self._call(
            "Player.GetProperties",
            {
                "playerid": playerid,
                "properties": [
                    "currentaudiostream",
                    "currentvideostream",
                ],
            },
            timeout=timeout,
        )

        passthrough_result = self._call(
            "XBMC.GetInfoBooleans",
            {
                "booleans": [
                    self.PASSTHROUGH_INFO_BOOLEAN,
                ],
            },
            timeout=timeout,
        )

        refresh_result = self._call(
            "Settings.GetSettingValue",
            {
                "setting": self.REFRESH_RATE_SETTING,
            },
            timeout=timeout,
        )

        if not isinstance(item_result, dict):
            return None

        item = item_result.get("item")

        if not isinstance(item, dict) or not item.get("file"):
            return None

        passthrough = None

        if isinstance(passthrough_result, dict):
            value = passthrough_result.get(
                self.PASSTHROUGH_INFO_BOOLEAN
            )

            if isinstance(value, bool):
                passthrough = value

        refresh_managed = None

        if isinstance(refresh_result, dict):
            value = refresh_result.get("value")

            if (
                isinstance(value, int)
                and not isinstance(value, bool)
                and value in {0, 1, 2, 3}
            ):
                refresh_managed = value != 0

        return {
            "item": item,
            "properties": (
                properties if isinstance(properties, dict) else {}
            ),
            "audio_passthrough": passthrough,
            "display_refresh_managed": refresh_managed,
        }

    def close(self):
        """Stops the local session's playback, for the mobile app's
        remote-stop button - a real soft stop (Kodi's own documented
        Player.Stop: "Stops playback", confirmed 2026-10-02 against
        Kodi's official JSON-RPC API v13 docs), not a hard kill and not
        closing Kodi itself. Same shape and same reasoning as
        JellyfinController.close()/EmbyController.close() - Kodi is a
        full standalone media-center app a user would want to keep
        using, so there's no separate "close the whole app" action
        here the way Stremio/MPC-HC/MPC-BE have.
        """

        playerid = self._video_playerid()

        if playerid is None:
            return {
                "ok": False,
                "message": "Kodi is not playing anything right now.",
            }

        if self._call("Player.Stop", {"playerid": playerid}) is None:
            return {
                "ok": False,
                "message": "StreamGaffer could not stop Kodi.",
            }

        return {
            "ok": True,
            "message": "Kodi was stopped.",
        }

    def quit_application(self):
        """Closes Kodi itself (not just playback), for the mobile app's
        Exit button. Kodi's own JSON-RPC Application.Quit - the same
        thing Kodi's power menu Exit does - so it works for a Kodi on
        another device too. close() above only stops the film."""

        if not self.is_reachable():
            return {"ok": False, "message": "Kodi is not running."}

        if self._call("Application.Quit") is None:
            return {
                "ok": False,
                "message": "StreamGaffer could not close Kodi.",
            }

        return {"ok": True, "message": "Kodi was closed."}

    @staticmethod
    def candidate_paths(environment=None):
        """Kodi's own real default install locations (confirmed
        2026-10-02 against Kodi's official Windows install docs,
        kodi.wiki/view/HOW-TO:Install_Kodi_for_Windows: "The Kodi
        program is installed by default to C:\\Program Files\\Kodi\\,
        or in C:\\Program Files (x86)\\Kodi\\ if you upgraded from an
        older version.") - same two-root shape as
        MpcHcController.candidate_paths(), confirmed live against
        Richard's own real install at C:\\Program Files\\Kodi\\
        kodi.exe. Deliberately doesn't look for the Microsoft Store
        build - that's a separate UWP/MSIX package with no plain .exe
        path to launch the same way.
        """

        environment = environment or os.environ
        candidates = []

        for variable in ("ProgramFiles", "ProgramFiles(x86)"):
            root = environment.get(variable)

            if not root:
                continue

            path = Path(root) / "Kodi" / "kodi.exe"

            if path not in candidates:
                candidates.append(path)

        return tuple(candidates)

    @classmethod
    def installed_path(cls, environment=None):

        for path in cls.candidate_paths(environment):
            try:
                if path.is_file():
                    return path
            except OSError:
                continue

        return Path()

    def _installed(self):

        try:
            return self.executable.is_file()
        except OSError:
            return False

    def _running_process_ids(self):

        identifiers = set()

        try:
            processes = self.process_iter(["name", "pid"])

            for process in processes:
                try:
                    name = str(
                        process.info.get("name") or ""
                    ).casefold()

                    if name not in self.PROCESS_NAMES:
                        continue

                    process_id = process.info.get("pid")

                    if process_id:
                        identifiers.add(int(process_id))
                except (
                    psutil.NoSuchProcess,
                    psutil.AccessDenied,
                    KeyError,
                    TypeError,
                    ValueError,
                ):
                    continue
        except (psutil.Error, OSError):
            pass

        return identifiers

    def is_running(self):

        return bool(self._running_process_ids())

    def host_is_loopback(self):
        """Whether the configured kodi_host is this machine itself,
        not just somewhere on the local network. Launching only ever
        makes sense when it's True - see LOOPBACK_HOSTNAMES above for
        why a LAN address isn't treated the same as loopback here.
        """

        base_url = self._base_url()

        if not base_url:
            return False

        hostname = urlsplit(base_url).hostname or ""

        return hostname.casefold() in self.LOOPBACK_HOSTNAMES

    def can_launch_locally(self):
        """Whether tapping "launch" could plausibly start the SAME
        Kodi the configured host actually controls - requires both a
        loopback-configured host and a real local Kodi install (or
        one already running, in case the exe moved after it started).
        """

        return self.host_is_loopback() and (
            self._installed() or self.is_running()
        )

    def _activate(self, process_ids=None):

        try:
            return bool(
                self.window_activator.activate(
                    process_ids=(
                        set(process_ids or ())
                        | self._running_process_ids()
                    ),
                    process_id_supplier=self._running_process_ids,
                    title_hint="Kodi",
                    timeout=10.0,
                )
            )
        except (OSError, RuntimeError, TypeError, ValueError):
            return False

    def _recently_launched_process(self):

        if (
            self._recent_launch_process is None
            or self._recent_launch_at is None
        ):
            return None

        age = time.monotonic() - self._recent_launch_at

        if age > self.LAUNCH_SETTLE_SECONDS:
            return None

        if self._recent_launch_process.poll() is not None:
            return None

        return self._recent_launch_process

    def launch(self):
        """Starts Kodi locally, for the mobile app's Quick Launch tile
        - Richard's own ask 2026-10-02, after confirming his real Kodi
        runs on this same PC. Only ever attempted when
        can_launch_locally() is True - a non-loopback configured host
        means the Kodi StreamGaffer actually controls is somewhere
        else, and starting a local kodi.exe in that case would open an
        unrelated, unconfigured instance rather than the real one.
        """

        if not self.host_is_loopback():
            return {
                "ok": False,
                "message": (
                    "Kodi's configured address isn't this PC, so "
                    "StreamGaffer can't launch it remotely."
                ),
            }

        settling = self._recently_launched_process()

        if self.is_reachable(timeout=0.5) or self.is_running():
            process_ids = (
                {settling.pid} if settling is not None else None
            )
            foregrounded = self._activate(process_ids)

            return {
                "ok": True,
                "foregrounded": foregrounded,
                "message": (
                    "Kodi was brought to the foreground."
                    if foregrounded
                    else "Kodi is already running."
                ),
            }

        if not self._installed():
            return {
                "ok": False,
                "message": "StreamGaffer could not find Kodi.",
            }

        try:
            process = self.process_launcher(
                [str(self.executable)],
                creationflags=getattr(
                    subprocess,
                    "CREATE_NO_WINDOW",
                    0,
                ),
            )
        except (OSError, subprocess.SubprocessError):
            return {
                "ok": False,
                "message": "StreamGaffer could not launch Kodi.",
            }

        self._recent_launch_process = process
        self._recent_launch_at = time.monotonic()

        process_id = getattr(process, "pid", None)
        foregrounded = self._activate(
            {process_id} if process_id else None
        )

        return {
            "ok": True,
            "foregrounded": foregrounded,
            "message": "Kodi was launched.",
        }
