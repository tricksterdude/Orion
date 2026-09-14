import ctypes
import os

from app.product_identity import INSTANCE_MUTEX_NAMES


ERROR_ALREADY_EXISTS = 183


def _kernel32():

    return ctypes.windll.kernel32


def acquire_single_instance(kernel32=None):

    if os.name != "nt":

        return True

    selected = kernel32 or _kernel32()
    handles = []

    for name in INSTANCE_MUTEX_NAMES:

        handle = selected.CreateMutexW(
            None,
            False,
            name,
        )

        if not handle:

            for existing in handles:
                selected.CloseHandle(existing)

            raise ctypes.WinError()

        if selected.GetLastError() == (
            ERROR_ALREADY_EXISTS
        ):

            selected.CloseHandle(handle)

            for existing in handles:
                selected.CloseHandle(existing)

            return None

        handles.append(handle)

    return handles


def release_single_instance(handle, kernel32=None):

    if handle is None or handle is True or os.name != "nt":

        return

    selected = kernel32 or _kernel32()
    handles = handle if isinstance(handle, (list, tuple)) else [handle]

    for item in handles:

        selected.CloseHandle(item)
