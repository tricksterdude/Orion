from pathlib import Path

from app.product_identity import TRAY_MUTEX_NAMES
from app.tray import (
    TrayApplication,
    acquire_tray_lock,
    frozen_desktop_window_executable,
    frozen_tray_icon_path,
    packaged_cinema_tray_script,
    release_tray_lock,
    run_packaged_cinema_tray,
)


print("=" * 60)
print("TRAY TEST")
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


kernel = FakeKernel()
handles = acquire_tray_lock(kernel32=kernel)

assert handles == [1, 2]
assert kernel.created == list(TRAY_MUTEX_NAMES)

print("✓ A free tray lock acquires one handle per mutex name")

busy = FakeKernel(busy_names={TRAY_MUTEX_NAMES[1]})
rejected = acquire_tray_lock(kernel32=busy)

assert rejected is None
assert busy.closed

print("✓ An already-running tray blocks a second lock")

release_tray_lock(handles, kernel32=kernel)

assert kernel.closed == [1, 2]

print("✓ Releasing the lock closes every handle")


class FakeController:

    def __init__(self, running=False):

        self._running = running
        self.calls = []

    def running(self):

        return self._running

    def status(self):

        return "running" if self._running else "stopped"

    def start(self):

        self.calls.append("start")
        self._running = True

    def stop(self):

        self.calls.append("stop")
        self._running = False

    def restart(self):

        self.calls.append("restart")

    def open_dashboard(self):

        self.calls.append("open_dashboard")

    def restart_and_open_dashboard(self):

        self.calls.append("restart_and_open_dashboard")


class FakeStartup:

    def __init__(self, enabled=False):

        self._enabled = enabled

    def enabled(self):

        return self._enabled

    def set_enabled(self, value):

        self._enabled = bool(value)


controller = FakeController(running=False)
startup = FakeStartup(enabled=False)
app = TrayApplication(controller=controller, startup=startup)

assert app._status_text() == "Status: Stopped"
assert app._restart_text() == "Start StreamGaffer"
assert app._startup_checked() is False
assert app._running() is False

print("✓ Menu text reflects a stopped, unregistered runtime")

controller._running = True

assert app._status_text() == "Status: Running"
assert app._restart_text() == "Restart StreamGaffer"
assert app._running() is True

print("✓ Menu text reflects a running runtime")

app._on_open()
assert controller.calls[-1] == "open_dashboard"

app._on_restart()
assert controller.calls[-1] == "restart_and_open_dashboard"

controller._running = False
app._on_restart()
assert controller.calls[-1] == "open_dashboard"

app._on_stop()
assert controller.calls[-1] == "stop"

print("✓ Menu actions call through to the lifecycle controller")
print(
    "✓ Both Start and Restart from the tray open the window - unlike "
    "a restart from inside the dashboard or the phone, there's no "
    "existing window here to keep open, so the tray always opens one"
)

app._on_toggle_startup()
assert startup.enabled() is True

app._on_toggle_startup()
assert startup.enabled() is False

print("✓ The startup toggle flips StartupRegistration")


class FakeIcon:

    def __init__(self, events=None):

        self.stopped = False
        self.visible = True
        self.events = events if events is not None else []

    def stop(self):

        self.visible = False
        self.stopped = True
        self.events.append("icon")


exit_order = []
icon = FakeIcon(events=exit_order)


class OrderedController(FakeController):

    def stop(self):

        exit_order.append("runtime")
        super().stop()


ordered = TrayApplication(
    controller=OrderedController(running=True),
    startup=startup,
    window_closer=lambda: exit_order.append("window"),
)
ordered._on_exit(icon=icon)

assert icon.visible is False
assert icon.stopped is True
assert exit_order == ["icon", "window", "runtime"]
assert ordered.controller.calls[-1] == "stop"

print("✓ Exit hides the icon, closes the native window, then stops the runtime")


def empty_catalog():

    return None


def unavailable_catalog():

    return {
        "token": "tok",
        "players": [{"id": "a", "name": "A", "available": False, "can_open": False}],
    }


def real_catalog():

    return {
        "token": "tok",
        "players": [
            {"id": "a", "name": "A", "available": True, "can_open": True},
            {"id": "b", "name": "B", "available": True, "can_open": False},
        ],
    }


no_catalog_app = TrayApplication(
    controller=controller,
    startup=startup,
    catalog_fetcher=empty_catalog,
)
items = no_catalog_app._player_menu_items()
assert len(items) == 1
assert items[0].text == "No players detected"
assert items[0].enabled is False

print("✓ No reachable runtime shows a single disabled placeholder")

unavailable_app = TrayApplication(
    controller=controller,
    startup=startup,
    catalog_fetcher=unavailable_catalog,
)
items = unavailable_app._player_menu_items()
assert len(items) == 1
assert items[0].text == "No players detected"

print("✓ A catalog with no available players still shows the placeholder")

launched = []

real_app = TrayApplication(
    controller=controller,
    startup=startup,
    catalog_fetcher=real_catalog,
    player_launcher=lambda player_id, token: launched.append((player_id, token)) or "done",
)
items = real_app._player_menu_items()
assert [item.text for item in items] == ["Launch A", "Launch B"]
assert items[0].enabled is True
assert items[1].enabled is False

items[0](None)
assert launched == [("a", "tok")]

print("✓ Available players get a launch item wired to the launcher")

menu = TrayApplication(
    controller=controller,
    startup=startup,
    catalog_fetcher=empty_catalog,
).build_menu()
assert len(list(menu)) > 0

print("✓ build_menu() assembles a real pystray.Menu without error")

image = TrayApplication(controller=controller, startup=startup)._load_image()
assert image.size[0] > 0 and image.size[1] > 0

print("✓ The tray icon image loads from the packaged asset")

frozen_window = frozen_desktop_window_executable(
    argv0="C:/Programs/StreamGaffer/tray_app/tray_app.exe",
    exists=lambda path: str(path).replace("\\", "/").endswith(
        "desktop_window/desktop_window.exe"
    ),
)
assert frozen_window == (
    Path("C:/Programs/StreamGaffer")
    / "desktop_window"
    / "desktop_window.exe"
)

frozen_icon = frozen_tray_icon_path(
    argv0="C:/Programs/StreamGaffer/tray_app/tray_app.exe",
    exists=lambda path: str(path).replace("\\", "/").endswith(
        "assets/orion-icon.png"
    ),
)
assert frozen_icon == (
    Path("C:/Programs/StreamGaffer") / "assets" / "orion-icon.png"
)

print("✓ Frozen tray paths resolve the installed MSI layout")

cinema_script = packaged_cinema_tray_script(
    argv0="C:/Programs/StreamGaffer/tray_app/tray_app.exe",
    exists=lambda path: str(path).replace("\\", "/").endswith(
        "orion-tray.ps1"
    ),
)
assert cinema_script == (
    Path("C:/Programs/StreamGaffer") / "orion-tray.ps1"
)
assert packaged_cinema_tray_script(
    argv0="C:/Programs/StreamGaffer/tray_app/tray_app.exe",
    exists=lambda _path: False,
) is None

captured = {}


def fake_tray_run(command, **kwargs):

    captured["command"] = command
    captured["cwd"] = kwargs.get("cwd")


assert run_packaged_cinema_tray(
    open_dashboard=True,
    runner=fake_tray_run,
    argv0="C:/Programs/StreamGaffer/tray_app/tray_app.exe",
    exists=lambda path: str(path).replace("\\", "/").endswith(
        "orion-tray.ps1"
    ),
) is True
assert captured["command"][0] == "powershell.exe"
assert captured["command"][1] == "-STA"
assert captured["command"][-1] == "-OpenDashboard"
assert str(captured["command"][-2]).replace("\\", "/").endswith(
    "orion-tray.ps1"
)

print("✓ Packaged tray_app launches the cinema PowerShell tray")

menu_labels = [
    getattr(item, "text", None) or str(item)
    for item in TrayApplication(
        controller=controller,
        startup=startup,
        catalog_fetcher=real_catalog,
        player_launcher=lambda player_id, token: "done",
    ).build_menu()
]
assert "Players" not in menu_labels
assert "Launch A" in menu_labels
assert "Launch B" in menu_labels

print("✓ Fallback pystray menu lists Launch rows instead of a Players submenu")


class NotifyingIcon:

    def __init__(self, raise_not_implemented=False):

        self.notifications = []
        self.raise_not_implemented = raise_not_implemented

    def notify(self, message, title):

        if self.raise_not_implemented:
            raise NotImplementedError

        self.notifications.append((message, title))


class FakeGuidedRecommendationFetcher:

    def __init__(self):

        self.responses = []

    def queue(self, response):

        self.responses.append(response)

    def __call__(self):

        return self.responses.pop(0) if self.responses else None


fetcher = FakeGuidedRecommendationFetcher()
toast_app = TrayApplication(
    guided_recommendation_fetcher=fetcher,
)
toast_app.icon = NotifyingIcon()

# No data at all from the dashboard: nothing to show.
fetcher.queue(None)
toast_app._check_guided_recommendation()
assert toast_app.icon.notifications == []

# A session with no recommendation (Automatic mode, or nothing immersive
# playing) stays quiet too.
fetcher.queue({"session_id": "session-1", "guided_recommendation": None})
toast_app._check_guided_recommendation()
assert toast_app.icon.notifications == []

# A genuine recommendation notifies once.
fetcher.queue({
    "session_id": "session-1",
    "guided_recommendation": "This title appears to be Dolby Atmos.",
})
toast_app._check_guided_recommendation()
assert toast_app.icon.notifications == [
    ("This title appears to be Dolby Atmos.", "StreamGaffer")
]

# The dashboard re-sends the same recommendation on every poll; the same
# session must not toast twice.
fetcher.queue({
    "session_id": "session-1",
    "guided_recommendation": "This title appears to be Dolby Atmos.",
})
toast_app._check_guided_recommendation()
assert len(toast_app.icon.notifications) == 1

# A new playback session with its own recommendation toasts again.
fetcher.queue({
    "session_id": "session-2",
    "guided_recommendation": "This title appears to be DTS:X.",
})
toast_app._check_guided_recommendation()
assert toast_app.icon.notifications == [
    ("This title appears to be Dolby Atmos.", "StreamGaffer"),
    ("This title appears to be DTS:X.", "StreamGaffer"),
]

print(
    "✓ A guided-mode recommendation toasts once per playback session, "
    "not on every dashboard poll"
)

# A backend that cannot show notifications (pystray's NotImplementedError)
# must not crash the check.
silent_app = TrayApplication(
    guided_recommendation_fetcher=FakeGuidedRecommendationFetcher(),
)
silent_app.icon = NotifyingIcon(raise_not_implemented=True)
silent_app._guided_recommendation_fetcher = lambda: {
    "session_id": "session-3",
    "guided_recommendation": "This title appears to be Dolby Atmos.",
}
silent_app._check_guided_recommendation()

print("✓ An unsupported notification backend is handled safely")

print()
print("✓ Tray test passed")
