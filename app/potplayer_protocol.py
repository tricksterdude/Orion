"""Getter-only PotPlayer transport and standalone validation probe.

Only community-described POT_GET_* messages are sent; playback is never controlled.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
import threading
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path, PureWindowsPath

import psutil


WM_COPYDATA = 0x004A
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_USER = 0x0400

POT_GET_TOTAL_TIME = 0x5002
POT_GET_PROGRESS_TIME = 0x5003
POT_GET_CURRENT_TIME = 0x5004
POT_GET_PLAY_STATUS = 0x5006
POT_GET_PLAYFILE_NAME = 0x6020
POT_GET_VIDEO_WIDTH = 0x6030
POT_GET_VIDEO_HEIGHT = 0x6031
POT_GET_VIDEO_FPS = 0x6032

QUERY_TIMEOUT_MS = 750
CALLBACK_TIMEOUT_SECONDS = 1.0
MAX_COPYDATA_BYTES = 32 * 1024
EXPECTED_PROCESS_NAMES = {
    "potplayermini.exe",
    "potplayermini64.exe",
}
KNOWN_WINDOW_CLASSES = {
    "PotPlayer",
    "PotPlayer64",
}


class ProbeError(RuntimeError):
    """Raised when the protocol evidence is absent or ambiguous."""


@dataclass(frozen=True)
class PlayerWindow:
    hwnd: int
    process_id: int
    process_name: str
    executable: str
    file_version: str | None
    window_class: str


@dataclass(frozen=True)
class CopyDataReply:
    sender_hwnd: int
    data_type: int
    payload: bytes


@dataclass(frozen=True)
class PathEvidence:
    present: bool
    absolute: bool
    normal_file_path: bool
    exists: bool
    is_file: bool
    name: str | None
    matches_expected: bool | None


def signed_pointer_value(value):
    """Interpret a pointer-sized message result as a signed integer."""

    bits = ctypes.sizeof(ctypes.c_void_p) * 8
    unsigned = int(value) & ((1 << bits) - 1)
    sign_bit = 1 << (bits - 1)
    return unsigned - (1 << bits) if unsigned & sign_bit else unsigned


def decode_filename_reply(reply, target_hwnd, allow_empty=False):
    """Validate and decode one POT_GET_PLAYFILE_NAME callback."""

    if reply is None:
        raise ProbeError("PotPlayer did not return a filename callback.")

    if reply.data_type != POT_GET_PLAYFILE_NAME:
        raise ProbeError("PotPlayer returned an unexpected callback type.")

    if reply.sender_hwnd not in {0, int(target_hwnd)}:
        raise ProbeError("The filename callback came from another window.")

    payload = bytes(reply.payload)

    if not payload and allow_empty:
        return ""

    if not payload or len(payload) > MAX_COPYDATA_BYTES:
        raise ProbeError("The filename callback size is invalid.")

    if payload.endswith(b"\0"):
        payload = payload[:-1]

    if not payload or b"\0" in payload:
        raise ProbeError("The filename callback contains invalid NUL bytes.")

    try:
        return payload.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise ProbeError(
            "The filename callback is not strict UTF-8."
        ) from error


def path_evidence(value, expected_file=None, path_api=Path):
    """Return privacy-safe facts about a callback path."""

    raw = str(value or "").strip()
    windows_path = PureWindowsPath(raw)
    lowered = raw.casefold()
    normal = bool(
        raw
        and windows_path.is_absolute()
        and not lowered.startswith("\\\\.\\")
        and not lowered.startswith("\\\\?\\globalroot\\")
        and "://" not in raw
    )

    exists = False
    is_file = False

    if normal:
        try:
            candidate = path_api(raw)
            exists = candidate.exists()
            is_file = candidate.is_file()
        except OSError:
            pass

    matches_expected = None

    if expected_file is not None:
        try:
            actual_key = os.path.normcase(os.path.abspath(raw))
            expected_key = os.path.normcase(
                os.path.abspath(str(expected_file))
            )
            matches_expected = actual_key == expected_key
        except (OSError, TypeError, ValueError):
            matches_expected = False

    return PathEvidence(
        present=bool(raw),
        absolute=windows_path.is_absolute(),
        normal_file_path=normal,
        exists=exists,
        is_file=is_file,
        name=windows_path.name or None,
        matches_expected=matches_expected,
    )


def observe_protocol(transport, target, expected_file=None):
    """Collect a read-only, same-window PotPlayer observation."""

    first_status = transport.query(
        target.hwnd,
        POT_GET_PLAY_STATUS,
    )
    total_time = transport.query(target.hwnd, POT_GET_TOTAL_TIME)
    progress_time = transport.query(
        target.hwnd,
        POT_GET_PROGRESS_TIME,
    )
    current_time = transport.query(
        target.hwnd,
        POT_GET_CURRENT_TIME,
    )
    width = transport.query(target.hwnd, POT_GET_VIDEO_WIDTH)
    height = transport.query(target.hwnd, POT_GET_VIDEO_HEIGHT)
    fps_scaled = transport.query(target.hwnd, POT_GET_VIDEO_FPS)
    reply = transport.query_filename(target.hwnd)
    filename = decode_filename_reply(
        reply,
        target.hwnd,
        allow_empty=first_status not in {1, 2},
    )
    second_status = transport.query(
        target.hwnd,
        POT_GET_PLAY_STATUS,
    )

    statuses_match = first_status == second_status
    active_candidate = statuses_match and first_status in {1, 2}
    path = path_evidence(filename, expected_file=expected_file)
    trustworthy_candidate = bool(
        active_candidate
        and path.normal_file_path
        and path.exists
        and path.is_file
        and path.matches_expected is not False
    )

    return {
        "protocol": "unofficial-community-evidence",
        "observation_only": True,
        "target": {
            "process_id": target.process_id,
            "process_name": target.process_name,
            "file_version": target.file_version,
            "window_class": target.window_class,
        },
        "values": {
            "status_before": first_status,
            "status_after": second_status,
            "statuses_match": statuses_match,
            "total_time_ms": total_time,
            "progress_time_ms": progress_time,
            "current_time_ms": current_time,
            "video_width": width,
            "video_height": height,
            "video_fps_scaled": fps_scaled,
        },
        "callback": {
            "data_type": reply.data_type,
            "sender_matches_target": reply.sender_hwnd
            in {0, target.hwnd},
            "payload_bytes": len(reply.payload),
        },
        "path": asdict(path),
        "active_candidate": active_candidate,
        "trustworthy_candidate": trustworthy_candidate,
    }


if os.name == "nt":
    from ctypes import wintypes

    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(
        LRESULT,
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    )

    class COPYDATASTRUCT(ctypes.Structure):
        _fields_ = [
            ("dwData", ctypes.c_size_t),
            ("cbData", wintypes.DWORD),
            ("lpData", ctypes.c_void_p),
        ]

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]

    class VS_FIXEDFILEINFO(ctypes.Structure):
        _fields_ = [
            ("dwSignature", wintypes.DWORD),
            ("dwStrucVersion", wintypes.DWORD),
            ("dwFileVersionMS", wintypes.DWORD),
            ("dwFileVersionLS", wintypes.DWORD),
            ("dwProductVersionMS", wintypes.DWORD),
            ("dwProductVersionLS", wintypes.DWORD),
            ("dwFileFlagsMask", wintypes.DWORD),
            ("dwFileFlags", wintypes.DWORD),
            ("dwFileOS", wintypes.DWORD),
            ("dwFileType", wintypes.DWORD),
            ("dwFileSubtype", wintypes.DWORD),
            ("dwFileDateMS", wintypes.DWORD),
            ("dwFileDateLS", wintypes.DWORD),
        ]


def executable_file_version(path):
    """Read an executable's numeric file version without launching it."""

    if os.name != "nt":
        return None

    version = ctypes.WinDLL("version", use_last_error=True)
    version.GetFileVersionInfoSizeW.restype = wintypes.DWORD
    version.GetFileVersionInfoSizeW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    version.GetFileVersionInfoW.restype = wintypes.BOOL
    version.GetFileVersionInfoW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    version.VerQueryValueW.restype = wintypes.BOOL
    version.VerQueryValueW.argtypes = [
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.UINT),
    ]
    unused = wintypes.DWORD()
    size = version.GetFileVersionInfoSizeW(
        str(path),
        ctypes.byref(unused),
    )

    if not size:
        return None

    buffer = ctypes.create_string_buffer(size)

    if not version.GetFileVersionInfoW(
        str(path),
        0,
        size,
        buffer,
    ):
        return None

    pointer = ctypes.c_void_p()
    length = wintypes.UINT()

    if not version.VerQueryValueW(
        buffer,
        "\\",
        ctypes.byref(pointer),
        ctypes.byref(length),
    ):
        return None

    info = ctypes.cast(
        pointer,
        ctypes.POINTER(VS_FIXEDFILEINFO),
    ).contents
    parts = (
        info.dwFileVersionMS >> 16,
        info.dwFileVersionMS & 0xFFFF,
        info.dwFileVersionLS >> 16,
        info.dwFileVersionLS & 0xFFFF,
    )
    return ".".join(str(part) for part in parts)


class WindowsPotPlayerTransport:
    """Small Win32 transport containing getter messages only."""

    SMTO_BLOCK = 0x0001
    SMTO_ABORTIFHUNG = 0x0002
    SMTO_ERRORONEXIT = 0x0020
    HWND_MESSAGE = -3

    def __init__(self):
        if os.name != "nt":
            raise ProbeError("The PotPlayer probe requires Windows.")

        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._ready = threading.Event()
        self._reply_event = threading.Event()
        self._reply = None
        self._receiver_hwnd = 0
        self._receiver_error = None
        self._class_name = (
            f"StreamGafferPotPlayerProbe_{os.getpid()}_{uuid.uuid4().hex}"
        )
        self._wndproc = WNDPROC(self._window_proc)
        self._configure_signatures()
        self._thread = threading.Thread(
            target=self._message_loop,
            name="potplayer-probe-receiver",
            daemon=True,
        )
        self._thread.start()

        if not self._ready.wait(2.0):
            raise ProbeError("The private callback window did not start.")

        if self._receiver_error is not None:
            raise ProbeError(str(self._receiver_error))

    def _configure_signatures(self):
        self.kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        self.kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        self.user32.CreateWindowExW.restype = wintypes.HWND
        self.user32.RegisterClassW.restype = wintypes.ATOM
        self.user32.RegisterClassW.argtypes = [
            ctypes.POINTER(WNDCLASSW),
        ]
        self.user32.CreateWindowExW.argtypes = [
            wintypes.DWORD,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.HWND,
            wintypes.HMENU,
            wintypes.HINSTANCE,
            ctypes.c_void_p,
        ]
        self.user32.DefWindowProcW.restype = LRESULT
        self.user32.DefWindowProcW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        self.user32.DestroyWindow.restype = wintypes.BOOL
        self.user32.DestroyWindow.argtypes = [wintypes.HWND]
        self.user32.PostQuitMessage.restype = None
        self.user32.PostQuitMessage.argtypes = [ctypes.c_int]
        self.user32.GetMessageW.restype = wintypes.BOOL
        self.user32.GetMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG),
            wintypes.HWND,
            wintypes.UINT,
            wintypes.UINT,
        ]
        self.user32.TranslateMessage.restype = wintypes.BOOL
        self.user32.TranslateMessage.argtypes = [
            ctypes.POINTER(wintypes.MSG),
        ]
        self.user32.DispatchMessageW.restype = LRESULT
        self.user32.DispatchMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG),
        ]
        self.user32.PostMessageW.restype = wintypes.BOOL
        self.user32.PostMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        self.user32.UnregisterClassW.restype = wintypes.BOOL
        self.user32.UnregisterClassW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.HINSTANCE,
        ]
        self.user32.SendMessageTimeoutW.restype = wintypes.LPARAM
        self.user32.SendMessageTimeoutW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
            wintypes.UINT,
            wintypes.UINT,
            ctypes.POINTER(ctypes.c_size_t),
        ]

    def _window_proc(self, hwnd, message, wparam, lparam):
        if message == WM_COPYDATA and lparam:
            structure = ctypes.cast(
                lparam,
                ctypes.POINTER(COPYDATASTRUCT),
            ).contents
            size = int(structure.cbData)

            if 0 < size <= MAX_COPYDATA_BYTES and structure.lpData:
                payload = ctypes.string_at(structure.lpData, size)
            else:
                payload = b""

            self._reply = CopyDataReply(
                sender_hwnd=int(wparam),
                data_type=int(structure.dwData),
                payload=payload,
            )
            self._reply_event.set()
            return 1

        if message == WM_CLOSE:
            self.user32.DestroyWindow(hwnd)
            return 0

        if message == WM_DESTROY:
            self.user32.PostQuitMessage(0)
            return 0

        return self.user32.DefWindowProcW(
            hwnd,
            message,
            wparam,
            lparam,
        )

    def _message_loop(self):
        try:
            instance = self.kernel32.GetModuleHandleW(None)
            window_class = WNDCLASSW()
            window_class.lpfnWndProc = self._wndproc
            window_class.hInstance = instance
            window_class.lpszClassName = self._class_name

            if not self.user32.RegisterClassW(
                ctypes.byref(window_class)
            ):
                raise ctypes.WinError(ctypes.get_last_error())

            hwnd = self.user32.CreateWindowExW(
                0,
                self._class_name,
                self._class_name,
                0,
                0,
                0,
                0,
                0,
                self.HWND_MESSAGE,
                None,
                instance,
                None,
            )

            if not hwnd:
                raise ctypes.WinError(ctypes.get_last_error())

            self._receiver_hwnd = int(hwnd)
            self._ready.set()
            message = wintypes.MSG()

            while self.user32.GetMessageW(
                ctypes.byref(message),
                None,
                0,
                0,
            ) > 0:
                self.user32.TranslateMessage(ctypes.byref(message))
                self.user32.DispatchMessageW(ctypes.byref(message))
            self.user32.UnregisterClassW(self._class_name, instance)
        except Exception as error:
            self._receiver_error = error
            self._ready.set()

    def query(self, target_hwnd, command):
        result = ctypes.c_size_t()
        ctypes.set_last_error(0)
        succeeded = self.user32.SendMessageTimeoutW(
            target_hwnd,
            WM_USER,
            command,
            0,
            self.SMTO_BLOCK
            | self.SMTO_ABORTIFHUNG
            | self.SMTO_ERRORONEXIT,
            QUERY_TIMEOUT_MS,
            ctypes.byref(result),
        )

        if not succeeded:
            error = ctypes.get_last_error()
            label = f"Win32 error {error}" if error else "timeout"
            raise ProbeError(
                f"PotPlayer query 0x{command:04x} failed: {label}."
            )

        return signed_pointer_value(result.value)

    def query_filename(self, target_hwnd):
        self._reply = None
        self._reply_event.clear()
        result = ctypes.c_size_t()
        ctypes.set_last_error(0)
        succeeded = self.user32.SendMessageTimeoutW(
            target_hwnd,
            WM_USER,
            POT_GET_PLAYFILE_NAME,
            self._receiver_hwnd,
            self.SMTO_BLOCK
            | self.SMTO_ABORTIFHUNG
            | self.SMTO_ERRORONEXIT,
            QUERY_TIMEOUT_MS,
            ctypes.byref(result),
        )

        if not succeeded:
            error = ctypes.get_last_error()
            label = f"Win32 error {error}" if error else "timeout"
            raise ProbeError(
                "PotPlayer filename query failed: " + label + "."
            )

        if not self._reply_event.wait(CALLBACK_TIMEOUT_SECONDS):
            raise ProbeError("PotPlayer filename callback timed out.")

        return self._reply

    def close(self):
        if self._receiver_hwnd:
            self.user32.PostMessageW(
                self._receiver_hwnd,
                WM_CLOSE,
                0,
                0,
            )
            self._thread.join(timeout=1.0)


def discover_windows():
    """Find exact PotPlayer processes/windows without reading titles."""

    if os.name != "nt":
        raise ProbeError("The PotPlayer probe requires Windows.")

    process_details = {}

    try:
        processes = psutil.process_iter(["pid", "name", "exe"])

        for process in processes:
            try:
                name = str(process.info.get("name") or "")

                if name.casefold() not in EXPECTED_PROCESS_NAMES:
                    continue

                executable = str(process.info.get("exe") or "")

                if not executable:
                    raise ProbeError(
                        "A PotPlayer process could not be identified. "
                        "Check for an elevation mismatch."
                    )

                runtime_dll = (
                    Path(executable).parent / "PotPlayer64.dll"
                )
                version_path = (
                    runtime_dll if runtime_dll.is_file() else executable
                )
                process_details[int(process.info["pid"])] = (
                    name,
                    executable,
                    executable_file_version(version_path),
                )
            except (psutil.AccessDenied, psutil.NoSuchProcess):
                raise ProbeError(
                    "A PotPlayer process could not be inspected. "
                    "Check for an elevation mismatch."
                )
    except psutil.Error as error:
        raise ProbeError("PotPlayer process discovery failed.") from error

    if not process_details:
        raise ProbeError("No running PotPlayer process was found.")

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    windows = []
    callback_type = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HWND,
        wintypes.LPARAM,
    )
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    ]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.GetClassNameW.argtypes = [
        wintypes.HWND,
        wintypes.LPWSTR,
        ctypes.c_int,
    ]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.EnumWindows.argtypes = [
        callback_type,
        wintypes.LPARAM,
    ]

    def collect(hwnd, _):
        process_id = wintypes.DWORD()

        if not user32.GetWindowThreadProcessId(
            hwnd,
            ctypes.byref(process_id),
        ):
            return True

        details = process_details.get(int(process_id.value))

        if details is None:
            return True

        buffer = ctypes.create_unicode_buffer(256)
        length = user32.GetClassNameW(hwnd, buffer, len(buffer))

        if not length:
            return True

        name, executable, version = details
        windows.append(
            PlayerWindow(
                hwnd=int(hwnd),
                process_id=int(process_id.value),
                process_name=name,
                executable=executable,
                file_version=version,
                window_class=buffer.value,
            )
        )
        return True

    callback = callback_type(collect)

    if not user32.EnumWindows(callback, 0):
        raise ProbeError("Top-level window discovery failed.")

    candidates = [
        window
        for window in windows
        if window.window_class in KNOWN_WINDOW_CLASSES
    ]
    process_ids = set(process_details)

    if len(process_ids) != 1:
        raise ProbeError(
            "Multiple PotPlayer processes are running; refusing ambiguity."
        )

    if len(candidates) != 1:
        classes = sorted({window.window_class for window in windows})
        raise ProbeError(
            "Expected one known PotPlayer window; observed classes: "
            + ", ".join(classes)
        )

    return candidates[0]


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description=(
            "Query PotPlayer's unofficial getter-only Windows messages."
        )
    )
    parser.add_argument(
        "--expected-file",
        type=Path,
        help=(
            "Known local file for equality checking. Its full path is "
            "never printed."
        ),
    )
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    transport = None

    try:
        target = discover_windows()
        transport = WindowsPotPlayerTransport()
        report = observe_protocol(
            transport,
            target,
            expected_file=args.expected_file,
        )
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0 if report["trustworthy_candidate"] else 2
    except ProbeError as error:
        print(
            json.dumps(
                {
                    "observation_only": True,
                    "status": "unavailable",
                    "reason": str(error),
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 2
    finally:
        if transport is not None:
            transport.close()


if __name__ == "__main__":
    sys.exit(main())
