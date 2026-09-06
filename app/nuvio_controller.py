import os
import re
import subprocess
from pathlib import Path

import psutil


class NuvioController:

    PROCESS_NAME = "nuvio.exe"
    VERSION_PATTERN = re.compile(
        r"-Djpackage\.app-version=([^\r\n]+)"
    )

    def __init__(
        self,
        process_iter=None,
        process_launcher=None,
        executable=None,
        environment=None,
    ):

        self.process_iter = (
            process_iter or psutil.process_iter
        )
        self.process_launcher = (
            process_launcher or subprocess.Popen
        )
        self.environment = (
            dict(environment)
            if environment is not None
            else os.environ
        )
        self.executable = (
            Path(executable)
            if executable is not None
            else self.nuvio_path(self.environment)
        )

    @staticmethod
    def candidate_paths(environment=None):

        environment = environment or os.environ
        candidates = []

        for variable in (
            "ProgramFiles",
            "ProgramW6432",
        ):

            root = environment.get(variable)

            if root:
                candidates.append(
                    Path(root) / "Nuvio" / "Nuvio.exe"
                )

        local = environment.get("LOCALAPPDATA")

        if local:
            candidates.extend(
                (
                    Path(local)
                    / "Programs"
                    / "Nuvio"
                    / "Nuvio.exe",
                    Path(local)
                    / "Nuvio"
                    / "Nuvio.exe",
                )
            )

        unique = []
        seen = set()

        for candidate in candidates:
            key = str(candidate).casefold()

            if key not in seen:
                unique.append(candidate)
                seen.add(key)

        return unique

    @classmethod
    def nuvio_path(cls, environment=None):

        candidates = cls.candidate_paths(environment)

        for candidate in candidates:
            try:
                if candidate.is_file():
                    return candidate
            except OSError:
                continue

        return candidates[0] if candidates else Path()

    def is_installed(self):

        try:
            return self.executable.is_file()
        except OSError:
            return False

    def is_running(self):

        try:
            processes = self.process_iter(
                ["name", "exe"]
            )

            for process in processes:
                try:
                    name = str(
                        process.info.get("name") or ""
                    ).casefold()
                    executable = str(
                        process.info.get("exe") or ""
                    ).casefold()
                except (
                    psutil.NoSuchProcess,
                    psutil.AccessDenied,
                ):
                    continue

                if name == self.PROCESS_NAME:
                    return True

                if executable and executable == str(
                    self.executable
                ).casefold():
                    return True

        except (psutil.Error, OSError):
            return False

        return False

    def installed_version(self):

        configuration = (
            self.executable.parent
            / "app"
            / "nuvio.cfg"
        )

        try:
            text = configuration.read_text(
                encoding="utf-8",
                errors="replace",
            )
        except OSError:
            return None

        match = self.VERSION_PATTERN.search(text)

        if match is None:
            return None

        return match.group(1).strip() or None

    def status(self):

        installed = self.is_installed()
        running = self.is_running()
        version = (
            self.installed_version()
            if installed
            else None
        )

        if running:
            state = "running"
            message = "Nuvio Desktop is already running."
        elif installed:
            state = "stopped"
            message = "Nuvio Desktop is installed and ready to launch."
        else:
            state = "unavailable"
            message = "Orion could not find Nuvio Desktop."

        return {
            "state": state,
            "installed": installed,
            "running": running,
            "ready": installed,
            "can_launch": installed and not running,
            "version": version,
            "executable": (
                str(self.executable)
                if installed
                else None
            ),
            "playback_detection": False,
            "message": message,
        }

    def launch(self):

        status = self.status()

        if status["running"]:
            return {
                "ok": True,
                "message": "Nuvio Desktop is already running.",
            }

        if not status["can_launch"]:
            return {
                "ok": False,
                "message": status["message"],
            }

        try:
            self.process_launcher(
                [str(self.executable)],
                cwd=str(self.executable.parent),
                creationflags=getattr(
                    subprocess,
                    "CREATE_NO_WINDOW",
                    0,
                ),
            )
        except (OSError, subprocess.SubprocessError):
            return {
                "ok": False,
                "message": "Orion could not launch Nuvio Desktop.",
            }

        return {
            "ok": True,
            "message": "Nuvio Desktop launched.",
        }
