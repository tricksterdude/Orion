import ctypes
import json
import re

from app.local_configuration import local_configuration


class MpvConfigurationError(RuntimeError):
    pass


class MpvIpcError(RuntimeError):
    pass


class MpvController:

    DEFAULT_PIPE = r"\\.\pipe\mpv"
    PIPE_PATTERN = re.compile(
        r"^\\\\\.\\pipe\\[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$"
    )

    def __init__(
        self,
        configuration=None,
        opener=None,
    ):

        self.configuration = (
            configuration or local_configuration
        )
        self.opener = opener or NamedPipeClient

    @classmethod
    def validate_pipe(cls, value):

        raw = str(value or "").strip()

        if not raw:
            return ""

        if cls.PIPE_PATTERN.fullmatch(raw) is None:
            raise MpvConfigurationError(
                "The mpv pipe name is invalid. "
                "Use a name like \\\\.\\pipe\\mpv."
            )

        return raw

    def pipe_name(self):

        try:
            media = self.configuration.read("media")
            playback = media.get("playback") or {}
        except Exception:
            return ""

        try:
            return self.validate_pipe(
                playback.get("mpv_ipc")
            )
        except MpvConfigurationError:
            return ""

    def is_configured(self):

        return bool(self.pipe_name())

    def is_reachable(self):

        if not self.is_configured():
            return False

        try:
            with self.opener(self.pipe_name()) as client:
                client.request(
                    ["get_property", "idle-active"]
                )
        except Exception:
            return False

        return True

    def now_playing(self):

        if not self.is_configured():
            return None

        try:
            with self.opener(self.pipe_name()) as client:
                return self._snapshot(client)
        except Exception:
            return None

    @staticmethod
    def _snapshot(client):

        idle = client.request(
            ["get_property", "idle-active"]
        )

        if idle is True:
            return None

        path = client.request(["get_property", "path"])

        if not str(path or "").strip():
            return None

        title = client.request(
            ["get_property", "media-title"]
        )
        filename = client.request(
            ["get_property", "filename"]
        )
        fps = _optional_property(
            client,
            "container-fps",
        )
        video = _optional_property(
            client,
            "video-params",
        )
        tracks = _optional_property(
            client,
            "current-tracks",
        )
        track_list = _optional_property(
            client,
            "track-list",
        )

        return {
            "path": str(path),
            "title": title or filename or path,
            "filename": filename or path,
            "fps": fps,
            "video": video if isinstance(video, dict) else {},
            "tracks": tracks if isinstance(tracks, dict) else {},
            "track_list": (
                track_list if isinstance(track_list, list) else []
            ),
        }


class NamedPipeClient:

    def __init__(self, name):

        self.name = name
        self._handle = None

    def __enter__(self):

        self._handle = _open_pipe(self.name)
        return self

    def __exit__(self, exc_type, exc, traceback):

        _close_pipe(self._handle)
        self._handle = None
        return False

    def request(self, command):

        message = json.dumps(
            {
                "command": command,
                "request_id": 1,
            },
            ensure_ascii=False,
        ).encode("utf-8") + b"\n"
        _write_pipe(self._handle, message)
        raw = _read_line(self._handle)

        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as error:
            raise MpvIpcError(
                "mpv returned an unreadable reply."
            ) from error

        if not isinstance(payload, dict):
            raise MpvIpcError(
                "mpv returned an unreadable reply."
            )

        if payload.get("error") not in (None, "success"):
            raise MpvIpcError(
                str(payload.get("error"))
            )

        return payload.get("data")


def _optional_property(client, name):

    try:
        return client.request(["get_property", name])
    except MpvIpcError:
        return None


def _kernel32():

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateFileW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
    ]
    kernel32.CreateFileW.restype = ctypes.c_void_p
    kernel32.WriteFile.argtypes = [
        ctypes.c_void_p,
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.c_void_p,
    ]
    kernel32.ReadFile.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.c_void_p,
    ]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    return kernel32


def _open_pipe(name):

    handle = _kernel32().CreateFileW(
        name,
        0x80000000 | 0x40000000,
        0,
        None,
        3,
        0,
        None,
    )
    invalid = ctypes.c_void_p(-1).value

    if not handle or handle == invalid:
        raise MpvIpcError(
            "mpv is not listening on that pipe."
        )

    return handle


def _write_pipe(handle, data):

    written = ctypes.c_uint32()
    ok = _kernel32().WriteFile(
        handle,
        data,
        len(data),
        ctypes.byref(written),
        None,
    )

    if not ok or written.value != len(data):
        raise MpvIpcError(
            "mpv did not accept the command."
        )


def _read_line(handle):

    kernel32 = _kernel32()
    buffer = ctypes.create_string_buffer(8192)
    read = ctypes.c_uint32()
    parts = []

    while sum(len(part) for part in parts) < 65536:
        ok = kernel32.ReadFile(
            handle,
            buffer,
            len(buffer),
            ctypes.byref(read),
            None,
        )

        if not ok or read.value == 0:
            break

        parts.append(buffer.raw[: read.value])

        if b"\n" in parts[-1]:
            break

    text = b"".join(parts)
    line, _separator, _rest = text.partition(b"\n")

    if not line:
        raise MpvIpcError(
            "mpv closed the pipe without a reply."
        )

    return line


def _close_pipe(handle):

    if handle:
        _kernel32().CloseHandle(handle)
