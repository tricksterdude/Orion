import ctypes
import os
import webbrowser

from app.product_identity import dashboard_url


WINDOW_TITLE = "StreamGaffer"
WINDOW_MUTEX_NAME = "Local\\StreamGafferWindow"
ERROR_ALREADY_EXISTS = 183
SW_RESTORE = 9


def _kernel32():

    return ctypes.windll.kernel32


def _user32():

    return ctypes.windll.user32


def acquire_window_lock(kernel32=None):

    if os.name != "nt":

        return True

    selected = kernel32 or _kernel32()
    handle = selected.CreateMutexW(None, False, WINDOW_MUTEX_NAME)

    if not handle:

        raise ctypes.WinError()

    if selected.GetLastError() == ERROR_ALREADY_EXISTS:

        selected.CloseHandle(handle)
        return None

    return handle


def release_window_lock(handle, kernel32=None):

    if handle is None or handle is True or os.name != "nt":

        return

    (kernel32 or _kernel32()).CloseHandle(handle)


def focus_existing_window(user32=None):

    if os.name != "nt":

        return False

    selected = user32 or _user32()
    hwnd = selected.FindWindowW(None, WINDOW_TITLE)

    if not hwnd:

        return False

    selected.ShowWindow(hwnd, SW_RESTORE)
    selected.SetForegroundWindow(hwnd)
    return True


def run(
    webview_module=None,
    kernel32=None,
    user32=None,
    browser_opener=None,
):
    """Open the StreamGaffer dashboard in a native window.

    A window that is already open is focused instead of duplicated.
    Closing the window only ends this viewer process, the same as
    closing a browser tab - the tray-managed background runtime is
    untouched either way. If WebView2 cannot start, open the ordinary
    browser fallback instead of leaving the user with no dashboard.
    """

    lock = acquire_window_lock(kernel32)

    if lock is None:

        focus_existing_window(user32)
        return

    try:

        webview = webview_module

        if webview is None:

            import webview as webview_lib

            webview = webview_lib

        webview.create_window(WINDOW_TITLE, dashboard_url())
        webview.start()

    except Exception:

        opener = browser_opener or webbrowser.open
        opener(dashboard_url())

    finally:

        release_window_lock(lock, kernel32)


if __name__ == "__main__":

    run()
