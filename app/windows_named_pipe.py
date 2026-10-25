import ctypes
import functools
import time
from ctypes import wintypes

ERROR_FILE_NOT_FOUND = 2
ERROR_ACCESS_DENIED = 5
ERROR_BROKEN_PIPE = 109
ERROR_PIPE_BUSY = 231

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
OPEN_EXISTING = 3

# Caps how far a pipe server may impersonate this client. Without
# SECURITY_SQOS_PRESENT, CreateFileW lets the server fully impersonate
# the caller (SecurityImpersonation). The elevated helper opens mpv's
# pipe as a client, so a lower-integrity process squatting on mpv's pipe
# name would otherwise be offered an elevated token to impersonate;
# SecurityIdentification only lets a server read who the client is,
# never act as it.
SECURITY_SQOS_PRESENT = 0x00100000
SECURITY_IDENTIFICATION = 0x00010000

_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

READ_POLL_SECONDS = 0.01


class PipeIpcError(RuntimeError):
    pass


class PipeAccessDeniedError(PipeIpcError):
    """Windows denied the connection outright.

    This is the specific, distinguishable failure caused by a Mandatory
    Integrity Control (MIC) mismatch - e.g. this process is Medium
    integrity and the pipe's server is High - as opposed to the pipe
    simply not existing. Callers use this distinction to decide whether
    elevation could help.
    """


class PipeBusyError(PipeIpcError):
    """The pipe exists but every instance is busy serving someone else.

    Distinct from the pipe not existing at all: a busy pipe means its
    server is running, so callers must not react as if it were absent
    (e.g. by launching a second server).
    """


class PipeTimeoutError(PipeIpcError):
    """The other end stayed connected but never finished its message."""


@functools.lru_cache(maxsize=None)
def _kernel32():

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.WriteFile.argtypes = [
        wintypes.HANDLE,
        wintypes.LPCVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPVOID,
    ]
    kernel32.WriteFile.restype = wintypes.BOOL
    kernel32.ReadFile.argtypes = [
        wintypes.HANDLE,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPVOID,
    ]
    kernel32.ReadFile.restype = wintypes.BOOL
    kernel32.PeekNamedPipe.argtypes = [
        wintypes.HANDLE,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.PeekNamedPipe.restype = wintypes.BOOL
    kernel32.WaitNamedPipeW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
    ]
    kernel32.WaitNamedPipeW.restype = wintypes.BOOL
    kernel32.GetNamedPipeServerProcessId.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.ULONG),
    ]
    kernel32.GetNamedPipeServerProcessId.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


def _create_file(kernel32, name):

    handle = kernel32.CreateFileW(
        name,
        GENERIC_READ | GENERIC_WRITE,
        0,
        None,
        OPEN_EXISTING,
        SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION,
        None,
    )

    if not handle or handle == _INVALID_HANDLE_VALUE:
        return None, ctypes.get_last_error()

    return handle, 0


def open_pipe(name, busy_timeout=0.0, clock=None):
    """Opens a client connection to an existing named pipe.

    busy_timeout (seconds) controls what happens when the pipe exists but
    all of its instances are busy (ERROR_PIPE_BUSY): the connection waits
    for an instance with WaitNamedPipe for up to that long, then raises
    PipeBusyError. A pipe that genuinely doesn't exist raises a plain
    PipeIpcError straight away.
    """

    kernel32 = _kernel32()
    clock = clock or time.monotonic
    deadline = clock() + max(0.0, busy_timeout)

    while True:

        handle, error = _create_file(kernel32, name)

        if handle is not None:
            return handle

        if error == ERROR_ACCESS_DENIED:
            raise PipeAccessDeniedError(
                "Windows denied access to that pipe."
            )

        if error != ERROR_PIPE_BUSY:
            raise PipeIpcError(
                f"Could not open pipe {name!r} (Windows error {error})."
            )

        remaining = deadline - clock()

        if remaining <= 0:
            raise PipeBusyError(
                f"Every instance of pipe {name!r} is busy."
            )

        # Returns early as soon as an instance frees up; returns failure
        # at once if the pipe has disappeared in the meantime, in which
        # case the next CreateFileW reports that properly.
        kernel32.WaitNamedPipeW(
            name, max(1, int(remaining * 1000))
        )


def pipe_server_process_id(handle):
    """The process ID of whoever is serving the pipe this client opened."""

    server_pid = wintypes.ULONG()

    if not _kernel32().GetNamedPipeServerProcessId(
        handle, ctypes.byref(server_pid)
    ):
        raise PipeIpcError(
            "Could not identify the process serving that pipe "
            f"(Windows error {ctypes.get_last_error()})."
        )

    return server_pid.value


def write_pipe(handle, data):

    written = wintypes.DWORD()
    ok = _kernel32().WriteFile(
        handle,
        data,
        len(data),
        ctypes.byref(written),
        None,
    )

    if not ok or written.value != len(data):
        raise PipeIpcError("The pipe did not accept the message.")


def _bytes_available(kernel32, handle):

    available = wintypes.DWORD()

    if not kernel32.PeekNamedPipe(
        handle, None, 0, None, ctypes.byref(available), None
    ):
        # Almost always ERROR_BROKEN_PIPE: the other end has gone.
        return None

    return available.value


def read_line(
    handle,
    max_bytes=65536,
    timeout=None,
    clock=None,
    sleep=None,
):
    """Reads one newline-terminated message from a byte-mode pipe.

    With timeout=None this blocks until the other end sends a newline or
    closes. With a timeout (seconds), it only ever calls ReadFile once
    PeekNamedPipe says data is already waiting, so it can never block
    indefinitely on a peer that connects and then stays silent - it
    raises PipeTimeoutError instead.
    """

    kernel32 = _kernel32()
    clock = clock or time.monotonic
    sleep = sleep or time.sleep
    deadline = None if timeout is None else clock() + timeout
    buffer = ctypes.create_string_buffer(8192)
    read = wintypes.DWORD()
    parts = []
    total = 0

    while total < max_bytes:

        to_read = len(buffer)

        if deadline is not None:

            available = _bytes_available(kernel32, handle)

            if available is None:
                break

            if available == 0:

                if clock() >= deadline:
                    raise PipeTimeoutError(
                        "The pipe did not finish its message in time."
                    )

                sleep(READ_POLL_SECONDS)
                continue

            to_read = min(available, len(buffer))

        ok = kernel32.ReadFile(
            handle,
            buffer,
            to_read,
            ctypes.byref(read),
            None,
        )

        if not ok or read.value == 0:
            break

        parts.append(buffer.raw[: read.value])
        total += read.value

        if b"\n" in parts[-1]:
            break

    text = b"".join(parts)
    line, _separator, _rest = text.partition(b"\n")

    if not line:
        raise PipeIpcError("The pipe closed without sending a reply.")

    return line


def read_chunk(handle, timeout, clock=None, sleep=None, max_bytes=8192):
    """Returns whatever bytes are waiting on a byte-mode pipe (at least
    one), waiting up to `timeout` seconds for the first. Raises
    PipeTimeoutError if nothing arrives in time and PipeIpcError if the
    other end has gone. Unlike read_line() it keeps nothing back: the
    caller owns every byte, so a second message that arrives in the same
    read is not thrown away."""

    kernel32 = _kernel32()
    clock = clock or time.monotonic
    sleep = sleep or time.sleep
    deadline = clock() + timeout
    buffer = ctypes.create_string_buffer(max_bytes)
    read = wintypes.DWORD()

    while True:

        available = _bytes_available(kernel32, handle)

        if available is None:
            raise PipeIpcError("The pipe closed.")

        if available:

            ok = kernel32.ReadFile(
                handle,
                buffer,
                min(available, max_bytes),
                ctypes.byref(read),
                None,
            )

            if not ok or read.value == 0:
                raise PipeIpcError("The pipe closed.")

            return buffer.raw[: read.value]

        if clock() >= deadline:
            raise PipeTimeoutError("The pipe did not answer in time.")

        sleep(READ_POLL_SECONDS)


def close_pipe(handle):

    if handle:
        _kernel32().CloseHandle(handle)
