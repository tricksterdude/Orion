import ctypes
from ctypes import wintypes

ERROR_ACCESS_DENIED = 5

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
OPEN_EXISTING = 3

_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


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
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


def open_pipe(name):

    kernel32 = _kernel32()
    handle = kernel32.CreateFileW(
        name,
        GENERIC_READ | GENERIC_WRITE,
        0,
        None,
        OPEN_EXISTING,
        0,
        None,
    )

    if not handle or handle == _INVALID_HANDLE_VALUE:

        error = ctypes.get_last_error()

        if error == ERROR_ACCESS_DENIED:
            raise PipeAccessDeniedError(
                "Windows denied access to that pipe."
            )

        raise PipeIpcError(
            f"Could not open pipe {name!r} (Windows error {error})."
        )

    return handle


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


def read_line(handle, max_bytes=65536):

    kernel32 = _kernel32()
    buffer = ctypes.create_string_buffer(8192)
    read = wintypes.DWORD()
    parts = []

    while sum(len(part) for part in parts) < max_bytes:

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
        raise PipeIpcError("The pipe closed without sending a reply.")

    return line


def close_pipe(handle):

    if handle:
        _kernel32().CloseHandle(handle)
