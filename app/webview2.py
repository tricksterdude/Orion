import os
from pathlib import Path


WEBVIEW2_DOWNLOAD_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
WEBVIEW2_CLIENT_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
WEBVIEW2_REGISTRY_KEYS = (
    f"SOFTWARE\\WOW6432Node\\Microsoft\\EdgeUpdate\\Clients\\{WEBVIEW2_CLIENT_GUID}",
    f"SOFTWARE\\Microsoft\\EdgeUpdate\\Clients\\{WEBVIEW2_CLIENT_GUID}",
)
MISSING_WEBVIEW2_MESSAGE = (
    "StreamGaffer needs the Microsoft WebView2 Runtime for its native window. "
    "The dashboard will open in your ordinary browser instead. "
    "Install WebView2 from Microsoft if you want the native window: "
    + WEBVIEW2_DOWNLOAD_URL
)


def _read_registry_pv(hive, key):

    if os.name != "nt":
        return False

    import winreg

    roots = {
        "HKLM": winreg.HKEY_LOCAL_MACHINE,
        "HKCU": winreg.HKEY_CURRENT_USER,
    }
    root = roots.get(hive)
    if root is None:
        return False

    try:
        with winreg.OpenKey(root, key) as handle:
            value, _ = winreg.QueryValueEx(handle, "pv")
    except OSError:
        return False

    return bool(str(value or "").strip())


def webview2_runtime_available(
    environ=None,
    path_exists=None,
    registry_reader=None,
):
    """Return True when a usable WebView2 runtime is already on this PC.

    A per-user or machine Evergreen install, or a fixed runtime folder
    pointed at by WEBVIEW2_BROWSER_EXECUTABLE_FOLDER, all count.
    """

    env = environ if environ is not None else os.environ
    exists = path_exists or (lambda candidate: Path(candidate).is_file())
    folder = str(env.get("WEBVIEW2_BROWSER_EXECUTABLE_FOLDER") or "").strip()

    if folder and exists(Path(folder) / "msedgewebview2.exe"):
        return True

    reader = registry_reader or _read_registry_pv

    for hive in ("HKLM", "HKCU"):
        for key in WEBVIEW2_REGISTRY_KEYS:
            if reader(hive, key):
                return True

    return False


def notify_missing_webview2(user32=None):

    if os.name != "nt":
        return False

    selected = user32 or ctypes_user32()
    selected.MessageBoxW(
        None,
        MISSING_WEBVIEW2_MESSAGE,
        "StreamGaffer",
        0x00000040,
    )
    return True


def ctypes_user32():

    import ctypes

    return ctypes.windll.user32
