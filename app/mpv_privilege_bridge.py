import ctypes
import json
import os
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

from app.product_identity import running_packaged_install
from app.windows_named_pipe import (
    PipeIpcError,
    close_pipe,
    open_pipe,
    read_line,
    write_pipe,
)

BRIDGE_PIPE = r"\\.\pipe\streamgaffer-mpv-bridge"
HELPER_EXECUTABLE_NAME = "mpv_elevation_helper.exe"

# Any process that talks to the bridge - including a compromised
# Medium-integrity one - can only ever ask one of these two read-only
# questions. Neither the command mpv runs nor the pipe it's asked about
# ever comes from the caller: both are read from local_configuration by
# MpvController itself, the same source the unelevated detection path
# already trusts. This is what keeps the elevated helper from being a
# generic "run anything as admin" bridge.
WHITELISTED_OPS = frozenset({"is_reachable", "now_playing"})

ERROR_CANCELLED = 1223

# A distinct object (never a value a real response could hold - JSON
# responses use None legitimately, e.g. now_playing() while mpv is idle)
# so "the bridge didn't answer" can never be confused with "the bridge
# answered with null".
_NO_RESPONSE = object()


class ElevatedMpvBridge:
    """Client-side handle used by MpvController at Medium integrity.

    Talks to the bridge pipe served by the elevated helper. If nothing is
    listening yet, launches the helper once (a single UAC prompt) and
    retries briefly. Deliberately conservative about re-prompting:
    a decline is remembered for the rest of this process's life, and any
    other failed launch is not retried for LAUNCH_COOLDOWN_SECONDS - a
    caller polling every few seconds (e.g. the mpv playback watcher) must
    never turn into a repeated UAC prompt.
    """

    LAUNCH_COOLDOWN_SECONDS = 60.0
    STARTUP_RETRY_ATTEMPTS = 5
    STARTUP_RETRY_DELAY_SECONDS = 1.0

    def __init__(
        self,
        transact=None,
        launcher=None,
        pipe_name=None,
        clock=None,
        sleep=None,
    ):

        self.transact = transact or _default_transact
        self.launcher = launcher or launch_elevated_helper
        self.pipe_name = pipe_name or BRIDGE_PIPE
        self._clock = clock or time.monotonic
        self._sleep = sleep or time.sleep
        self._declined = False
        self._last_launch_attempt = None
        self._lock = threading.Lock()

    def request(self, op):

        if op not in WHITELISTED_OPS:
            raise ValueError(
                f"Unsupported elevated mpv operation: {op!r}"
            )

        response = self._send(op)

        if response is not _NO_RESPONSE:
            return response

        if not self._try_launch():
            return None

        for _ in range(self.STARTUP_RETRY_ATTEMPTS):

            self._sleep(self.STARTUP_RETRY_DELAY_SECONDS)
            response = self._send(op)

            if response is not _NO_RESPONSE:
                return response

        return None

    def _send(self, op):

        try:
            payload = self.transact(self.pipe_name, op)
        except (PipeIpcError, UnicodeError, json.JSONDecodeError):
            return _NO_RESPONSE

        if not isinstance(payload, dict) or "error" in payload:
            return _NO_RESPONSE

        return payload.get("data")

    def _try_launch(self):

        with self._lock:

            if self._declined:
                return False

            now = self._clock()

            if (
                self._last_launch_attempt is not None
                and now - self._last_launch_attempt
                < self.LAUNCH_COOLDOWN_SECONDS
            ):
                return False

            self._last_launch_attempt = now
            result = self.launcher()

        if result == "declined":
            self._declined = True
            return False

        return result == "started"


class NoFurtherElevation:
    """Bridge stand-in used inside the elevated helper itself.

    The helper's own MpvController must never try to elevate again if its
    (already-elevated) pipe access somehow still fails - that would be a
    recursive UAC prompt loop from an elevated process trying to elevate
    itself further.
    """

    @staticmethod
    def request(op):

        return None


def _json_line(payload):

    return json.dumps(
        payload, ensure_ascii=False
    ).encode("utf-8") + b"\n"


def _default_transact(pipe_name, op):

    handle = open_pipe(pipe_name)

    try:
        write_pipe(handle, _json_line({"op": op}))
        raw = read_line(handle)
    finally:
        close_pipe(handle)

    return json.loads(raw.decode("utf-8"))


def _handle_request(raw, controller_factory):

    try:
        payload = json.loads(raw.decode("utf-8"))
        op = payload.get("op") if isinstance(payload, dict) else None
    except (UnicodeError, json.JSONDecodeError):
        return _json_line({"error": "bad_request"})

    if op not in WHITELISTED_OPS:
        return _json_line({"error": "unsupported_operation"})

    controller = controller_factory()

    try:
        if op == "is_reachable":
            return _json_line({"data": controller.is_reachable()})

        return _json_line({"data": controller.now_playing()})
    except Exception as error:
        return _json_line({"error": str(error)})


def run_bridge_server(parent_pid, mpv_controller_factory=None, pipe_name=None):
    """Entry point for the small elevated helper process.

    Serves the bridge pipe for as long as the parent StreamGaffer process
    (parent_pid) is alive, then exits - this is a companion process, not
    a standing service, and must not outlive the app that launched it.
    """

    from app.mpv_controller import MpvController

    controller_factory = mpv_controller_factory or (
        lambda: MpvController(elevated_bridge=NoFurtherElevation())
    )
    pipe_name = pipe_name or BRIDGE_PIPE

    _exit_when_parent_process_dies(parent_pid)

    while True:

        handle = _create_bridge_pipe(pipe_name)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        connected = kernel32.ConnectNamedPipe(handle, None)

        if not connected and ctypes.get_last_error() != _ERROR_PIPE_CONNECTED:
            close_pipe(handle)
            continue

        try:
            while True:

                try:
                    raw = read_line(handle)
                except PipeIpcError:
                    break

                write_pipe(
                    handle,
                    _handle_request(raw, controller_factory),
                )
        finally:
            kernel32.DisconnectNamedPipe(handle)
            close_pipe(handle)


_ERROR_PIPE_CONNECTED = 535

_SYNCHRONIZE = 0x00100000


def _exit_when_parent_process_dies(parent_pid):

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.OpenProcess(_SYNCHRONIZE, False, parent_pid)

    if not handle:
        # Best-effort - if we can't watch the parent, the helper still
        # answers requests correctly, it just won't self-exit promptly
        # once StreamGaffer closes.
        return

    def _watch():

        kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)
        os._exit(0)

    thread = threading.Thread(
        target=_watch,
        name="mpv-helper-parent-watch",
        daemon=True,
    )
    thread.start()


_PIPE_ACCESS_DUPLEX = 0x00000003
_PIPE_TYPE_BYTE = 0x00000000
_PIPE_READMODE_BYTE = 0x00000000
_PIPE_WAIT = 0x00000000
_PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
_PIPE_UNLIMITED_INSTANCES = 255
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


class _SECURITY_ATTRIBUTES(ctypes.Structure):

    _fields_ = [
        ("nLength", wintypes.DWORD),
        ("lpSecurityDescriptor", wintypes.LPVOID),
        ("bInheritHandle", wintypes.BOOL),
    ]


class _SID_AND_ATTRIBUTES(ctypes.Structure):

    _fields_ = [
        ("Sid", wintypes.LPVOID),
        ("Attributes", wintypes.DWORD),
    ]


class _TOKEN_USER(ctypes.Structure):

    _fields_ = [("User", _SID_AND_ATTRIBUTES)]


_TOKEN_QUERY = 0x0008
_TOKEN_USER_CLASS = 1
_SDDL_REVISION_1 = 1


def _current_user_sid_string():

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    token_handle = wintypes.HANDLE()

    if not advapi32.OpenProcessToken(
        kernel32.GetCurrentProcess(),
        _TOKEN_QUERY,
        ctypes.byref(token_handle),
    ):
        raise OSError("Could not open the current process token.")

    try:
        size = wintypes.DWORD()
        advapi32.GetTokenInformation(
            token_handle, _TOKEN_USER_CLASS, None, 0, ctypes.byref(size)
        )
        buffer = ctypes.create_string_buffer(size.value)

        if not advapi32.GetTokenInformation(
            token_handle,
            _TOKEN_USER_CLASS,
            buffer,
            size,
            ctypes.byref(size),
        ):
            raise OSError(
                "Could not read the current user's SID from the "
                "process token."
            )

        token_user = ctypes.cast(
            buffer, ctypes.POINTER(_TOKEN_USER)
        ).contents

        sid_string_ptr = wintypes.LPWSTR()

        if not advapi32.ConvertSidToStringSidW(
            token_user.User.Sid, ctypes.byref(sid_string_ptr)
        ):
            raise OSError(
                "Could not convert the current user's SID to text."
            )

        try:
            return sid_string_ptr.value
        finally:
            kernel32.LocalFree(sid_string_ptr)
    finally:
        kernel32.CloseHandle(token_handle)


def _bridge_security_attributes():
    """Builds the bridge pipe's own security descriptor.

    A pipe created by this (elevated) helper otherwise inherits a High
    mandatory label, and Windows' Mandatory Integrity Control (MIC) then
    refuses a write-up connection from StreamGaffer's own Medium-integrity
    process - the exact problem this helper exists to work around for
    mpv's pipe. Setting this pipe's own label down to Medium makes
    StreamGaffer's connection an equal-integrity access, which MIC does
    not block. The DACL still restricts that access to this signed-in
    user only, not "Everyone" - nothing else on the machine can talk to
    an elevated process through this pipe.
    """

    user_sid = _current_user_sid_string()
    sddl = f"D:(A;;GA;;;{user_sid})S:(ML;;NW;;;ME)"

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    security_descriptor = ctypes.c_void_p()

    if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        sddl,
        _SDDL_REVISION_1,
        ctypes.byref(security_descriptor),
        None,
    ):
        raise OSError(
            "Could not build the bridge pipe's security descriptor."
        )

    attributes = _SECURITY_ATTRIBUTES()
    attributes.nLength = ctypes.sizeof(_SECURITY_ATTRIBUTES)
    attributes.lpSecurityDescriptor = security_descriptor
    attributes.bInheritHandle = False

    return attributes, security_descriptor


def _create_bridge_pipe(pipe_name):

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    attributes, security_descriptor = _bridge_security_attributes()

    try:
        handle = kernel32.CreateNamedPipeW(
            pipe_name,
            _PIPE_ACCESS_DUPLEX,
            (
                _PIPE_TYPE_BYTE
                | _PIPE_READMODE_BYTE
                | _PIPE_WAIT
                | _PIPE_REJECT_REMOTE_CLIENTS
            ),
            _PIPE_UNLIMITED_INSTANCES,
            8192,
            8192,
            0,
            ctypes.byref(attributes),
        )
    finally:
        kernel32.LocalFree(security_descriptor)

    if handle == _INVALID_HANDLE_VALUE:
        raise OSError(
            "Could not create the bridge pipe "
            f"(Windows error {ctypes.get_last_error()})."
        )

    return handle


class _SHELLEXECUTEINFOW(ctypes.Structure):

    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("fMask", ctypes.c_ulong),
        ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR),
        ("lpFile", wintypes.LPCWSTR),
        ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR),
        ("nShow", ctypes.c_int),
        ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", wintypes.LPVOID),
        ("lpClass", wintypes.LPCWSTR),
        ("hKeyClass", wintypes.HANDLE),
        ("dwHotKey", wintypes.DWORD),
        ("hIconOrMonitor", wintypes.HANDLE),
        ("hProcess", wintypes.HANDLE),
    ]


_SEE_MASK_NOCLOSEPROCESS = 0x00000040
_SEE_MASK_FLAG_NO_UI = 0x00000400
_SW_HIDE = 0


def _helper_command(argv0=None, packaged=None):

    executable = argv0 or sys.argv[0]
    parent_pid = os.getpid()

    if running_packaged_install(argv0=executable, packaged=packaged):
        helper_path = (
            Path(executable).resolve().parent / HELPER_EXECUTABLE_NAME
        )
        return str(helper_path), f"--parent-pid {parent_pid}"

    script_path = (
        Path(__file__).resolve().parents[1]
        / "scripts"
        / "mpv_elevation_helper.py"
    )
    return sys.executable, f'"{script_path}" --parent-pid {parent_pid}'


def launch_elevated_helper():
    """Starts the elevated helper via a single UAC ("runas") prompt.

    Returns "started" once the helper process launches, "declined" if the
    user cancels the UAC prompt (ElevatedMpvBridge remembers this and
    never asks again this run), or "error" for anything else.
    """

    executable, parameters = _helper_command()

    execute_info = _SHELLEXECUTEINFOW()
    execute_info.cbSize = ctypes.sizeof(_SHELLEXECUTEINFOW)
    execute_info.fMask = (
        _SEE_MASK_NOCLOSEPROCESS | _SEE_MASK_FLAG_NO_UI
    )
    execute_info.lpVerb = "runas"
    execute_info.lpFile = executable
    execute_info.lpParameters = parameters
    execute_info.nShow = _SW_HIDE

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)

    if not shell32.ShellExecuteExW(ctypes.byref(execute_info)):
        error = ctypes.get_last_error()
        return "declined" if error == ERROR_CANCELLED else "error"

    if execute_info.hProcess:
        ctypes.WinDLL(
            "kernel32", use_last_error=True
        ).CloseHandle(execute_info.hProcess)

    return "started"
