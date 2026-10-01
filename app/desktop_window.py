import ctypes
import os
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from app.product_identity import (
    WINDOW_RELOAD_EVENT,
    dashboard_url,
    user_data_root,
)
from app.webview2 import (
    notify_missing_webview2,
    webview2_runtime_available,
)


WINDOW_TITLE = "StreamGaffer"
WINDOW_MUTEX_NAME = "Local\\StreamGafferWindow"
ERROR_ALREADY_EXISTS = 183
SW_RESTORE = 9
WM_CLOSE = 0x0010
WAIT_OBJECT_0 = 0
INFINITE = 0xFFFFFFFF
WINDOW_WIDTH = 1280
WINDOW_HEIGHT = 800
WINDOW_X = 80
WINDOW_Y = 80
DASHBOARD_WAIT_SECONDS = 20.0
# The dashboard page renders slowly right after sign-in (about 5 s while
# Docker Desktop is still starting), so it is not a fair "is it up" probe.
# The tray uses this cheap status endpoint for the same question.
READINESS_PATH = "/tray/players"
FALLBACK_NOTIFY_PATH = "/window/fallback-notify"
PROBE_TIMEOUT_SECONDS = 5.0
LOG_NAME = "desktop-window.log"


def write_window_log(message, root=None):

    # The window falls back to the ordinary browser without any visible
    # error, so record why. Logging must never break that fallback.
    try:
        logs = Path(root or user_data_root()) / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")

        with open(logs / LOG_NAME, "a", encoding="utf-8") as handle:
            handle.write(f"{stamp} {message}\n")
    except Exception:
        pass


def readiness_url(url):

    return str(url).rstrip("/") + READINESS_PATH


def notify_window_fallback(url, opener=None):

    # Best effort only, for the mobile app's "window fell back to the
    # browser" push alert - the fallback itself must already have
    # happened (or be about to) by the time this is called, and a
    # failure here (dashboard not reachable yet, no push token
    # registered, notification switched off, no network) must never be
    # treated as an error or logged as one; write_window_log already
    # records the real reason for the fallback separately.
    fetch = opener or urllib.request.urlopen

    try:
        fetch(
            urllib.request.Request(
                str(url).rstrip("/") + FALLBACK_NOTIFY_PATH,
                data=b"",
                method="POST",
            ),
            timeout=PROBE_TIMEOUT_SECONDS,
        )
    except Exception:
        pass


def wait_for_dashboard(
    url,
    timeout=DASHBOARD_WAIT_SECONDS,
    sleeper=time.sleep,
    opener=None,
    clock=time.monotonic,
):

    fetch = opener or urllib.request.urlopen
    deadline = clock() + float(timeout)

    while clock() < deadline:
        try:
            fetch(url, timeout=PROBE_TIMEOUT_SECONDS)
            return True
        except urllib.error.HTTPError:
            # Any HTTP status, even an error, proves the server answered.
            return True
        except (urllib.error.URLError, TimeoutError, OSError):
            sleeper(0.25)

    return False


def wait_for_runtime(url):

    return wait_for_dashboard(readiness_url(url))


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


def close_existing_window(user32=None):

    if os.name != "nt":

        return False

    selected = user32 or _user32()
    hwnd = selected.FindWindowW(None, WINDOW_TITLE)

    if not hwnd:

        return False

    selected.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    return True


def start_reload_listener(window, kernel32=None, log=None):
    """Reload this window whenever a restart helper signals it's ready.

    A restart kept this window open on purpose (see
    keep_window_through_restart() in app/lifecycle.py) rather than
    closing it, on the promise that it would reload itself once
    StreamGaffer was back - this is that promise kept. Auto-reset: each
    signal wakes this loop once and clears itself, ready for the next
    restart without any explicit reset call.
    """

    if os.name != "nt":
        return None

    selected = kernel32 or _kernel32()
    record = log or write_window_log

    handle = selected.CreateEventW(
        None,
        False,
        False,
        WINDOW_RELOAD_EVENT,
    )

    if not handle:
        record(
            "Window reload listener could not start: "
            f"{ctypes.WinError()}"
        )
        return None

    def watch():

        while True:

            result = selected.WaitForSingleObject(handle, INFINITE)

            if result != WAIT_OBJECT_0:
                continue

            try:
                window.load_url(dashboard_url())
            except Exception as error:
                record(
                    "Window reload failed: "
                    f"{type(error).__name__}: {error}"
                )

    thread = threading.Thread(
        target=watch,
        name="streamgaffer-window-reload",
        daemon=True,
    )
    thread.start()

    return handle


def window_icon_path(argv0=None, exists=None):

    is_file = exists or (lambda path: Path(path).is_file())
    launched = Path(argv0 or sys.argv[0]).resolve()
    roots = [Path(__file__).resolve().parents[1]]

    if launched.suffix.casefold() == ".exe":
        roots.extend((launched.parent, launched.parent.parent))

    seen = set()

    for root in roots:
        candidate = (root / "assets" / "orion.ico").resolve()

        if candidate in seen:
            continue

        seen.add(candidate)

        if is_file(candidate):
            return candidate

    return None


def run(
    webview_module=None,
    kernel32=None,
    user32=None,
    browser_opener=None,
    runtime_available=None,
    missing_notifier=None,
    wait=None,
    icon_path=None,
    log=None,
    fallback_notifier=None,
    reload_listener=None,
):
    """Open the StreamGaffer dashboard in a native window.

    A window that is already open is focused instead of duplicated.
    Closing the window only ends this viewer process, the same as
    closing a browser tab - the tray-managed background runtime is
    untouched either way. If WebView2 is missing or cannot start, open
    the ordinary browser fallback instead of leaving the user with no
    dashboard.
    """

    lock = acquire_window_lock(kernel32)

    if lock is None:

        focus_existing_window(user32)
        return

    opener = browser_opener or webbrowser.open
    record = log or write_window_log
    notify_fallback = fallback_notifier or notify_window_fallback
    available = (
        webview2_runtime_available
        if runtime_available is None
        else runtime_available
    )

    try:

        if not available():
            notifier = missing_notifier or notify_missing_webview2
            notifier()
            record("Native window skipped: WebView2 runtime not found.")
            opener(dashboard_url())
            notify_fallback(dashboard_url())
            return

        ready = wait if wait is not None else wait_for_runtime

        if not ready(dashboard_url()):
            record(
                "Native window skipped: the dashboard did not answer "
                "within the wait."
            )
            opener(dashboard_url())
            # The dashboard didn't answer the readiness probe above, so
            # it's very unlikely to answer this notify call either -
            # attempted anyway since it may come up moments later, and
            # notify_window_fallback() already fails silently either way.
            notify_fallback(dashboard_url())
            return

        webview = webview_module

        if webview is None:

            import webview as webview_lib

            webview = webview_lib

        # pywebview silently cancels every download unless this is on, so
        # "Download safe report" did nothing in the native window. On, it
        # shows the normal Save dialog.
        # (pywebview's settings object is a UserDict, not a dict.)
        settings = getattr(webview, "settings", None)

        if settings is not None:
            try:
                settings["ALLOW_DOWNLOADS"] = True
            except Exception as error:
                record(
                    "Downloads could not be enabled in the native window: "
                    f"{type(error).__name__}: {error}"
                )

        window = webview.create_window(
            WINDOW_TITLE,
            dashboard_url(),
            width=WINDOW_WIDTH,
            height=WINDOW_HEIGHT,
            x=WINDOW_X,
            y=WINDOW_Y,
            minimized=False,
            hidden=False,
        )

        listen = (
            reload_listener
            if reload_listener is not None
            else start_reload_listener
        )
        listen(window, kernel32, log=record)

        selected_icon = (
            icon_path if icon_path is not None else window_icon_path()
        )
        if selected_icon:
            webview.start(icon=str(selected_icon))
        else:
            webview.start()

    except Exception as error:

        record(
            "Native window failed and the browser was opened instead: "
            f"{type(error).__name__}: {error}"
        )
        opener(dashboard_url())
        notify_fallback(dashboard_url())

    finally:

        release_window_lock(lock, kernel32)


if __name__ == "__main__":

    run()
