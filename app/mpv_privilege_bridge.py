import ctypes
import functools
import json
import os
import sys
import threading
import time
from collections import namedtuple
from ctypes import wintypes
from pathlib import Path

from app.mpv_helper_protection import (
    ensure_protected_copy,
    protected_copy_exists,
    resolve_helper_launch_path,
)
from app.product_identity import running_packaged_install
from app.windows_named_pipe import (
    PipeBusyError,
    PipeIpcError,
    close_pipe,
    open_pipe,
    pipe_server_process_id,
    read_line,
    write_pipe,
)

BRIDGE_PIPE = r"\\.\pipe\streamgaffer-mpv-bridge"
HELPER_EXECUTABLE_NAME = "mpv_elevation_helper.exe"
# The compiled helper is its own folder (exe plus the runtime files it loads)
# inside the install folder, like desktop_window and tray_app.
HELPER_FOLDER_NAME = "mpv_elevation_helper"

# Any process that talks to the bridge - including a compromised
# Medium-integrity one - can only ever ask for one of these fixed
# operations, never a caller-supplied command. "close", "toggle_pause",
# "nudge_audio" and the two set_*_track ops are the non-read-only
# entries: the worst any of them lets a caller do is quit mpv, toggle its
# pause state, jump one second forward and back in a network stream, or
# switch its current track, always the same hardcoded IPC command shape
# every time - every one of them except the track ops
# takes no parameter at all, and the two track ops only ever accept a
# plain integer index, validated (via int()) on both sides before it
# ever reaches mpv. There is no op that lets a caller choose the mpv
# property being set or the command being run - only StreamGaffer's own
# code decides that, the same as every op here. Neither the pipe being
# asked about nor which property a track op targets ever comes from
# the caller: the pipe is read from local_configuration by
# MpvController itself, the same source the unelevated detection path
# already trusts. This is what keeps the elevated helper from being a
# generic "run anything as admin" bridge.
WHITELISTED_OPS = frozenset(
    {
        "is_reachable",
        "now_playing",
        "close",
        "toggle_pause",
        "nudge_audio",
        "set_audio_track",
        "set_subtitle_track",
    }
)

# Ops that carry a plain integer parameter (the track index) - every
# other whitelisted op ignores whatever is sent as a parameter.
_PARAMETERISED_OPS = frozenset({"set_audio_track", "set_subtitle_track"})

ERROR_CANCELLED = 1223

# How long the StreamGaffer side waits for a busy bridge pipe to free an
# instance, and then for the helper's reply, before giving up on that
# one request.
BRIDGE_BUSY_WAIT_SECONDS = 3.0
BRIDGE_REPLY_TIMEOUT_SECONDS = 10.0

# A distinct object (never a value a real response could hold - JSON
# responses use None legitimately, e.g. now_playing() while mpv is idle)
# so "the bridge didn't answer" can never be confused with "the bridge
# answered with null".
_NO_RESPONSE = object()

# The helper we launched is running but every pipe instance was busy.
# Unlike _NO_RESPONSE this must never lead to launching another helper.
_BUSY = object()


def _is_whitelisted_op(op):

    # isinstance first: an unhashable value (a list or dict from a
    # malformed request) would otherwise raise TypeError inside the
    # frozenset membership test.
    return isinstance(op, str) and op in WHITELISTED_OPS


class UntrustedPipeServerError(PipeIpcError):
    """The bridge pipe is being served by a process we didn't launch."""


# What a launcher returns: status is "started", "declined" or "error";
# process is the HelperProcess when status is "started", else None.
HelperLaunch = namedtuple("HelperLaunch", ["status", "process"])


class HelperProcess:
    """The elevated helper process this StreamGaffer process launched.

    Holds the process handle ShellExecuteEx returned for as long as
    StreamGaffer runs. Keeping it open is what makes the PID check on the
    bridge pipe meaningful: Windows can't recycle a PID while any handle
    to that process is still open.
    """

    _WAIT_TIMEOUT = 0x00000102

    def __init__(self, handle, pid):

        self.handle = handle
        self.pid = pid

    def is_alive(self):

        if not self.handle:
            return False

        return (
            _kernel32().WaitForSingleObject(self.handle, 0)
            == self._WAIT_TIMEOUT
        )

    def close(self):

        if self.handle:
            _kernel32().CloseHandle(self.handle)
            self.handle = None


class ElevatedMpvBridge:
    """Client-side handle used by MpvController at Medium integrity.

    Talks to the bridge pipe served by the elevated helper. Only ever
    trusts a pipe served by the exact helper process this bridge launched
    (checked with GetNamedPipeServerProcessId): if there's no such helper
    yet, launches it once (a single UAC prompt) and retries briefly.
    Deliberately conservative about re-prompting: a decline is remembered
    for the rest of this process's life, a helper that's still running is
    never launched a second time, and any other failed launch is not
    retried for LAUNCH_COOLDOWN_SECONDS - a caller polling every few
    seconds (e.g. the mpv playback watcher) must never turn into a
    repeated UAC prompt.

    StreamGaffer uses one shared instance process-wide (see
    shared_elevated_bridge) so every MpvController shares one launch
    decision, one decline and one cooldown.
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
        setup_complete=None,
    ):

        self.transact = transact or _default_transact
        self.launcher = launcher or launch_elevated_helper
        self.pipe_name = pipe_name or BRIDGE_PIPE
        self._clock = clock or time.monotonic
        self._sleep = sleep or time.sleep
        # Gates the automatic background launch below - never the first
        # one, which must go through an explained, explicit user action
        # (the Setup toggle) instead of a surprise UAC prompt appearing
        # mid-film. See app/mpv_helper_protection.py's module docstring.
        # A dev/source install has no protected copy to check for at all
        # (and a different threat model), so it's always considered set
        # up already, matching the behaviour this class has always had.
        self._setup_complete = setup_complete or (
            lambda: (
                not running_packaged_install()
                or protected_copy_exists(HELPER_EXECUTABLE_NAME)
            )
        )
        self._declined = False
        self._last_launch_attempt = None
        self._helper = None
        self._lock = threading.Lock()

    def request(self, op, param=None):

        if not _is_whitelisted_op(op):
            raise ValueError(
                f"Unsupported elevated mpv operation: {op!r}"
            )

        if op in _PARAMETERISED_OPS:
            try:
                param = int(param)
            except (TypeError, ValueError):
                raise ValueError(
                    f"{op} needs a plain integer track index, "
                    f"got {param!r}"
                )
        else:
            param = None

        response = self._send(op, param)

        if response is _BUSY:
            return None

        if response is not _NO_RESPONSE:
            return response

        if not self._try_launch():
            return None

        for _ in range(self.STARTUP_RETRY_ATTEMPTS):

            self._sleep(self.STARTUP_RETRY_DELAY_SECONDS)

            helper = self._helper

            if helper is None or not helper.is_alive():
                return None

            response = self._send(op, param)

            if response is _BUSY:
                return None

            if response is not _NO_RESPONSE:
                return response

        return None

    def _send(self, op, param=None):

        helper = self._helper

        # Nothing we launched is running, so whatever might be serving
        # the bridge pipe right now isn't ours - don't even connect.
        if helper is None or not helper.is_alive():
            return _NO_RESPONSE

        try:
            payload = self.transact(
                self.pipe_name, op, helper.pid, param
            )
        except PipeBusyError:
            return _BUSY
        except (PipeIpcError, UnicodeError, json.JSONDecodeError):
            return _NO_RESPONSE

        if not isinstance(payload, dict) or "error" in payload:
            return _NO_RESPONSE

        return payload.get("data")

    def needs_setup(self):
        """Whether Stremio/mpv detection still needs its one-time Setup
        step, for a dashboard notice to point at - see the module
        docstring above and app/mpv_helper_protection.py."""

        return not self._setup_complete()

    def _try_launch(self):

        if not self._setup_complete():
            # The very first elevation must come from an explicit,
            # explained Setup action (see setup_now() below and
            # needs_setup() for how a caller surfaces that), never fire
            # silently from here - this is the normal background path
            # every real mpv/is_reachable/etc. request goes through.
            return False

        return self._launch_locked()

    def setup_now(self):
        """Explicit, user-initiated first elevation (the Setup toggle).

        Unlike _try_launch(), this runs regardless of needs_setup() -
        this call *is* the one-time consent needs_setup() is waiting
        for, triggered by a person reading an explanation and clicking a
        button, never by StreamGaffer on its own. Shares the same
        locking/cooldown/decline bookkeeping as the background path, so
        the two can never race each other into launching twice.
        """

        return self._launch_locked()

    def _launch_locked(self):

        with self._lock:

            if self._declined:
                return False

            if self._helper is not None and self._helper.is_alive():
                # Our helper is running, just not answering this time.
                # A second helper couldn't take over the pipe anyway,
                # and would cost the user another UAC prompt.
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

            if result.status == "declined":
                self._declined = True
                return False

            if result.status != "started" or result.process is None:
                return False

            if self._helper is not None:
                self._helper.close()

            self._helper = result.process
            return True


_shared_bridge = None
_shared_bridge_lock = threading.Lock()


def shared_elevated_bridge():
    """The one ElevatedMpvBridge for this whole StreamGaffer process.

    Every MpvController (the diagnostics page's, the mpv playback
    watcher's, ...) goes through this, so there's exactly one helper, one
    UAC prompt, one remembered decline and one cooldown - not one per
    controller.
    """

    global _shared_bridge

    with _shared_bridge_lock:

        if _shared_bridge is None:
            _shared_bridge = ElevatedMpvBridge()

        return _shared_bridge


class NoFurtherElevation:
    """Bridge stand-in used inside the elevated helper itself.

    The helper's own MpvController must never try to elevate again if its
    (already-elevated) pipe access somehow still fails - that would be a
    recursive UAC prompt loop from an elevated process trying to elevate
    itself further.
    """

    @staticmethod
    def request(op, param=None):

        return None


def _json_line(payload):

    return json.dumps(
        payload, ensure_ascii=False
    ).encode("utf-8") + b"\n"


def _default_transact(pipe_name, op, expected_server_pid, param=None):

    handle = open_pipe(
        pipe_name, busy_timeout=BRIDGE_BUSY_WAIT_SECONDS
    )

    try:
        # Checked before anything is written: a pipe served by some
        # other process (e.g. one that grabbed the name first) never
        # receives a request and its reply is never believed.
        server_pid = pipe_server_process_id(handle)

        if server_pid != expected_server_pid:
            raise UntrustedPipeServerError(
                f"The bridge pipe is served by process {server_pid}, "
                f"not the helper StreamGaffer launched "
                f"({expected_server_pid})."
            )

        write_pipe(
            handle, _json_line({"op": op, "param": param})
        )
        raw = read_line(handle, timeout=BRIDGE_REPLY_TIMEOUT_SECONDS)
    finally:
        close_pipe(handle)

    return json.loads(raw.decode("utf-8"))


def _handle_request(raw, controller_factory):

    try:
        payload = json.loads(raw.decode("utf-8"))
        op = payload.get("op") if isinstance(payload, dict) else None
        param = (
            payload.get("param") if isinstance(payload, dict) else None
        )
    except (UnicodeError, json.JSONDecodeError):
        return _json_line({"error": "bad_request"})

    if not _is_whitelisted_op(op):
        return _json_line({"error": "unsupported_operation"})

    try:
        controller = controller_factory()

        if op == "is_reachable":
            return _json_line({"data": controller.is_reachable()})

        if op == "close":
            return _json_line({"data": controller.close()})

        if op == "toggle_pause":
            return _json_line({"data": controller.toggle_pause()})

        if op == "nudge_audio":
            return _json_line({"data": controller.nudge_audio()})

        if op == "set_audio_track":
            return _json_line(
                {"data": controller.set_audio_track(param)}
            )

        if op == "set_subtitle_track":
            return _json_line(
                {"data": controller.set_subtitle_track(param)}
            )

        return _json_line({"data": controller.now_playing()})
    except Exception as error:
        return _json_line({"error": str(error)})


class BridgeServerError(RuntimeError):
    """The helper can't keep serving the bridge pipe and must exit."""


class BridgePipeSquattedError(BridgeServerError):
    """Another process already owns the bridge pipe's name."""


class ParentProcessGoneError(BridgeServerError):
    """The StreamGaffer process that launched this helper isn't running."""


# The helper serves at most this many connections at once. Every
# connection is bounded in time (READ_TIMEOUT_SECONDS per message,
# MAX_REQUESTS_PER_CONNECTION messages), so a flood of connections can
# only ever delay real requests, never exhaust threads or hang them.
BRIDGE_MAX_INSTANCES = 8
READ_TIMEOUT_SECONDS = 5.0
MAX_REQUESTS_PER_CONNECTION = 8
_MAX_CONSECUTIVE_CREATE_FAILURES = 10
_CREATE_RETRY_BASE_SECONDS = 0.1
_CREATE_RETRY_MAX_SECONDS = 5.0
_SATURATED_RETRY_SECONDS = 0.1

_ERROR_ACCESS_DENIED = 5
_ERROR_PIPE_BUSY = 231
_ERROR_PIPE_CONNECTED = 535


class _BridgePipeInstances:
    """Tracks the bridge pipe instances this helper currently owns.

    Whenever it owns none - at startup, or if every instance happened to
    close before the next could be created - the next one is created
    with FILE_FLAG_FIRST_PIPE_INSTANCE, so the helper can never silently
    attach itself to a pipe some other process created under this name.
    Creation and closing share one lock so "owns none" can't change
    between that check and the create call.
    """

    def __init__(self, pipe_name):

        self.pipe_name = pipe_name
        self.count = 0
        self._lock = threading.Lock()

    def create(self):

        with self._lock:
            handle = _create_bridge_pipe(
                self.pipe_name, first_instance=self.count == 0
            )
            self.count += 1
            return handle

    def release(self, handle):

        with self._lock:
            kernel32 = _kernel32()
            kernel32.DisconnectNamedPipe(handle)
            kernel32.CloseHandle(handle)
            self.count -= 1


def _serve_connection(
    handle, controller_factory, instances, read_timeout
):
    """Answers one connected client, then closes its pipe instance.

    Everything is caught: a malformed, slow or vanishing client ends its
    own connection, never the helper process (which StreamGaffer would
    otherwise read as "helper gone" and re-prompt UAC for).
    """

    try:
        for served in range(MAX_REQUESTS_PER_CONNECTION + 1):

            try:
                raw = read_line(handle, timeout=read_timeout)
            except PipeIpcError:
                # The client closed (the normal end of a request),
                # timed out, or sent something unreadable.
                break

            if served == MAX_REQUESTS_PER_CONNECTION:
                break

            try:
                write_pipe(
                    handle,
                    _handle_request(raw, controller_factory),
                )
            except PipeIpcError:
                break
    except Exception:
        pass
    finally:
        try:
            instances.release(handle)
        except Exception:
            pass


def run_bridge_server(
    parent_pid,
    mpv_controller_factory=None,
    pipe_name=None,
    parent_creation_time=None,
    read_timeout=None,
    sleep=None,
):
    """Entry point for the small elevated helper process.

    Serves the bridge pipe for as long as the parent StreamGaffer process
    (parent_pid) is alive, then exits - this is a companion process, not
    a standing service, and must not outlive the app that launched it.

    Raises BridgeServerError (a subclass says exactly why) rather than
    running on in a state it can't serve correctly from: parent already
    gone, pipe name taken by another process, or pipe creation failing
    repeatedly.
    """

    from app.mpv_controller import MpvController

    controller_factory = mpv_controller_factory or (
        lambda: MpvController(elevated_bridge=NoFurtherElevation())
    )
    pipe_name = pipe_name or BRIDGE_PIPE
    read_timeout = (
        READ_TIMEOUT_SECONDS if read_timeout is None else read_timeout
    )
    sleep = sleep or time.sleep

    _exit_when_parent_process_dies(parent_pid, parent_creation_time)

    instances = _BridgePipeInstances(pipe_name)
    listening = None
    failures = 0

    while True:

        if listening is None:
            try:
                listening = instances.create()
            except BridgePipeSquattedError:
                raise
            except OSError as error:

                if getattr(error, "error_code", None) == _ERROR_PIPE_BUSY:
                    # All BRIDGE_MAX_INSTANCES are in use; one frees up
                    # within a bounded time.
                    sleep(_SATURATED_RETRY_SECONDS)
                    continue

                failures += 1

                if (
                    instances.count == 0
                    or failures >= _MAX_CONSECUTIVE_CREATE_FAILURES
                ):
                    raise BridgeServerError(str(error)) from error

                sleep(
                    min(
                        _CREATE_RETRY_MAX_SECONDS,
                        _CREATE_RETRY_BASE_SECONDS * (2 ** (failures - 1)),
                    )
                )
                continue

            failures = 0

        handle, listening = listening, None
        connected = _kernel32().ConnectNamedPipe(handle, None)
        connect_error = ctypes.get_last_error()

        # Create the next listening instance before this one is handed
        # off or closed. A client that connects and leaves at once would
        # otherwise let its instance close before the next exists, and
        # for that moment the pipe name wouldn't exist at all - other
        # callers would see "no helper" (ERROR_FILE_NOT_FOUND) instead of
        # waiting. If this fails, the top of the loop retries it with
        # backoff.
        try:
            listening = instances.create()
        except BridgePipeSquattedError:
            raise
        except OSError:
            listening = None

        if not connected and connect_error != _ERROR_PIPE_CONNECTED:
            # e.g. the client connected and left before we got here.
            instances.release(handle)
            continue

        _start_serving(
            handle, controller_factory, instances, read_timeout
        )


def _start_serving(handle, controller_factory, instances, read_timeout):

    threading.Thread(
        target=_serve_connection,
        args=(handle, controller_factory, instances, read_timeout),
        name="mpv-helper-connection",
        daemon=True,
    ).start()


_SYNCHRONIZE = 0x00100000
_PROCESS_QUERY_LIMITED_INFORMATION = 0x00001000
_WAIT_OBJECT_0 = 0x00000000
_INFINITE = 0xFFFFFFFF


def _process_creation_time(kernel32, process_handle):

    creation = wintypes.FILETIME()
    exit_time = wintypes.FILETIME()
    kernel_time = wintypes.FILETIME()
    user_time = wintypes.FILETIME()

    if not kernel32.GetProcessTimes(
        process_handle,
        ctypes.byref(creation),
        ctypes.byref(exit_time),
        ctypes.byref(kernel_time),
        ctypes.byref(user_time),
    ):
        return None

    return (creation.dwHighDateTime << 32) | creation.dwLowDateTime


def current_process_creation_time():
    """This process's creation time, as a 64-bit FILETIME integer.

    Passed to the helper alongside the PID so it can tell its real
    parent apart from an unrelated process that later reuses that PID.
    """

    kernel32 = _kernel32()
    return _process_creation_time(kernel32, kernel32.GetCurrentProcess())


def _exit_when_parent_process_dies(parent_pid, parent_creation_time=None):
    """Arranges for the helper to exit the moment its parent does.

    Fails closed: if the parent can't be opened, has already exited, or
    (when parent_creation_time is given) the PID now belongs to some
    other process, raises ParentProcessGoneError instead of leaving an
    orphaned elevated process running.
    """

    kernel32 = _kernel32()
    handle = kernel32.OpenProcess(
        _SYNCHRONIZE | _PROCESS_QUERY_LIMITED_INFORMATION,
        False,
        parent_pid,
    )

    if not handle:
        raise ParentProcessGoneError(
            f"Could not open the parent process {parent_pid} "
            f"(Windows error {ctypes.get_last_error()})."
        )

    try:
        if kernel32.WaitForSingleObject(handle, 0) == _WAIT_OBJECT_0:
            raise ParentProcessGoneError(
                f"The parent process {parent_pid} has already exited."
            )

        if parent_creation_time is not None:

            actual = _process_creation_time(kernel32, handle)

            if actual != parent_creation_time:
                raise ParentProcessGoneError(
                    f"Process {parent_pid} is not the StreamGaffer "
                    "process that launched this helper."
                )
    except BaseException:
        kernel32.CloseHandle(handle)
        raise

    def _watch():

        kernel32.WaitForSingleObject(handle, _INFINITE)
        os._exit(0)

    thread = threading.Thread(
        target=_watch,
        name="mpv-helper-parent-watch",
        daemon=True,
    )
    thread.start()


_PIPE_ACCESS_DUPLEX = 0x00000003
_FILE_FLAG_FIRST_PIPE_INSTANCE = 0x00080000
_PIPE_TYPE_BYTE = 0x00000000
_PIPE_READMODE_BYTE = 0x00000000
_PIPE_WAIT = 0x00000000
_PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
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


# Every Win32 function this module calls gets an explicit restype and
# argtypes. Without them ctypes assumes a 32-bit int return, so a 64-bit
# HANDLE result - including INVALID_HANDLE_VALUE on failure - comes back
# as a truncated -1 that never equals the real INVALID_HANDLE_VALUE, and
# failures go undetected. Private WinDLL instances (not ctypes.windll)
# so these declarations can't collide with any other module's.


@functools.lru_cache(maxsize=None)
def _kernel32():

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    kernel32.CreateNamedPipeW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(_SECURITY_ATTRIBUTES),
    ]
    kernel32.CreateNamedPipeW.restype = wintypes.HANDLE
    kernel32.ConnectNamedPipe.argtypes = [
        wintypes.HANDLE,
        wintypes.LPVOID,
    ]
    kernel32.ConnectNamedPipe.restype = wintypes.BOOL
    kernel32.DisconnectNamedPipe.argtypes = [wintypes.HANDLE]
    kernel32.DisconnectNamedPipe.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.OpenProcess.argtypes = [
        wintypes.DWORD,
        wintypes.BOOL,
        wintypes.DWORD,
    ]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
    ]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
    ]
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    kernel32.GetProcessId.argtypes = [wintypes.HANDLE]
    kernel32.GetProcessId.restype = wintypes.DWORD
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel32.LocalFree.restype = wintypes.HLOCAL

    return kernel32


@functools.lru_cache(maxsize=None)
def _advapi32():

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    advapi32.ConvertSidToStringSidW.argtypes = [
        wintypes.LPVOID,
        ctypes.POINTER(wintypes.LPWSTR),
    ]
    advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.ULONG),
    ]
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = (
        wintypes.BOOL
    )

    return advapi32


@functools.lru_cache(maxsize=None)
def _shell32():

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)

    shell32.ShellExecuteExW.argtypes = [
        ctypes.POINTER(_SHELLEXECUTEINFOW)
    ]
    shell32.ShellExecuteExW.restype = wintypes.BOOL

    return shell32


_TOKEN_QUERY = 0x0008
_TOKEN_USER_CLASS = 1
_SDDL_REVISION_1 = 1


def _current_user_sid_string():

    advapi32 = _advapi32()
    kernel32 = _kernel32()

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
            kernel32.LocalFree(
                ctypes.cast(sid_string_ptr, ctypes.c_void_p)
            )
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

    security_descriptor = ctypes.c_void_p()

    if not _advapi32().ConvertStringSecurityDescriptorToSecurityDescriptorW(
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


class _PipeCreateError(OSError):

    def __init__(self, message, error_code):

        super().__init__(message)
        self.error_code = error_code


def _create_bridge_pipe(pipe_name, first_instance=False):
    """Creates one server instance of the bridge pipe.

    first_instance adds FILE_FLAG_FIRST_PIPE_INSTANCE: the bridge pipe
    has a fixed, predictable name, so the helper must be the one that
    creates it. If another process got there first, this raises
    BridgePipeSquattedError instead of joining that process's pipe.
    """

    kernel32 = _kernel32()
    attributes, security_descriptor = _bridge_security_attributes()
    open_mode = _PIPE_ACCESS_DUPLEX

    if first_instance:
        open_mode |= _FILE_FLAG_FIRST_PIPE_INSTANCE

    try:
        handle = kernel32.CreateNamedPipeW(
            pipe_name,
            open_mode,
            (
                _PIPE_TYPE_BYTE
                | _PIPE_READMODE_BYTE
                | _PIPE_WAIT
                | _PIPE_REJECT_REMOTE_CLIENTS
            ),
            BRIDGE_MAX_INSTANCES,
            8192,
            8192,
            0,
            ctypes.byref(attributes),
        )
        error = ctypes.get_last_error()
    finally:
        kernel32.LocalFree(security_descriptor)

    if not handle or handle == _INVALID_HANDLE_VALUE:

        if first_instance and error == _ERROR_ACCESS_DENIED:
            raise BridgePipeSquattedError(
                f"Another process already owns the pipe {pipe_name!r}; "
                "refusing to serve alongside it."
            )

        raise _PipeCreateError(
            "Could not create the bridge pipe "
            f"(Windows error {error}).",
            error,
        )

    return handle


_SEE_MASK_NOCLOSEPROCESS = 0x00000040
_SEE_MASK_FLAG_NO_UI = 0x00000400
_SW_HIDE = 0


def _helper_command(argv0=None, packaged=None, parent_creation_time=None):

    executable = argv0 or sys.argv[0]
    parent_pid = os.getpid()

    if parent_creation_time is None:
        parent_creation_time = current_process_creation_time()

    arguments = f"--parent-pid {parent_pid}"

    if parent_creation_time is not None:
        arguments += f" --parent-created {parent_creation_time}"

    if running_packaged_install(argv0=executable, packaged=packaged):
        per_user_path = (
            Path(executable).resolve().parent
            / HELPER_FOLDER_NAME
            / HELPER_EXECUTABLE_NAME
        )
        # Prefer an already-installed protected copy (see
        # app/mpv_helper_protection.py) - only the very first elevation
        # per build ever runs the per-user-folder file; later ones use
        # the copy nothing but an elevated process could have written,
        # for as long as it matches the per-user files (it narrows the
        # substitution window, it does not close it: see
        # resolve_helper_launch_path).
        try:
            launch_path = resolve_helper_launch_path(
                per_user_path, HELPER_EXECUTABLE_NAME
            )
        except RuntimeError:
            launch_path = per_user_path
        return str(launch_path), arguments

    script_path = (
        Path(__file__).resolve().parents[1]
        / "scripts"
        / "mpv_elevation_helper.py"
    )
    return sys.executable, f'"{script_path}" {arguments}'


def launch_elevated_helper():
    """Starts the elevated helper via a single UAC ("runas") prompt.

    Returns a HelperLaunch. Its status is "started" once the helper
    process launches (process then holds its handle and PID, kept so the
    bridge pipe's server can be checked against it), "declined" if the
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

    if not _shell32().ShellExecuteExW(ctypes.byref(execute_info)):
        error = ctypes.get_last_error()
        return HelperLaunch(
            "declined" if error == ERROR_CANCELLED else "error", None
        )

    if not execute_info.hProcess:
        # Without the process handle there's no way to tell our helper
        # apart from anything else serving the bridge pipe.
        return HelperLaunch("error", None)

    pid = _kernel32().GetProcessId(execute_info.hProcess)

    if not pid:
        _kernel32().CloseHandle(execute_info.hProcess)
        return HelperLaunch("error", None)

    return HelperLaunch(
        "started", HelperProcess(execute_info.hProcess, pid)
    )
