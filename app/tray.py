import ctypes
import os
import subprocess
import sys
import threading
from pathlib import Path

import requests

from app.desktop_window import close_existing_window
from app.lifecycle import (
    OrionLifecycleController,
    StartupRegistration,
    pythonw_executable,
    running_frozen,
)
from app.product_identity import TRAY_MUTEX_NAMES, dashboard_url


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEV_DESKTOP_WINDOW_SCRIPT = PROJECT_ROOT / "scripts" / "desktop_window.py"
ERROR_ALREADY_EXISTS = 183
PLAYER_REQUEST_TIMEOUT_SECONDS = 5
PLAYER_LAUNCH_TIMEOUT_SECONDS = 180


def _kernel32():

    return ctypes.windll.kernel32


def acquire_tray_lock(kernel32=None):

    import os

    if os.name != "nt":
        return True

    selected = kernel32 or _kernel32()
    handles = []

    for name in TRAY_MUTEX_NAMES:

        handle = selected.CreateMutexW(None, False, name)

        if not handle:
            for existing in handles:
                selected.CloseHandle(existing)
            raise ctypes.WinError()

        if selected.GetLastError() == ERROR_ALREADY_EXISTS:
            selected.CloseHandle(handle)
            for existing in handles:
                selected.CloseHandle(existing)
            return None

        handles.append(handle)

    return handles


def release_tray_lock(handle, kernel32=None):

    import os

    if handle is None or handle is True or os.name != "nt":
        return

    selected = kernel32 or _kernel32()

    for item in handle if isinstance(handle, (list, tuple)) else [handle]:
        selected.CloseHandle(item)


def frozen_install_root(argv0=None):
    # tray_app.exe lives in its own TRAYAPPFOLDER subfolder of APPFOLDER,
    # with desktop_window.exe in a DESKTOPWINDOWFOLDER sibling of that -
    # see packaging/wix/Package.wxs for the installed layout this mirrors.
    # Uses sys.argv[0], not sys.executable - confirmed live that Nuitka
    # standalone points sys.executable at an internal stub, never the
    # compiled exe that was actually launched (see app/lifecycle.py's
    # running_frozen()).
    return Path(argv0 or sys.argv[0]).resolve().parent.parent


def packaged_cinema_tray_script(argv0=None, exists=None):

    candidate = frozen_install_root(argv0) / "orion-tray.ps1"
    is_file = exists or (lambda path: path.is_file())
    return candidate if is_file(candidate) else None


def run_packaged_cinema_tray(
    open_dashboard=False,
    runner=None,
    argv0=None,
    exists=None,
):

    script = packaged_cinema_tray_script(argv0=argv0, exists=exists)

    if script is None:
        return False

    command = [
        "powershell.exe",
        "-STA",
        "-NoProfile",
        "-WindowStyle",
        "Hidden",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script),
    ]

    if open_dashboard:
        command.append("-OpenDashboard")

    launch = runner or subprocess.run
    kwargs = {"cwd": str(script.parent)}

    if os.name == "nt" and runner is None:
        kwargs["creationflags"] = getattr(
            subprocess,
            "CREATE_NO_WINDOW",
            0,
        )

    launch(command, **kwargs)
    return True


def frozen_desktop_window_executable(argv0=None, exists=None):
    candidate = (
        frozen_install_root(argv0)
        / "desktop_window"
        / "desktop_window.exe"
    )
    is_file = exists or (lambda path: path.is_file())
    return candidate if is_file(candidate) else None


def frozen_tray_icon_path(argv0=None, exists=None):
    candidate = (
        frozen_install_root(argv0)
        / "assets"
        / "orion-icon.png"
    )
    is_file = exists or (lambda path: path.is_file())
    return candidate if is_file(candidate) else None


def open_dashboard_window():

    if running_frozen():
        frozen = frozen_desktop_window_executable()

        if frozen is not None:
            subprocess.Popen([str(frozen)], cwd=str(frozen.parent))
            return True

    subprocess.Popen(
        [str(pythonw_executable()), str(DEV_DESKTOP_WINDOW_SCRIPT)],
        cwd=str(PROJECT_ROOT),
    )
    return True


def fetch_player_catalog():

    try:
        response = requests.get(
            f"{dashboard_url()}/tray/players",
            timeout=PLAYER_REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        return response.json()
    except requests.RequestException:
        return None


def launch_player(player_id, token):

    try:
        response = requests.post(
            f"{dashboard_url()}/tray/players/{player_id}/launch",
            data={"token": token},
            timeout=PLAYER_LAUNCH_TIMEOUT_SECONDS,
        )
        payload = response.json()
        return str(payload.get("message") or "StreamGaffer could not launch that player.")
    except requests.RequestException:
        return "StreamGaffer could not reach the running app to launch that player."


GUIDED_RECOMMENDATION_POLL_SECONDS = 5
GUIDED_RECOMMENDATION_TIMEOUT_SECONDS = 5


def fetch_guided_recommendation():

    try:
        response = requests.get(
            f"{dashboard_url()}/audio-guidance/status",
            timeout=GUIDED_RECOMMENDATION_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        return response.json()
    except requests.RequestException:
        return None


class TrayApplication:

    def __init__(
        self,
        controller=None,
        startup=None,
        icon_factory=None,
        catalog_fetcher=None,
        player_launcher=None,
        window_closer=None,
        guided_recommendation_fetcher=None,
        guided_poll_seconds=None,
    ):

        self.controller = controller or OrionLifecycleController(
            opener=lambda _url: open_dashboard_window(),
        )
        self.startup = startup or StartupRegistration()
        self._icon_factory = icon_factory
        self._catalog_fetcher = catalog_fetcher or fetch_player_catalog
        self._player_launcher = player_launcher or launch_player
        self._window_closer = window_closer or close_existing_window
        self._guided_recommendation_fetcher = (
            guided_recommendation_fetcher or fetch_guided_recommendation
        )
        self._guided_poll_seconds = (
            GUIDED_RECOMMENDATION_POLL_SECONDS
            if guided_poll_seconds is None
            else guided_poll_seconds
        )
        self._shown_guided_session_id = None
        self._stop_guided_polling = threading.Event()
        self._guided_polling_thread = None
        self.icon = None

    def _status_text(self, _item=None):

        return f"Status: {self.controller.status().capitalize()}"

    def _restart_text(self, _item=None):

        return "Restart StreamGaffer" if self.controller.running() else "Start StreamGaffer"

    def _startup_checked(self, _item=None):

        return self.startup.enabled()

    def _running(self, _item=None):

        return self.controller.running()

    def _on_open(self, _icon=None, _item=None):

        self.controller.open_dashboard()

    def _on_restart(self, _icon=None, _item=None):

        if self.controller.running():
            self.controller.restart_and_open_dashboard()
        else:
            self.controller.open_dashboard()

    def _on_stop(self, _icon=None, _item=None):

        self.controller.stop()

    def _on_toggle_startup(self, _icon=None, _item=None):

        self.startup.set_enabled(not self.startup.enabled())

    def _check_guided_recommendation(self):

        data = self._guided_recommendation_fetcher()

        if not data:
            return

        message = data.get("guided_recommendation")
        session_id = data.get("session_id")

        if not message or not session_id:
            return

        # Once per session: the dashboard polls every few seconds and
        # re-sends the same recommendation each time, so without this
        # guard the same toast would pop up repeatedly through a film.
        if session_id == self._shown_guided_session_id:
            return

        self._shown_guided_session_id = session_id

        if self.icon is None:
            return

        try:
            self.icon.notify(message, "StreamGaffer")
        except NotImplementedError:
            pass

    def _poll_guided_recommendation(self):

        while not self._stop_guided_polling.wait(self._guided_poll_seconds):

            try:
                self._check_guided_recommendation()
            # A missed or malformed toast must never crash the tray.
            except Exception:
                pass

    def _on_exit(self, icon=None, _item=None):

        self._stop_guided_polling.set()

        # Hide and stop the icon before waiting on the runtime. The
        # pystray menu callback runs on the Windows notify-icon thread;
        # blocking that thread in controller.stop() leaves a ghost icon
        # after Exit, which is what testers saw on the packaged MSI.
        target = icon if icon is not None else self.icon

        if target is not None:
            try:
                target.visible = False
            except Exception:
                pass
            target.stop()

        try:
            self._window_closer()
        except Exception:
            pass

        self.controller.stop()

    def _make_launch_handler(self, player_id, token):

        def handler(icon, item):

            message = self._player_launcher(player_id, token)

            if self.icon is not None:
                try:
                    self.icon.notify(message, "StreamGaffer")
                except NotImplementedError:
                    pass

        return handler

    def _launch_menu_items(self):

        import pystray

        catalog = self._catalog_fetcher()

        if not catalog:
            return []

        players = [
            player
            for player in catalog.get("players", [])
            if player.get("available")
        ]

        if not players:
            return []

        token = catalog.get("token", "")
        items = []

        for player in players:

            items.append(
                pystray.MenuItem(
                    f"Launch {player['name']}",
                    self._make_launch_handler(player["id"], token),
                    enabled=bool(player.get("can_open")),
                )
            )

        return items

    def _player_menu_items(self):

        import pystray

        items = self._launch_menu_items()

        if items:
            return items

        return [pystray.MenuItem("No players detected", None, enabled=False)]

    def build_menu(self):

        import pystray

        entries = [
            pystray.MenuItem("Open StreamGaffer", self._on_open, default=True),
            pystray.Menu.SEPARATOR,
        ]
        launches = self._launch_menu_items()

        if launches:
            entries.extend(launches)
            entries.append(pystray.Menu.SEPARATOR)

        entries.extend(
            [
                pystray.MenuItem(self._status_text, None, enabled=False),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(self._restart_text, self._on_restart),
                pystray.MenuItem(
                    "Stop StreamGaffer",
                    self._on_stop,
                    enabled=self._running,
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(
                    "Start with Windows",
                    self._on_toggle_startup,
                    checked=self._startup_checked,
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Exit StreamGaffer", self._on_exit),
            ]
        )
        return pystray.Menu(*entries)

    def _load_image(self):

        from PIL import Image

        if running_frozen():
            frozen = frozen_tray_icon_path()
            if frozen is not None:
                return Image.open(frozen)

        icon_path = PROJECT_ROOT / "assets" / "orion-icon.png"

        if icon_path.is_file():
            return Image.open(icon_path)

        return Image.new("RGBA", (64, 64), (31, 111, 235, 255))

    def build_icon(self):

        if self._icon_factory is not None:
            return self._icon_factory(self)

        import pystray

        return pystray.Icon(
            "StreamGaffer",
            icon=self._load_image(),
            title="StreamGaffer - Stopped",
            menu=self.build_menu(),
        )

    def run(self, open_dashboard=False):

        self.icon = self.build_icon()

        if open_dashboard:
            self.controller.open_dashboard()
        else:
            self.controller.start()

        self._guided_polling_thread = threading.Thread(
            target=self._poll_guided_recommendation,
            name="streamgaffer-guided-audio-toast",
            daemon=True,
        )
        self._guided_polling_thread.start()

        self.icon.run()


def run(open_dashboard=False, application=None):

    if application is None and running_frozen():
        if run_packaged_cinema_tray(open_dashboard=open_dashboard):
            return

    lock = acquire_tray_lock()

    if lock is None:
        if open_dashboard:
            (application or TrayApplication()).controller.open_dashboard()
        return

    try:
        app = application or TrayApplication()
        app.run(open_dashboard=open_dashboard)
    finally:
        release_tray_lock(lock)
