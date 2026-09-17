import ctypes
import subprocess
import sys
from pathlib import Path

import requests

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


class TrayApplication:

    def __init__(
        self,
        controller=None,
        startup=None,
        icon_factory=None,
        catalog_fetcher=None,
        player_launcher=None,
    ):

        self.controller = controller or OrionLifecycleController(
            opener=lambda _url: open_dashboard_window(),
        )
        self.startup = startup or StartupRegistration()
        self._icon_factory = icon_factory
        self._catalog_fetcher = catalog_fetcher or fetch_player_catalog
        self._player_launcher = player_launcher or launch_player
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
            self.controller.restart()
        else:
            self.controller.start()

    def _on_stop(self, _icon=None, _item=None):

        self.controller.stop()

    def _on_toggle_startup(self, _icon=None, _item=None):

        self.startup.set_enabled(not self.startup.enabled())

    def _on_exit(self, icon=None, _item=None):

        self.controller.stop()

        if icon is not None:
            icon.stop()

    def _make_launch_handler(self, player_id, token):

        def handler(icon, item):

            message = self._player_launcher(player_id, token)

            if self.icon is not None:
                try:
                    self.icon.notify(message, "StreamGaffer")
                except NotImplementedError:
                    pass

        return handler

    def _player_menu_items(self):

        import pystray

        catalog = self._catalog_fetcher()

        if not catalog:
            return [pystray.MenuItem("No players detected", None, enabled=False)]

        players = [
            player
            for player in catalog.get("players", [])
            if player.get("available")
        ]

        if not players:
            return [pystray.MenuItem("No players detected", None, enabled=False)]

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

    def build_menu(self):

        import pystray

        return pystray.Menu(
            pystray.MenuItem("Open StreamGaffer", self._on_open, default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(self._status_text, None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(self._restart_text, self._on_restart),
            pystray.MenuItem("Stop StreamGaffer", self._on_stop, enabled=self._running),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Players", pystray.Menu(lambda: self._player_menu_items())),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Start with Windows",
                self._on_toggle_startup,
                checked=self._startup_checked,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Exit StreamGaffer", self._on_exit),
        )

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

        self.icon.run()


def run(open_dashboard=False, application=None):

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
