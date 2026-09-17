from app.desktop_window import (
    WINDOW_MUTEX_NAME,
    WINDOW_TITLE,
    acquire_window_lock,
    focus_existing_window,
    release_window_lock,
    run,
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


class FakeUser32:

    def __init__(self, known_titles=()):

        self.known_titles = set(known_titles)
        self.focused = []
        self.restored = []

    def FindWindowW(self, _class_name, title):

        return 99 if title in self.known_titles else 0

    def ShowWindow(self, hwnd, command):

        self.restored.append((hwnd, command))
        return True

    def SetForegroundWindow(self, hwnd):

        self.focused.append(hwnd)
        return True


class FakeWebview:

    def __init__(self):

        self.created = []
        self.started = False

    def create_window(self, title, url):

        self.created.append((title, url))

    def start(self):

        self.started = True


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

fresh_kernel = FakeKernel()
fresh_webview = FakeWebview()

run(webview_module=fresh_webview, kernel32=fresh_kernel, user32=absent)

assert len(fresh_webview.created) == 1
title, url = fresh_webview.created[0]
assert title == WINDOW_TITLE
assert url.startswith("http://")
assert fresh_webview.started is True
assert fresh_kernel.closed == [1]

print("✓ A fresh run opens exactly one window and releases the lock")

running_kernel = FakeKernel(busy_names={WINDOW_MUTEX_NAME})
running_webview = FakeWebview()
running_user32 = FakeUser32(known_titles={WINDOW_TITLE})

run(
    webview_module=running_webview,
    kernel32=running_kernel,
    user32=running_user32,
)

assert running_webview.created == []
assert running_webview.started is False
assert running_user32.focused == [99]

print("✓ A second run focuses the existing window instead of opening one")


class BrokenWebview:

    def create_window(self, title, url):

        raise RuntimeError("WebView2 is not available")

    def start(self):

        raise AssertionError("start should not run after create_window fails")


opened = []
broken_kernel = FakeKernel()
run(
    webview_module=BrokenWebview(),
    kernel32=broken_kernel,
    user32=absent,
    browser_opener=opened.append,
)

assert opened == [url]
assert broken_kernel.closed == [1]

print("✓ A WebView2 failure opens the browser fallback and still releases the lock")

missing_opened = []
missing_notes = []
missing_webview = FakeWebview()
missing_kernel = FakeKernel()
run(
    webview_module=missing_webview,
    kernel32=missing_kernel,
    user32=absent,
    browser_opener=missing_opened.append,
    runtime_available=lambda: False,
    missing_notifier=lambda: missing_notes.append("missing"),
)

assert missing_notes == ["missing"]
assert missing_opened == [url]
assert missing_webview.started is False
assert missing_kernel.closed == [1]

print("✓ A missing WebView2 runtime warns and opens the browser without starting the native window")

print()
print("✓ Desktop window test passed")
