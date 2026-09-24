"""Fail-closed access to PotPlayer's unofficial getter-only protocol."""

import os
from pathlib import Path, PureWindowsPath

from app.local_configuration import local_configuration
from app.potplayer_protocol import (
    POT_GET_CURRENT_TIME,
    POT_GET_PLAYFILE_NAME,
    POT_GET_PLAY_STATUS,
    POT_GET_PROGRESS_TIME,
    POT_GET_TOTAL_TIME,
    POT_GET_VIDEO_FPS,
    POT_GET_VIDEO_HEIGHT,
    POT_GET_VIDEO_WIDTH,
    ProbeError,
    WindowsPotPlayerTransport,
    decode_filename_reply,
    discover_windows,
)


class PotPlayerController:
    """Read one verified PotPlayer instance without controlling it."""

    SUPPORTED_RUNTIME_VERSIONS = {"1.7.23122.0"}
    EXECUTABLE_NAMES = ("PotPlayerMini64.exe", "PotPlayerMini.exe")

    def __init__(
        self,
        configuration=None,
        environment=None,
        discoverer=None,
        transport_factory=None,
        platform_name=None,
    ):
        self.configuration = configuration or local_configuration
        self.environment = dict(environment or os.environ)
        self.discoverer = discoverer or discover_windows
        self.transport_factory = transport_factory or WindowsPotPlayerTransport
        self.platform_name = platform_name or os.name
        self._last_reason = None

    @classmethod
    def candidate_paths(cls, environment=None):
        environment = environment or os.environ
        candidates = []
        for variable in ("ProgramFiles", "ProgramFiles(x86)"):
            root = environment.get(variable)
            if not root:
                continue
            for name in cls.EXECUTABLE_NAMES:
                path = Path(root) / "DAUM" / "PotPlayer" / name
                if path not in candidates:
                    candidates.append(path)
        return tuple(candidates)

    def _installed(self):
        for path in self.candidate_paths(self.environment):
            try:
                if path.is_file():
                    return True
            except OSError:
                continue
        return False

    def _playback_settings(self):
        try:
            playback = self.configuration.read("media").get("playback") or {}
        except Exception:
            playback = {}
        return {
            "display_refresh_managed": (
                playback.get("potplayer_display_refresh_managed", False)
                is True
            ),
            "audio_passthrough": (
                playback.get("potplayer_audio_passthrough", False) is True
            ),
        }

    @staticmethod
    def _valid_path(value):
        raw = str(value or "").strip()
        windows_path = PureWindowsPath(raw)
        lowered = raw.casefold()
        if (
            not raw
            or not windows_path.is_absolute()
            or lowered.startswith("\\\\.\\")
            or lowered.startswith("\\\\?\\globalroot\\")
            or "://" in raw
        ):
            raise ProbeError("PotPlayer did not return a normal local file path.")
        path = Path(raw)
        try:
            if not path.exists() or not path.is_file():
                raise ProbeError("PotPlayer's current file is unavailable.")
        except OSError as error:
            raise ProbeError("PotPlayer's current file is unavailable.") from error
        return path

    def _snapshot(self, require_active):
        if self.platform_name != "nt":
            raise ProbeError("PotPlayer monitoring requires Windows.")

        target = self.discoverer()
        if (
            target.process_name.casefold() != "potplayermini64.exe"
            or target.window_class != "PotPlayer64"
        ):
            raise ProbeError(
                "This PotPlayer architecture has not been verified."
            )
        if target.file_version not in self.SUPPORTED_RUNTIME_VERSIONS:
            raise ProbeError(
                "This PotPlayer build has not been verified for safe monitoring."
            )

        transport = self.transport_factory()
        try:
            state_before = transport.query(target.hwnd, POT_GET_PLAY_STATUS)
            reply = transport.query_filename(target.hwnd)
            filename = decode_filename_reply(
                reply,
                target.hwnd,
                allow_empty=state_before not in {1, 2},
            )
            state_after = transport.query(target.hwnd, POT_GET_PLAY_STATUS)
            if state_before != state_after:
                raise ProbeError("PotPlayer changed state during the query.")
            if state_before not in {-1, 0, 1, 2}:
                raise ProbeError("PotPlayer returned an unknown playback state.")

            if state_before not in {1, 2}:
                if require_active:
                    return None
                return {"state": state_before, "file": None}

            path = self._valid_path(filename)
            return {
                "state": state_before,
                "path": str(path),
                "file": path.name,
                "total_time_ms": transport.query(
                    target.hwnd, POT_GET_TOTAL_TIME
                ),
                "progress_time_ms": transport.query(
                    target.hwnd, POT_GET_PROGRESS_TIME
                ),
                "current_time_ms": transport.query(
                    target.hwnd, POT_GET_CURRENT_TIME
                ),
                "video_width": transport.query(
                    target.hwnd, POT_GET_VIDEO_WIDTH
                ),
                "video_height": transport.query(
                    target.hwnd, POT_GET_VIDEO_HEIGHT
                ),
                "video_fps_scaled": transport.query(
                    target.hwnd, POT_GET_VIDEO_FPS
                ),
            }
        finally:
            transport.close()

    def is_configured(self):
        return self.platform_name == "nt"

    def is_reachable(self):
        try:
            self._snapshot(require_active=False)
            self._last_reason = None
            return True
        except (OSError, ProbeError, RuntimeError, TypeError, ValueError) as error:
            self._last_reason = str(error)
            return False

    def now_playing(self):
        try:
            snapshot = self._snapshot(require_active=True)
        except (OSError, ProbeError, RuntimeError, TypeError, ValueError) as error:
            self._last_reason = str(error)
            return None

        self._last_reason = None
        if snapshot is None:
            return None
        settings = self._playback_settings()
        return {
            **snapshot,
            **settings,
            "selected_audio_index": None,
            "selected_audio_name": None,
        }

    def status(self):
        installed = self._installed()
        ready = self.is_reachable()
        if ready:
            return {
                "state": "ready",
                "ready": True,
                "installed": True,
                "running": True,
                "can_launch": False,
                "message": "PotPlayer getter-only monitoring is ready.",
            }
        return {
            "state": "setup_required" if installed else "unavailable",
            "ready": False,
            "installed": installed,
            "running": False,
            "can_launch": False,
            "message": (
                self._last_reason
                or "StreamGaffer could not find a supported PotPlayer instance."
            ),
        }
