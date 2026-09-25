import os
import subprocess
from pathlib import Path

import psutil

from app.nuvio_controller import WindowsWindowActivator
from app.technical.stremio_probe import StremioProbe


class StremioController:

    def __init__(
        self,
        probe=None,
        process_iter=None,
        process_launcher=None,
        executable=None,
        window_activator=None,
    ):

        self.probe = probe or StremioProbe()
        self.process_iter = (
            process_iter or psutil.process_iter
        )
        self.process_launcher = (
            process_launcher or subprocess.Popen
        )
        self.window_activator = (
            window_activator or WindowsWindowActivator()
        )
        self.executable = (
            Path(executable)
            if executable is not None
            else self.stremio_path()
        )

    @staticmethod
    def stremio_path():

        local_app_data = os.environ.get(
            "LOCALAPPDATA"
        )

        if not local_app_data:

            return Path()

        return (
            Path(local_app_data)
            / "Programs"
            / "Stremio"
            / "stremio-shell-ng.exe"
        )

    def is_running(self):

        try:

            processes = self.process_iter(
                ["name"]
            )

            for process in processes:

                try:

                    name = process.info.get(
                        "name"
                    )

                except (
                    psutil.NoSuchProcess,
                    psutil.AccessDenied,
                ):

                    continue

                if (
                    name
                    and "stremio-shell-ng"
                    in name.lower()
                ):

                    return True

        except (
            psutil.Error,
            OSError,
        ):

            return False

        return False

    def _running_process_ids(self):

        identifiers = set()

        try:
            processes = self.process_iter(
                ["name", "pid"]
            )

            for process in processes:
                try:
                    name = str(
                        process.info.get("name") or ""
                    ).casefold()

                    if "stremio-shell-ng" not in name:
                        continue

                    process_id = process.info.get("pid")

                    if process_id:
                        identifiers.add(int(process_id))

                    children = getattr(process, "children", None)

                    if callable(children):
                        for child in children(recursive=True):
                            identifiers.add(int(child.pid))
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

    def _activate(self, process_ids=None):

        try:
            return bool(
                self.window_activator.activate(
                    process_ids=(
                        set(process_ids or ())
                        | self._running_process_ids()
                    ),
                    process_id_supplier=self._running_process_ids,
                    title_hint="Stremio",
                    timeout=10.0,
                    show_command=(
                        WindowsWindowActivator.SW_MAXIMIZE
                    ),
                )
            )
        except (OSError, RuntimeError, TypeError, ValueError):
            return False

    def status(self):

        if self.probe.debugger_available():

            return {
                "state": "ready",
                "ready": True,
                "can_launch": False,
                "message": (
                    "AIOStreams playback detection "
                    "is ready."
                ),
            }

        if self.is_running():

            return {
                "state": "restart_required",
                "ready": False,
                "can_launch": False,
                "message": (
                    "Stremio is running, but StreamGaffer can't "
                    "currently detect its playback - a recent Stremio "
                    "update changed how it plays video, and "
                    "automatic detection hasn't been rebuilt for it "
                    "yet."
                ),
            }

        try:

            installed = self.executable.is_file()

        except OSError:

            installed = False

        if not installed:

            return {
                "state": "unavailable",
                "ready": False,
                "can_launch": False,
                "message": (
                    "StreamGaffer could not find the Stremio "
                    "application."
                ),
            }

        return {
            "state": "stopped",
            "ready": False,
            "can_launch": True,
            "message": (
                "Launch Stremio. Automatic playback detection isn't "
                "currently available for this version of Stremio."
            ),
        }

    def launch(self):

        status = self.status()

        if status["ready"]:

            foregrounded = self._activate()

            return {
                "ok": True,
                "foregrounded": foregrounded,
                "message": (
                    "Stremio brought to the foreground with "
                    "AIOStreams playback detection ready."
                    if foregrounded
                    else status["message"]
                ),
            }

        if not status["can_launch"]:

            return {
                "ok": False,
                "message": status["message"],
            }

        # Stremio's desktop shell was rewritten (the Electron app
        # replaced by stremio-shell-ng, a WebView2/mpv-based Rust
        # rewrite). The old --remote-debugging-port trick this used to
        # rely on no longer opens a usable debug port on the new shell,
        # and passing it now reliably hangs stremio-shell-ng on launch
        # instead - confirmed live (2026-09-25): every launch through
        # StreamGaffer with these flags froze the app, while a plain
        # launch with no extra environment worked immediately. So this
        # now launches Stremio exactly as if the user opened it
        # themselves - see status()'s messaging for what that means for
        # playback detection.
        startupinfo = None

        if hasattr(subprocess, "STARTUPINFO"):
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= getattr(
                subprocess,
                "STARTF_USESHOWWINDOW",
                0,
            )
            startupinfo.wShowWindow = (
                WindowsWindowActivator.SW_MAXIMIZE
            )

        try:

            process = self.process_launcher(
                [str(self.executable)],
                creationflags=getattr(
                    subprocess,
                    "CREATE_NO_WINDOW",
                    0,
                ),
                startupinfo=startupinfo,
            )

        except (OSError, subprocess.SubprocessError):

            return {
                "ok": False,
                "message": (
                    "StreamGaffer could not launch Stremio."
                ),
            }

        process_id = getattr(process, "pid", None)
        foregrounded = self._activate(
            {process_id} if process_id else None
        )

        return {
            "ok": True,
            "foregrounded": foregrounded,
            "message": (
                "Stremio launched in the foreground. Automatic "
                "playback detection isn't currently available for "
                "this version of Stremio."
                if foregrounded
                else (
                    "Stremio launched. Automatic playback detection "
                    "isn't currently available for this version of "
                    "Stremio."
                )
            ),
        }
