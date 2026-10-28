import urllib.error
from pathlib import Path

import app.desktop_window as window_module
from app.desktop_window import (
    FALLBACK_NOTIFY_PATH,
    PROBE_TIMEOUT_SECONDS,
    WINDOW_MUTEX_NAME,
    WINDOW_TITLE,
    WM_CLOSE,
    acquire_window_lock,
    close_existing_window,
    focus_existing_window,
    notify_window_fallback,
    readiness_url,
    release_window_lock,
    run,
    wait_for_dashboard,
    window_icon_path,
    write_window_log,
)


print("=" * 60)
print("DESKTOP WINDOW TEST")
print("=" * 60)
print()


class FakeKernel:

    ERROR_ALREADY_EXISTS = 183

    def __init__(self, busy_names=()):

        self.busy_names = set(busy_names)
        self.created = []
        self.closed = []
        self.last_error = 0
        self.next_handle = 1

    def CreateMutexW(self, _security, _owner, name):

        handle = self.next_handle
        self.next_handle += 1
        self.created.append(name)

        if name in self.busy_names:
            self.last_error = self.ERROR_ALREADY_EXISTS
        else:
            self.last_error = 0
            self.busy_names.add(name)

        return handle

    def GetLastError(self):

        return self.last_error

    def CloseHandle(self, handle):

        self.closed.append(handle)
        return True

    def CreateEventW(self, _security, _manual_reset, _initial_state, name):

        handle = self.next_handle
        self.next_handle += 1
        self.created.append(name)
        return handle

    def WaitForSingleObject(self, _handle, _timeout):

        # A daemon listener thread calls this in a loop expecting it to
        # actually block (real WaitForSingleObject does, with INFINITE).
        # A fake that returned instantly would spin that thread at full
        # CPU for the rest of the test run instead of idling like the
        # real call does. Tests that exercise an actual signal replace
        # this directly rather than relying on the sleep below.
        import time as _time

        _time.sleep(0.05)
        return 258  # WAIT_TIMEOUT


class FakeUser32:

    def __init__(self, known_titles=()):

        self.known_titles = set(known_titles)
        self.focused = []
        self.restored = []
        self.closed = []

    def FindWindowW(self, _class_name, title):

        return 99 if title in self.known_titles else 0

    def ShowWindow(self, hwnd, command):

        self.restored.append((hwnd, command))
        return True

    def SetForegroundWindow(self, hwnd):

        self.focused.append(hwnd)
        return True

    def PostMessageW(self, hwnd, message, _wparam, _lparam):

        self.closed.append((hwnd, message))
        return True


class FakeWindow:

    def __init__(self):

        self.loaded_urls = []

    def load_url(self, url):

        self.loaded_urls.append(url)


class FakeWebview:

    def __init__(self):

        self.created = []
        self.started = False
        self.start_kwargs = None
        self.window = FakeWindow()
        # Same default as the real pywebview: downloads are cancelled.
        self.settings = {"ALLOW_DOWNLOADS": False}

    def create_window(self, title, url, **_kwargs):

        self.created.append((title, url))
        return self.window

    def start(self, **kwargs):

        self.started = True
        self.start_kwargs = kwargs


kernel = FakeKernel()
handle = acquire_window_lock(kernel32=kernel)

assert handle == 1
assert kernel.created == [WINDOW_MUTEX_NAME]

print("✓ A free window lock is acquired")

busy = FakeKernel(busy_names={WINDOW_MUTEX_NAME})
rejected = acquire_window_lock(kernel32=busy)

assert rejected is None
assert busy.closed

print("✓ An already-open window blocks a second lock")

release_window_lock(handle, kernel32=kernel)

assert kernel.closed == [1]

print("✓ Releasing the lock closes the handle")

present = FakeUser32(known_titles={WINDOW_TITLE})
assert focus_existing_window(user32=present) is True
assert present.restored == [(99, 9)]
assert present.focused == [99]

absent = FakeUser32()
assert focus_existing_window(user32=absent) is False
assert absent.focused == []

print("✓ An existing window is focused instead of duplicated")

assert close_existing_window(user32=present) is True
assert present.closed == [(99, WM_CLOSE)]
assert close_existing_window(user32=absent) is False

print("✓ Tray Exit can close the native window")

fresh_kernel = FakeKernel()
fresh_webview = FakeWebview()
fresh_fallback_notified = []

run(
    webview_module=fresh_webview,
    kernel32=fresh_kernel,
    user32=absent,
    wait=lambda _url: True,
    icon_path=Path("C:/Projects/Orion/assets/orion.ico"),
    fallback_notifier=fresh_fallback_notified.append,
)

assert len(fresh_webview.created) == 1
title, url = fresh_webview.created[0]
assert title == WINDOW_TITLE
assert url.startswith("http://")
assert fresh_webview.started is True
assert fresh_webview.start_kwargs == {
    "icon": "C:\\Projects\\Orion\\assets\\orion.ico",
}
assert fresh_kernel.closed == [1]
assert fresh_fallback_notified == []

print("✓ A fresh run opens exactly one window and releases the lock")
print("✓ A successful native window never fires the fallback push notification")
print("✓ The native window is given the StreamGaffer icon instead of pythonw")

# pywebview cancels downloads silently unless this is on, which made
# "Download safe report" do nothing in the native window.
assert fresh_webview.settings["ALLOW_DOWNLOADS"] is True

print("✓ Downloads are allowed in the native window (Save dialog, not silent cancel)")

# --- Reload listener: the promise a kept-open window makes (it will
# reload itself once StreamGaffer is back - see
# keep_window_through_restart() in app/lifecycle.py) actually kept. ---

import time as _time

from app.desktop_window import WINDOW_RELOAD_EVENT, start_reload_listener


class SignalOnceKernel(FakeKernel):
    """WaitForSingleObject reports signalled exactly once, then idles.

    Mirrors a real auto-reset event: one SetEvent() wakes the waiting
    thread once and clears itself. Sleeps on every other call so the
    daemon thread this backs doesn't spin at full CPU for the rest of
    the test run, the same as the plain FakeKernel above.
    """

    def __init__(self):
        super().__init__()
        self.fired = False

    def WaitForSingleObject(self, _handle, _timeout):
        if not self.fired:
            self.fired = True
            return 0  # WAIT_OBJECT_0

        _time.sleep(0.05)
        return 258  # WAIT_TIMEOUT


reload_kernel = SignalOnceKernel()
reload_window = FakeWindow()

handle = start_reload_listener(reload_window, kernel32=reload_kernel)

assert handle is not None
assert reload_kernel.created == [WINDOW_RELOAD_EVENT]

deadline = _time.monotonic() + 2.0
while not reload_window.loaded_urls and _time.monotonic() < deadline:
    _time.sleep(0.01)

assert reload_window.loaded_urls
assert reload_window.loaded_urls[0].startswith("http://")

print(
    "✓ Signalling the reload event makes the open window reload the "
    "real dashboard URL, on its own background thread"
)

run_reload_kernel = FakeKernel()
run_reload_webview = FakeWebview()
received_window = []

run(
    webview_module=run_reload_webview,
    kernel32=run_reload_kernel,
    user32=absent,
    wait=lambda _url: True,
    fallback_notifier=lambda _url: None,
    reload_listener=lambda window, *_a, **_kw: received_window.append(
        window
    ),
)

assert received_window == [run_reload_webview.window]

print(
    "✓ run() wires the reload listener up to the exact window it just "
    "created, not a stale or placeholder reference"
)

try:
    import webview as real_webview
except Exception as error:
    real_webview = None
    print(f"- pywebview could not be imported here ({type(error).__name__}); "
          "setting-name check skipped")

if real_webview is not None:
    # The real settings object only lets existing keys be changed, so this
    # proves the mechanism desktop_window.run relies on (and fails if a
    # pywebview upgrade renames or removes the setting).
    assert "ALLOW_DOWNLOADS" in real_webview.settings, (
        "pywebview renamed or removed ALLOW_DOWNLOADS; "
        "update desktop_window.run"
    )
    original_download_setting = real_webview.settings["ALLOW_DOWNLOADS"]
    try:
        real_webview.settings["ALLOW_DOWNLOADS"] = True
        assert real_webview.settings["ALLOW_DOWNLOADS"] is True
    finally:
        real_webview.settings["ALLOW_DOWNLOADS"] = original_download_setting

    print("✓ The installed pywebview accepts the ALLOW_DOWNLOADS setting")


class SettingsRefusingWebview(FakeWebview):

    def __init__(self):

        super().__init__()

        class Refusing:

            def __setitem__(self, key, value):

                raise KeyError(f"Cannot add new key '{key}'.")

        self.settings = Refusing()


refusing_webview = SettingsRefusingWebview()
refusing_logs = []
refusing_opened = []
refusing_fallback_notified = []
run(
    webview_module=refusing_webview,
    kernel32=FakeKernel(),
    user32=absent,
    browser_opener=refusing_opened.append,
    wait=lambda _url: True,
    log=refusing_logs.append,
    fallback_notifier=refusing_fallback_notified.append,
)

assert len(refusing_webview.created) == 1
assert refusing_webview.started is True
assert refusing_opened == []
assert len(refusing_logs) == 1
assert "Downloads could not be enabled" in refusing_logs[0]
assert refusing_fallback_notified == []

print("✓ If downloads cannot be enabled, the window still opens and says so")

running_kernel = FakeKernel(busy_names={WINDOW_MUTEX_NAME})
running_webview = FakeWebview()
running_user32 = FakeUser32(known_titles={WINDOW_TITLE})

run(
    webview_module=running_webview,
    kernel32=running_kernel,
    user32=running_user32,
    wait=lambda _url: True,
)

assert running_webview.created == []
assert running_webview.started is False
assert running_user32.focused == [99]

print("✓ A second run focuses the existing window instead of opening one")


class BrokenWebview:

    def create_window(self, title, url, **_options):

        raise RuntimeError("WebView2 is not available")

    def start(self, **_options):

        raise AssertionError("start should not run after create_window fails")


opened = []
broken_logs = []
broken_fallback_notified = []
broken_kernel = FakeKernel()
run(
    webview_module=BrokenWebview(),
    kernel32=broken_kernel,
    user32=absent,
    browser_opener=opened.append,
    wait=lambda _url: True,
    log=broken_logs.append,
    fallback_notifier=broken_fallback_notified.append,
)

assert opened == [url]
assert broken_kernel.closed == [1]
assert len(broken_logs) == 1
assert "RuntimeError" in broken_logs[0]
assert "WebView2 is not available" in broken_logs[0]
assert broken_fallback_notified == [url]

print("✓ A WebView2 failure opens the browser fallback and still releases the lock")
print("✓ A WebView2 failure records why the browser was used")
print("✓ A WebView2 failure fires the fallback push notification")

not_ready_opened = []
not_ready_logs = []
not_ready_fallback_notified = []
not_ready_webview = FakeWebview()
not_ready_kernel = FakeKernel()
run(
    webview_module=not_ready_webview,
    kernel32=not_ready_kernel,
    user32=absent,
    browser_opener=not_ready_opened.append,
    wait=lambda _url: False,
    log=not_ready_logs.append,
    fallback_notifier=not_ready_fallback_notified.append,
)

assert not_ready_opened == [url]
assert not_ready_webview.started is False
assert not_ready_kernel.closed == [1]
assert len(not_ready_logs) == 1
assert "did not answer" in not_ready_logs[0]
assert not_ready_fallback_notified == [url]

print("✓ A dashboard that never answers records why the browser was used")
print("✓ A dashboard that never answers still attempts the fallback push notification")

missing_opened = []
missing_notes = []
missing_logs = []
missing_fallback_notified = []
missing_webview = FakeWebview()
missing_kernel = FakeKernel()
run(
    webview_module=missing_webview,
    kernel32=missing_kernel,
    user32=absent,
    browser_opener=missing_opened.append,
    runtime_available=lambda: False,
    missing_notifier=lambda: missing_notes.append("missing"),
    wait=lambda _url: True,
    log=missing_logs.append,
    fallback_notifier=missing_fallback_notified.append,
)

assert missing_notes == ["missing"]
assert missing_webview.settings["ALLOW_DOWNLOADS"] is False
assert missing_opened == [url]
assert len(missing_logs) == 1
assert "WebView2 runtime not found" in missing_logs[0]
assert missing_webview.started is False
assert missing_kernel.closed == [1]
assert missing_fallback_notified == [url]

print("✓ A missing WebView2 runtime warns and opens the browser without starting the native window")
print("✓ A missing WebView2 runtime fires the fallback push notification")

calls = {"n": 0}


def flaky_fetch(_url, timeout=2):

    calls["n"] += 1
    if calls["n"] == 1:
        raise TimeoutError("not ready")
    return True


times = iter([0.0, 0.1, 0.2])
assert wait_for_dashboard(
    "http://127.0.0.1:8765",
    timeout=5,
    sleeper=lambda _delay: None,
    opener=flaky_fetch,
    clock=lambda: next(times, 10.0),
) is True
assert calls["n"] == 2

print("✓ Native window waits until the dashboard answers")

# Right after sign-in the dashboard page takes about 5 s to render (Docker
# Desktop still starting), longer than the old 2 s probe, so the window
# gave up after 20 s and opened the browser. Probe the cheap status
# endpoint with a longer timeout instead.
assert PROBE_TIMEOUT_SECONDS >= 5
assert readiness_url("http://127.0.0.1:8765") == (
    "http://127.0.0.1:8765/tray/players"
)
assert readiness_url("http://127.0.0.1:8765/") == (
    "http://127.0.0.1:8765/tray/players"
)

seen_timeouts = []


def recording_fetch(_url, timeout=None):

    seen_timeouts.append(timeout)
    return True


assert wait_for_dashboard(
    "http://127.0.0.1:8765/tray/players",
    timeout=5,
    sleeper=lambda _delay: None,
    opener=recording_fetch,
) is True
assert seen_timeouts == [PROBE_TIMEOUT_SECONDS]

print("✓ The readiness probe allows a slow first answer instead of 2 seconds")

http_error_calls = {"n": 0}


def refusing_fetch(_url, timeout=None):

    http_error_calls["n"] += 1
    raise urllib.error.HTTPError(_url, 403, "Forbidden", {}, None)


assert wait_for_dashboard(
    "http://127.0.0.1:8765/tray/players",
    timeout=5,
    sleeper=lambda _delay: None,
    opener=refusing_fetch,
) is True
assert http_error_calls["n"] == 1

print("✓ An HTTP error status still proves the server is answering")

down_times = iter([0.0, 0.1, 0.2, 0.3])


def down_fetch(_url, timeout=None):

    raise urllib.error.URLError("connection refused")


assert wait_for_dashboard(
    "http://127.0.0.1:8765/tray/players",
    timeout=0.25,
    sleeper=lambda _delay: None,
    opener=down_fetch,
    clock=lambda: next(down_times, 10.0),
) is False

print("✓ A server that never answers still reports not ready")

probed = []
original_wait = window_module.wait_for_dashboard
window_module.wait_for_dashboard = lambda url, **_kw: probed.append(url) or True
try:
    default_webview = FakeWebview()
    default_kernel = FakeKernel()
    default_logs = []
    default_opened = []
    default_fallback_notified = []
    run(
        webview_module=default_webview,
        kernel32=default_kernel,
        user32=absent,
        browser_opener=default_opened.append,
        log=default_logs.append,
        fallback_notifier=default_fallback_notified.append,
    )
finally:
    window_module.wait_for_dashboard = original_wait

assert probed == [readiness_url(url)]
assert len(default_webview.created) == 1
assert default_opened == []
assert default_logs == []
assert default_fallback_notified == []

print("✓ The window checks the cheap status endpoint and opens natively")

source_icon = (
    Path(__file__).resolve().parents[1]
    / "assets"
    / "orion.ico"
)
icon = window_icon_path(
    argv0=Path(__file__).resolve().parents[1]
    / "scripts"
    / "desktop_window.py",
    exists=lambda path: Path(path) == source_icon,
)
assert icon == source_icon

packaged = window_icon_path(
    argv0=r"C:\Programs\StreamGaffer\desktop_window\desktop_window.exe",
    exists=lambda path: Path(path) == (
        Path("C:/Programs/StreamGaffer") / "assets" / "orion.ico"
    ),
)
assert packaged == Path("C:/Programs/StreamGaffer") / "assets" / "orion.ico"

print("✓ Window icon lookup finds assets\\orion.ico in source and packaged layouts")

import tempfile

with tempfile.TemporaryDirectory() as temp:
    write_window_log("first reason", root=temp)
    write_window_log("second reason", root=temp)
    written = (Path(temp) / "logs" / "desktop-window.log").read_text(
        encoding="utf-8"
    )

    assert "first reason" in written
    assert "second reason" in written
    assert len(written.splitlines()) == 2

    blocker = Path(temp) / "not-a-folder"
    blocker.write_text("x", encoding="utf-8")
    write_window_log("cannot be written", root=blocker)

print("✓ The window log appends reasons and never raises when it cannot write")

notify_requests = []
notify_header_names = []


def recording_notify_fetch(request, timeout=None):

    notify_requests.append(
        (request.full_url, request.data, request.get_method(), timeout)
    )
    notify_header_names.extend(
        name.lower() for name, _value in request.header_items()
    )
    return True


notify_window_fallback(
    "http://127.0.0.1:8765", opener=recording_notify_fetch
)

assert notify_requests == [
    (
        "http://127.0.0.1:8765" + FALLBACK_NOTIFY_PATH,
        b"",
        "POST",
        PROBE_TIMEOUT_SECONDS,
    )
]

print("✓ The fallback push notification POSTs to the loopback-only endpoint")

# The endpoint refuses anything a web browser labelled with an Origin or
# Sec-Fetch-Site header (see tests/test_mobile_settings_routes.py), so
# this plain-Python caller must never send either.
assert "origin" not in notify_header_names
assert not any(
    name.startswith("sec-fetch-") for name in notify_header_names
)

print("✓ The fallback push notification carries no browser-only headers")


def failing_notify_fetch(_request, timeout=None):

    raise urllib.error.URLError("connection refused")


# Must never raise - the caller has already opened the browser fallback
# by the time this runs, and a missing dashboard/push token/network is
# an entirely expected, harmless outcome, not an error worth surfacing.
notify_window_fallback(
    "http://127.0.0.1:8765", opener=failing_notify_fetch
)

print("✓ A failed fallback push notification is swallowed silently")

print()
print("✓ Desktop window test passed")
