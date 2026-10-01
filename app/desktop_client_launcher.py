import os
import subprocess
import time
from pathlib import Path

import psutil

from app.nuvio_controller import WindowsWindowActivator


class DesktopClientLauncher:
    """Launch/foreground a simple installed GUI app with no local API
    of its own - the shared shape behind the "Launch X" button for
    Jellyfin Media Player and Emby Theater. Unlike MPC-HC/Nuvio/Stremio,
    these apps have nothing of their own for StreamGaffer to poll or
    configure - playback detection for both already goes through their
    server's own Sessions API (JellyfinController/EmbyController), not
    through this client at all. This only answers "is it installed" and
    "bring it to the front, or start it."
    """

    # Same shared WindowsWindowActivator, same process-scan detection
    # gap, same fix as MPC-HC/Nuvio/Stremio: trust the process we just
    # spawned ourselves for a grace window instead of a second click
    # racing the scan and spawning a genuine duplicate.
    LAUNCH_SETTLE_SECONDS = 15

    def __init__(
        self,
        name,
        process_names,
        candidate_paths,
        window_title_hint=None,
        environment=None,
        process_iter=None,
        process_launcher=None,
        executable=None,
        window_activator=None,
    ):

        self.name = name
        self.process_names = {
            value.casefold() for value in process_names
        }
        self._candidate_paths = candidate_paths
        self.window_title_hint = window_title_hint or name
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

    def candidate_paths(self, environment=None):

        return tuple(self._candidate_paths(environment or os.environ))

    def installed_path(self, environment=None):

        for path in self.candidate_paths(environment):
            try:
                if path.is_file():
                    return path
            except OSError:
                continue

        return Path()

    def is_installed(self):

        try:
            return self.executable.is_file()
        except OSError:
            return False

    def _running_process_ids(self):

        identifiers = set()

        try:
            for process in self.process_iter(["name", "pid"]):
                try:
                    name = str(
                        process.info.get("name") or ""
                    ).casefold()

                    if name not in self.process_names:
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

    def _activate(self, process_ids=None):

        try:
            return bool(
                self.window_activator.activate(
                    process_ids=(
                        set(process_ids or ())
                        | self._running_process_ids()
                    ),
                    process_id_supplier=self._running_process_ids,
                    title_hint=self.window_title_hint,
                    timeout=10.0,
                )
            )
        except (OSError, RuntimeError, TypeError, ValueError):
            return False

    def status(self):

        installed = self.is_installed()
        running = self.is_running()

        if running:
            state = "running"
            message = f"{self.name} is already running."
        elif installed:
            state = "stopped"
            message = f"{self.name} is installed and ready to launch."
        else:
            state = "unavailable"
            message = f"StreamGaffer could not find {self.name}."

        return {
            "state": state,
            "installed": installed,
            "running": running,
            "ready": installed,
            "can_launch": installed,
            "message": message,
        }

    def launch(self):

        status = self.status()
        settling = self._recently_launched_process()

        if status["running"] or settling is not None:
            process_ids = (
                {settling.pid} if settling is not None else None
            )
            foregrounded = self._activate(process_ids)
            return {
                "ok": True,
                "foregrounded": foregrounded,
                "message": (
                    f"{self.name} was brought to the foreground."
                    if foregrounded
                    else (
                        f"{self.name} is still starting up."
                        if settling is not None
                        else status["message"]
                    )
                ),
            }

        if not status["can_launch"]:
            return {"ok": False, "message": status["message"]}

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
                "message": f"StreamGaffer could not launch {self.name}.",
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
            "message": f"{self.name} was launched.",
        }


def _program_files_roots(environment):

    seen = []

    for variable in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):

        root = environment.get(variable)

        if root and root not in seen:
            seen.append(root)

    return seen


def jellyfin_media_player_candidate_paths(environment):
    # Not yet confirmed against a real install - Jellyfin Media Player's
    # official NSIS build can land in either a per-machine Program Files
    # location or a per-user one depending on install options, so both
    # are offered. If detection ever misses a real install, the actual
    # path should be added here explicitly rather than guessed again.
    candidates = []

    for root in _program_files_roots(environment):
        candidates.append(
            Path(root)
            / "Jellyfin Media Player"
            / "Jellyfin Media Player.exe"
        )

    local = environment.get("LOCALAPPDATA")

    if local:
        candidates.append(
            Path(local)
            / "Jellyfin Media Player"
            / "Jellyfin Media Player.exe"
        )

    return candidates


def emby_theater_candidate_paths(environment):
    # Not yet confirmed against a real install - same caveat as
    # Jellyfin Media Player above.
    candidates = []

    for root in _program_files_roots(environment):
        candidates.append(
            Path(root) / "Emby" / "Emby Theater" / "EmbyTheater.exe"
        )

    local = environment.get("LOCALAPPDATA")

    if local:
        candidates.append(
            Path(local)
            / "Emby"
            / "Emby Theater"
            / "EmbyTheater.exe"
        )

    return candidates


def jellyfin_media_player_launcher(**kwargs):

    return DesktopClientLauncher(
        name="Jellyfin Media Player",
        process_names={"jellyfin media player.exe", "jellyfinmediaplayer.exe"},
        candidate_paths=jellyfin_media_player_candidate_paths,
        window_title_hint="Jellyfin",
        **kwargs,
    )


def emby_theater_launcher(**kwargs):

    return DesktopClientLauncher(
        name="Emby Theater",
        process_names={"embytheater.exe"},
        candidate_paths=emby_theater_candidate_paths,
        window_title_hint="Emby",
        **kwargs,
    )
