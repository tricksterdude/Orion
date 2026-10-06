"""Reads a program's version from the program file itself, with no need for
it to be running. Windows only; anywhere else (or on any failure) the answer
is None and nothing is claimed.

Needed so StreamGaffer can say "MPC-HC 2.8.1 is installed, but 2.8.2 or
newer is needed" even when MPC-HC is closed (test PC, 6 October 2026).
"""

import ctypes
from ctypes import wintypes


class _FixedFileInfo(ctypes.Structure):

    _fields_ = [
        ("signature", wintypes.DWORD),
        ("struct_version", wintypes.DWORD),
        ("file_version_ms", wintypes.DWORD),
        ("file_version_ls", wintypes.DWORD),
        ("product_version_ms", wintypes.DWORD),
        ("product_version_ls", wintypes.DWORD),
        ("file_flags_mask", wintypes.DWORD),
        ("file_flags", wintypes.DWORD),
        ("file_os", wintypes.DWORD),
        ("file_type", wintypes.DWORD),
        ("file_subtype", wintypes.DWORD),
        ("file_date_ms", wintypes.DWORD),
        ("file_date_ls", wintypes.DWORD),
    ]


def read_file_version(path):
    """The file's version as "major.minor.patch.build", or None."""

    try:
        version = ctypes.WinDLL("version", use_last_error=True)

        version.GetFileVersionInfoSizeW.argtypes = [
            wintypes.LPCWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        version.GetFileVersionInfoSizeW.restype = wintypes.DWORD
        version.GetFileVersionInfoW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.c_void_p,
        ]
        version.GetFileVersionInfoW.restype = wintypes.BOOL
        version.VerQueryValueW.argtypes = [
            ctypes.c_void_p,
            wintypes.LPCWSTR,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.UINT),
        ]
        version.VerQueryValueW.restype = wintypes.BOOL

        text = str(path)
        size = version.GetFileVersionInfoSizeW(text, None)

        if not size:
            return None

        buffer = ctypes.create_string_buffer(size)

        if not version.GetFileVersionInfoW(text, 0, size, buffer):
            return None

        pointer = ctypes.c_void_p()
        length = wintypes.UINT()

        if not version.VerQueryValueW(
            buffer, "\\", ctypes.byref(pointer), ctypes.byref(length)
        ) or not pointer.value:
            return None

        info = _FixedFileInfo.from_address(pointer.value)
        major = info.file_version_ms >> 16
        minor = info.file_version_ms & 0xFFFF
        patch = info.file_version_ls >> 16
        build = info.file_version_ls & 0xFFFF

        return f"{major}.{minor}.{patch}.{build}"
    except (OSError, AttributeError, ValueError, TypeError):
        return None
