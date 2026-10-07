import os
import subprocess
import sys
from pathlib import Path

from app.lifecycle import pythonw_executable, running_frozen


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEV_DESKTOP_WINDOW_SCRIPT = PROJECT_ROOT / "scripts" / "desktop_window.py"
SOURCE_TRAY_SCRIPT = PROJECT_ROOT / "scripts" / "orion-tray.ps1"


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


def _run_tray_script(script, open_dashboard=False, runner=None):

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


def run_packaged_cinema_tray(
    open_dashboard=False,
    runner=None,
    argv0=None,
    exists=None,
):

    script = packaged_cinema_tray_script(argv0=argv0, exists=exists)

    if script is None:
        return False

    return _run_tray_script(script, open_dashboard, runner)


def run_source_cinema_tray(open_dashboard=False, runner=None, exists=None):
    """The same tray, started from a source checkout."""

    is_file = exists or (lambda path: path.is_file())

    if not is_file(SOURCE_TRAY_SCRIPT):
        return False

    return _run_tray_script(SOURCE_TRAY_SCRIPT, open_dashboard, runner)


def frozen_desktop_window_executable(argv0=None, exists=None):
    candidate = (
        frozen_install_root(argv0)
        / "desktop_window"
        / "desktop_window.exe"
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


def run(open_dashboard=False, runner=None):
    # The tray is StreamGaffer's own PowerShell tray (scripts/orion-tray.ps1):
    # next to the installed program, or in a source checkout. Its menu, icon
    # and notifications use Windows' own notification-area and menu code, so
    # no third-party tray library is involved. It keeps its own single-copy
    # lock, so a second start just opens the dashboard.
    if running_frozen():
        launched = run_packaged_cinema_tray(
            open_dashboard=open_dashboard, runner=runner
        )
    else:
        launched = run_source_cinema_tray(
            open_dashboard=open_dashboard, runner=runner
        )

    if not launched and open_dashboard:
        # Without the tray script there is no icon to offer, but asking for
        # the dashboard should still show it.
        open_dashboard_window()
