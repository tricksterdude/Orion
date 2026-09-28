import os
import re
import subprocess
from pathlib import Path

import psutil
import requests

from app.local_configuration import local_configuration
from app.nuvio_controller import WindowsWindowActivator


class MpcHcConfigurationError(RuntimeError):
    pass


class MpcHcController:

    DEFAULT_PORT = 13579
    # is_reachable() is on the hot path of every dashboard/home/operations
    # load via PlayerCapabilityRegistry.snapshot() - when MPC-HC isn't
    # running, the request has to fail before status() can return. A real
    # reply from the local web interface comes back in milliseconds, so
    # this only needs to be long enough to cover that, not to tolerate a
    # slow remote server (there isn't one - it's loopback).
    REQUEST_TIMEOUT = 0.5
    MINIMUM_JSON_VERSION = (2, 8, 2)
    PROCESS_NAMES = {"mpc-hc.exe", "mpc-hc64.exe"}
    VERSION_PATTERN = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:\.|$)")

    # MPC-HC's own command IDs (src/mpc-hc/resource.h), sent to its web
    # interface's /command.html?wm_command=<id> - a raw pass-through to
    # its normal menu system, not an endpoint of its own for tracks.
    # The audio/subtitle track submenus are dynamically built with
    # consecutive IDs starting at these two bases; ID_SUBTITLES is the
    # separate, fixed Play > Subtitles checkbox command that toggles
    # subtitle display on/off, independent of which track is selected.
    AUDIO_TRACK_COMMAND_BASE = 2200
    SUBTITLE_TRACK_COMMAND_BASE = 2300
    SUBTITLES_TOGGLE_COMMAND = 979

    def __init__(
        self,
        configuration=None,
        session=None,
        environment=None,
        process_iter=None,
        process_launcher=None,
        executable=None,
        window_activator=None,
        process_terminator=None,
    ):

        self.configuration = configuration or local_configuration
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
        self.process_terminator = (
            process_terminator or self._default_terminate
        )
        self.executable = (
            Path(executable)
            if executable is not None
            else self.installed_path(self.environment)
        )

    @staticmethod
    def _default_terminate(process_id):

        try:
            psutil.Process(process_id).terminate()
            return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return False

    @classmethod
    def validate_port(cls, value):

        if value in (None, ""):
            return cls.DEFAULT_PORT

        if isinstance(value, bool):
            raise MpcHcConfigurationError(
                "The MPC-HC web-interface port must be a whole number."
            )

        try:
            port = int(value)
        except (TypeError, ValueError, OverflowError):
            raise MpcHcConfigurationError(
                "The MPC-HC web-interface port must be a whole number."
            )

        if str(value).strip() != str(port) or not 1 <= port <= 65535:
            raise MpcHcConfigurationError(
                "The MPC-HC web-interface port must be between 1 and 65535."
            )

        return port

    @staticmethod
    def candidate_paths(environment=None):

        environment = environment or os.environ
        candidates = []

        for variable in ("ProgramFiles", "ProgramFiles(x86)"):
            root = environment.get(variable)

            if not root:
                continue

            for filename in ("mpc-hc64.exe", "mpc-hc.exe"):
                path = Path(root) / "MPC-HC" / filename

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

    def _playback_settings(self):

        try:
            media = self.configuration.read("media")
            playback = media.get("playback") or {}
        except Exception:
            playback = {}

        try:
            port = self.validate_port(
                playback.get("mpc_hc_port")
            )
        except MpcHcConfigurationError:
            port = self.DEFAULT_PORT

        return {
            "port": port,
            "display_refresh_managed": (
                playback.get(
                    "mpc_hc_display_refresh_managed",
                    False,
                )
                is True
            ),
            "audio_passthrough": (
                playback.get(
                    "mpc_hc_audio_passthrough",
                    False,
                )
                is True
            ),
        }

    def _url(self):

        return (
            "http://127.0.0.1:"
            f"{self._playback_settings()['port']}"
            "/status.json"
        )

    def _command_url(self, wm_command):

        return (
            "http://127.0.0.1:"
            f"{self._playback_settings()['port']}"
            f"/command.html?wm_command={wm_command}"
        )

    def _send_command(self, wm_command):

        try:
            response = self.session.get(
                self._command_url(wm_command),
                timeout=self.REQUEST_TIMEOUT,
            )
        except Exception:
            return False

        return response.status_code == 200

    def set_audio_track(self, index):

        try:
            index = int(index)
        except (TypeError, ValueError):
            return False

        if index < 1:
            return False

        # ID_AUDIO_SUBITEM_START + index, index counted from 1 - not 0.
        # Confirmed live (2026-09-28) by directly mapping wm_command
        # offsets to MPC-HC's own reported active track: offset 3
        # selected the real 3rd track (active: 2), so the relationship
        # is active = offset - 1, meaning position 1 (this codebase's
        # 1-based convention) already lines up with offset 1 - no shift
        # needed. An earlier version of this method subtracted 1 first,
        # based on a hastier reading that turned out wrong - confirmed
        # live to land one track off.
        return self._send_command(
            self.AUDIO_TRACK_COMMAND_BASE + index
        )

    def set_subtitle_track(self, index):

        try:
            index = int(index)
        except (TypeError, ValueError):
            return False

        if index < 0:
            # ID_SUBTITLES toggles display on/off rather than setting
            # it - sending it while subtitles are already off would
            # turn them back on, the opposite of what -1 (this
            # codebase's "disable" convention) means. Only toggle when
            # they're actually showing right now.
            document = self._read_status()

            if document is None:
                return False

            active = (document.get("subtitle") or {}).get("active")
            currently_shown = (
                isinstance(active, int)
                and not isinstance(active, bool)
                and active >= 0
            )

            return (
                self._send_command(self.SUBTITLES_TOGGLE_COMMAND)
                if currently_shown
                else True
            )

        if index < 1:
            return False

        # No shift needed, same as set_audio_track() above.
        return self._send_command(
            self.SUBTITLE_TRACK_COMMAND_BASE + index
        )

    @classmethod
    def _valid_status(cls, document):

        if not isinstance(document, dict):
            return False

        match = cls.VERSION_PATTERN.match(
            str(document.get("version") or "").strip()
        )

        if not match:
            return False

        version_number = tuple(int(part) for part in match.groups())
        state = document.get("state")

        return bool(
            version_number >= cls.MINIMUM_JSON_VERSION
            and isinstance(state, int)
            and not isinstance(state, bool)
            # A freshly opened MPC-HC 2.8.2 instance reports -1 / N/A
            # until any file has been loaded. It is a valid idle status,
            # distinct from 0 / Stopped with a retained last-file path.
            and state in {-1, 0, 1, 2}
            and isinstance(document.get("file"), str)
            and isinstance(document.get("path"), str)
            and isinstance(document.get("audio"), dict)
        )

    def _read_status(self):

        try:
            response = self.session.get(
                self._url(),
                timeout=self.REQUEST_TIMEOUT,
                headers={"Accept": "application/json"},
            )
        except Exception:
            return None

        if response.status_code != 200:
            return None

        try:
            document = response.json()
        except (TypeError, ValueError):
            return None

        return document if self._valid_status(document) else None

    def is_configured(self):

        return True

    def is_reachable(self):

        return self._read_status() is not None

    @staticmethod
    def _selected_audio(document):

        audio = document.get("audio") or {}
        active = audio.get("active")
        tracks = audio.get("tracks")

        if (
            not isinstance(active, int)
            or isinstance(active, bool)
            or not isinstance(tracks, list)
            or not 0 <= active < len(tracks)
            or not isinstance(tracks[active], dict)
        ):
            return None, None

        name = str(tracks[active].get("name") or "").strip()
        return active, name or None

    def now_playing(self):

        document = self._read_status()

        if document is None:
            return None

        path = str(document.get("path") or "").strip()

        # MPC-HC keeps the last path loaded after Stop. Paused and Running
        # both remain one cinema session; Stopped is the end of playback.
        if document.get("state") not in {1, 2} or not path:
            return None

        audio_index, audio_name = self._selected_audio(document)
        settings = self._playback_settings()

        return {
            **document,
            "selected_audio_index": audio_index,
            "selected_audio_name": audio_name,
            "display_refresh_managed": settings[
                "display_refresh_managed"
            ],
            "audio_passthrough": settings["audio_passthrough"],
        }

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

    def _installed(self):

        try:
            return self.executable.is_file()
        except OSError:
            return False

    def _activate(self, process_ids=None):

        try:
            return bool(
                self.window_activator.activate(
                    process_ids=(
                        set(process_ids or ())
                        | self._running_process_ids()
                    ),
                    process_id_supplier=self._running_process_ids,
                    title_hint="MPC-HC",
                    timeout=10.0,
                )
            )
        except (OSError, RuntimeError, TypeError, ValueError):
            return False

    def status(self):

        reachable = self.is_reachable()
        running = self.is_running()
        installed = self._installed() or running

        if reachable:
            return {
                "state": "ready",
                "ready": True,
                "installed": installed,
                "running": running,
                "can_launch": installed,
                "message": "MPC-HC's local playback status is ready.",
            }

        if installed:
            return {
                "state": "setup_required",
                "ready": False,
                "installed": True,
                "running": running,
                "can_launch": True,
                "message": (
                    "MPC-HC was found. In MPC-HC's Player > Web "
                    "Interface settings, enable the web interface and "
                    "restrict it to localhost."
                ),
            }

        return {
            "state": "unavailable",
            "ready": False,
            "installed": False,
            "running": False,
            "can_launch": False,
            "message": "StreamGaffer could not find MPC-HC.",
        }

    def launch(self):

        status = self.status()

        if status["running"]:
            foregrounded = self._activate()
            return {
                "ok": True,
                "foregrounded": foregrounded,
                "message": (
                    "MPC-HC was brought to the foreground."
                    if foregrounded
                    else status["message"]
                ),
            }

        if not status["can_launch"]:
            return {"ok": False, "message": status["message"]}

        try:
            process = self.process_launcher(
                [str(self.executable), "/fullscreen"],
                creationflags=getattr(
                    subprocess,
                    "CREATE_NO_WINDOW",
                    0,
                ),
            )
        except (OSError, subprocess.SubprocessError):
            return {
                "ok": False,
                "message": "StreamGaffer could not launch MPC-HC.",
            }

        process_id = getattr(process, "pid", None)
        foregrounded = self._activate(
            {process_id} if process_id else None
        )

        return {
            "ok": True,
            "foregrounded": foregrounded,
            "message": (
                "MPC-HC was launched."
                if status["ready"]
                else (
                    "MPC-HC was launched. Enable its local web "
                    "interface before using automatic cinema switching."
                )
            ),
        }

    def close(self):

        # Confirmed live (2026-09-28): unlike Stremio's streamed
        # content, MPC-HC saves its resume position as it goes rather
        # than only on a graceful exit, so a hard kill here does not
        # cost the "remember file position" feature anything.
        process_ids = self._running_process_ids()

        if not process_ids:
            return {
                "ok": False,
                "message": "MPC-HC is not running.",
            }

        terminated = sum(
            1
            for process_id in process_ids
            if self.process_terminator(process_id)
        )

        if terminated == 0:
            return {
                "ok": False,
                "message": "StreamGaffer could not close MPC-HC.",
            }

        return {
            "ok": True,
            "message": "MPC-HC was closed.",
        }
