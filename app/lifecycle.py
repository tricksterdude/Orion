import ctypes
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path

from app.product_identity import (
    INSTANCE_MUTEX_NAMES,
    STOP_EVENT_NAMES,
    WINDOW_RELOAD_EVENT,
    dashboard_url,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKGROUND_SCRIPT = PROJECT_ROOT / "background.py"
TRAY_LAUNCHER = PROJECT_ROOT / "scripts" / "orion-launch.vbs"
TRAY_SCRIPT = PROJECT_ROOT / "scripts" / "orion-tray.ps1"
RESTART_HELPER_SCRIPT = (
    PROJECT_ROOT / "scripts" / "restart_helper.py"
)
STARTUP_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_VALUE = "OrionHomeCinema"

EVENT_MODIFY_STATE = 0x0002
WAIT_OBJECT_0 = 0
ERROR_ALREADY_EXISTS = 183
CREATE_NEW_PROCESS_GROUP = 0x00000200
DETACHED_PROCESS = 0x00000008


def _kernel32():

    if os.name != "nt":
        return None

    return ctypes.windll.kernel32


def _configure_kernel32(selected):

    if selected is None:
        return

    signatures = {
        "CreateEventW": (
            [
                ctypes.c_void_p,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_wchar_p,
            ],
            ctypes.c_void_p,
        ),
        "OpenEventW": (
            [
                ctypes.c_uint32,
                ctypes.c_int,
                ctypes.c_wchar_p,
            ],
            ctypes.c_void_p,
        ),
        "CreateMutexW": (
            [
                ctypes.c_void_p,
                ctypes.c_int,
                ctypes.c_wchar_p,
            ],
            ctypes.c_void_p,
        ),
        "WaitForSingleObject": (
            [ctypes.c_void_p, ctypes.c_uint32],
            ctypes.c_uint32,
        ),
        "ResetEvent": ([ctypes.c_void_p], ctypes.c_int),
        "SetEvent": ([ctypes.c_void_p], ctypes.c_int),
        "CloseHandle": ([ctypes.c_void_p], ctypes.c_int),
    }

    for name, (arguments, result) in signatures.items():
        function = getattr(selected, name, None)

        try:
            function.argtypes = arguments
            function.restype = result
        except (AttributeError, TypeError):
            pass


class RuntimeStopSignal:

    def __init__(self, kernel32=None):

        self.kernel32 = kernel32 or _kernel32()
        self.handles = []

        _configure_kernel32(self.kernel32)

        if self.kernel32 is None:
            return

        for name in STOP_EVENT_NAMES:

            handle = self.kernel32.CreateEventW(
                None,
                True,
                False,
                name,
            )

            if not handle:
                self.close()
                raise ctypes.WinError()

            self.kernel32.ResetEvent(handle)
            self.handles.append(handle)

    def requested(self):

        if not self.handles:
            return False

        return any(
            self.kernel32.WaitForSingleObject(
                handle,
                0,
            )
            == WAIT_OBJECT_0
            for handle in self.handles
        )

    def close(self):

        if self.kernel32 is None:
            self.handles = []
            return

        for handle in self.handles:
            self.kernel32.CloseHandle(handle)

        self.handles = []


_window_kept_through_restart = threading.Event()


def keep_window_through_restart():

    # A restart from the dashboard's Restart button or from the phone
    # keeps the window open, because that window reloads itself once
    # StreamGaffer is back. Any other way of stopping closes it.
    _window_kept_through_restart.set()


def window_kept_through_restart():

    return _window_kept_through_restart.is_set()


def signal_runtime_stop(kernel32=None):

    selected = kernel32 or _kernel32()

    _configure_kernel32(selected)

    if selected is None:
        return False

    signalled = False

    for name in STOP_EVENT_NAMES:

        handle = selected.OpenEventW(
            EVENT_MODIFY_STATE,
            False,
            name,
        )

        if not handle:
            continue

        try:
            if selected.SetEvent(handle):
                signalled = True
        finally:
            selected.CloseHandle(handle)

    return signalled


def signal_window_reload(kernel32=None):

    # The native window process (app/desktop_window.py) creates and
    # listens on this same named event - OpenEventW only succeeds once
    # that process is actually running and has created it, so signalling
    # before any window ever opened is a harmless no-op, not an error.
    selected = kernel32 or _kernel32()

    _configure_kernel32(selected)

    if selected is None:
        return False

    handle = selected.OpenEventW(
        EVENT_MODIFY_STATE,
        False,
        WINDOW_RELOAD_EVENT,
    )

    if not handle:
        return False

    try:
        return bool(selected.SetEvent(handle))
    finally:
        selected.CloseHandle(handle)


def runtime_is_running(kernel32=None):

    selected = kernel32 or _kernel32()

    _configure_kernel32(selected)

    if selected is None:
        return False

    for name in INSTANCE_MUTEX_NAMES:

        handle = selected.CreateMutexW(
            None,
            False,
            name,
        )

        if not handle:
            return False

        try:
            if selected.GetLastError() == ERROR_ALREADY_EXISTS:
                return True
        finally:
            selected.CloseHandle(handle)

    return False


def pythonw_executable():

    executable = Path(sys.executable).resolve()

    if executable.name.casefold() == "pythonw.exe":
        return executable

    candidate = executable.with_name("pythonw.exe")

    if candidate.is_file():
        return candidate

    return executable


def running_frozen(argv0=None, frozen=None):
    # Confirmed live (2026-09-16) with a compiled diagnostic build:
    # Nuitka standalone does NOT set sys.frozen, and sys.executable
    # points at a generic "python.exe" stub Nuitka drops in the dist
    # folder - it is named "python.exe" in a frozen build too, so it
    # cannot tell frozen apart from dev mode either. sys.argv[0] is
    # the value that actually differs: a real ".py" entry point in dev
    # mode, the compiled ".exe" itself once frozen.
    if frozen if frozen is not None else getattr(sys, "frozen", False):
        return True

    return Path(argv0 or sys.argv[0]).suffix.casefold() == ".exe"


def frozen_background_executable(argv0=None, exists=None):
    # Package.wxs installs background.exe directly in APPFOLDER, with
    # tray_app.exe one level down in its own TRAYAPPFOLDER subfolder -
    # see packaging/wix/Package.wxs. That makes the runtime's exe the
    # tray exe's own parent directory, not a sibling. When the running
    # process is already background.exe (restart helper), use that path.
    launched = Path(argv0 or sys.argv[0]).resolve()
    is_file = exists or (lambda path: path.is_file())

    if launched.name.casefold() == "background.exe":
        return launched if is_file(launched) else None

    candidate = launched.parent.parent / "background.exe"
    return candidate if is_file(candidate) else None


def launch_runtime():

    creationflags = 0

    if os.name == "nt":
        creationflags = (
            CREATE_NEW_PROCESS_GROUP
            | DETACHED_PROCESS
        )

    if running_frozen():
        frozen_background = frozen_background_executable()

        if frozen_background is not None:
            return subprocess.Popen(
                [str(frozen_background)],
                cwd=str(frozen_background.parent),
                close_fds=True,
                creationflags=creationflags,
            )

    return subprocess.Popen(
        [
            str(pythonw_executable()),
            str(BACKGROUND_SCRIPT),
        ],
        cwd=str(PROJECT_ROOT),
        close_fds=True,
        creationflags=creationflags,
    )


RESTART_HELPER_TIMEOUT_SECONDS = 40.0

# After StreamGaffer has said it stopped, the process must really end. On
# the test PC (8 October 2026) an old copy logged "stopped" and then stayed
# alive for minutes holding ports 8765 and 8766, so a restart could never
# take over and the page sat on "restarting". Something left running in the
# background kept Python from exiting. This ends the process for certain.
EXIT_WATCHDOG_SECONDS = 8.0


def current_executable_path():
    """The path of the running program as Windows reports it (for a compiled
    program sys.executable is not always that)."""

    try:
        buffer = ctypes.create_unicode_buffer(1024)
        ctypes.windll.kernel32.GetModuleFileNameW(None, buffer, 1024)

        if buffer.value:
            return buffer.value
    except Exception:
        pass

    return sys.executable


def hard_exit(code=0):
    """Ends this process at once. TerminateProcess skips the shutdown work
    that os._exit (ExitProcess) still does, which is what can hang."""

    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        kernel32.TerminateProcess(kernel32.GetCurrentProcess(), int(code))
    except Exception:
        pass

    os._exit(int(code))


EXIT_KILL_SECONDS = 20.0
HANG_DUMP_SECONDS = 12.0
_exit_safety_net_armed = False


def arm_exit_safety_net(
    log_directory=None,
    kill_seconds=EXIT_KILL_SECONDS,
    dump_seconds=HANG_DUMP_SECONDS,
    pid=None,
    image=None,
    popen=None,
    dumper=None,
):
    """Called when StreamGaffer starts shutting down. Two safety nets for a
    process that says "stopped" and then never ends (test PC, 8 October 2026,
    still happening after the in-process watchdog was added):

    - an outside helper that, after a few seconds, force-ends this exact
      process if it is still there (it works even if every thread inside is
      stuck, which an in-process timer cannot do);
    - a dump of what every thread is doing, written to the logs folder if the
      shutdown has not finished by then, so the cause can be read afterwards.

    Safe to call more than once: it arms only the first time."""

    global _exit_safety_net_armed

    if _exit_safety_net_armed:
        return False

    _exit_safety_net_armed = True
    armed = False

    try:
        number = int(pid if pid is not None else os.getpid())
        exe_path = current_executable_path()
        name = image or Path(exe_path).name

        if re.fullmatch(r"[A-Za-z0-9._-]+", name or ""):
            seconds = max(int(kill_seconds), 1)
            process_name = name[:-4] if name.lower().endswith(".exe") else name
            # PowerShell, not cmd: its quoting survives the way Python hands
            # arguments over. Only ends the process if that PID is still this
            # program (a reused PID is left alone).
            report = (
                str(Path(log_directory) / "exit-kill-helper.txt")
                if log_directory is not None
                else None
            )
            quoted_report = (
                "'" + report.replace("'", "''") + "'" if report else None
            )
            note = (
                f"Add-Content -LiteralPath {quoted_report} -Value "
                f"(\"[$(Get-Date -Format s)] pid {number} still there after "
                f"{seconds} s: $($p.ProcessName); \" + $outcome)"
                if quoted_report
                else "$null"
            )
            command = (
                f"Start-Sleep -Seconds {seconds}; "
                f"$p = Get-Process -Id {number} -ErrorAction SilentlyContinue; "
                "$outcome = 'not found, nothing to do'; "
                f"if ($p) {{ if ($p.ProcessName -eq '{process_name}') "
                f"{{ Stop-Process -Id {number} -Force; $outcome = 'ended it' }} "
                "else { $outcome = 'name did not match, left alone' } "
                f"{note} }}"
            )
            flags = 0

            if os.name == "nt":
                # No DETACHED_PROCESS: PowerShell started without a console
                # exits straight away without running its command (checked
                # 8 October 2026). A hidden console window is what works.
                flags = (
                    CREATE_NEW_PROCESS_GROUP
                    | 0x08000000  # CREATE_NO_WINDOW
                )

            (popen or subprocess.Popen)(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-WindowStyle",
                    "Hidden",
                    "-Command",
                    command,
                ],
                creationflags=flags,
                close_fds=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            armed = True
    except Exception:
        pass

    try:
        if log_directory is not None:
            import faulthandler

            Path(log_directory).mkdir(parents=True, exist_ok=True)
            handle = open(
                Path(log_directory) / "exit-hang-threads.txt",
                "a",
                encoding="utf-8",
            )
            handle.write(
                "\n=== shutdown started "
                f"{datetime.now().isoformat(timespec='seconds')}: "
                f"if it is still running after {int(dump_seconds)} seconds, "
                "a list of what every thread is doing follows; "
                "nothing below this line means it finished in time ===\n"
            )
            handle.flush()
            # Kept open on purpose: the dump is written later by a native
            # timer, which works even when Python itself is stuck.
            globals()["_hang_dump_file"] = handle
            (dumper or faulthandler.dump_traceback_later)(
                float(dump_seconds), file=handle
            )
    except Exception:
        pass

    return armed


def start_exit_watchdog(
    seconds=EXIT_WATCHDOG_SECONDS,
    exit_function=None,
    timer_factory=None,
    flush=None,
):
    """Ends this process after a few seconds, however much is still
    running. A normal exit comes first and this never fires."""

    def end_process():
        try:
            if flush is not None:
                flush()
        except Exception:
            pass

        (exit_function or hard_exit)(0)

    timer = (timer_factory or threading.Timer)(float(seconds), end_process)
    timer.daemon = True
    timer.start()

    return timer
RESTART_HELPER_POLL_SECONDS = 0.2


def wait_then_launch(
    is_running,
    launch,
    timeout=RESTART_HELPER_TIMEOUT_SECONDS,
    poll=RESTART_HELPER_POLL_SECONDS,
    sleeper=time.sleep,
    clock=time.monotonic,
):

    deadline = clock() + timeout

    while clock() < deadline and is_running():
        sleeper(poll)

    if is_running():
        # The old instance did not exit in time. Do not launch a
        # second instance on top of it.
        return False

    launch()

    return True


WINDOW_RELOAD_WAIT_SECONDS = 20.0
WINDOW_RELOAD_POLL_SECONDS = 0.25
WINDOW_RELOAD_READINESS_PATH = "/tray/players"


def wait_for_dashboard_ready(
    url=None,
    timeout=WINDOW_RELOAD_WAIT_SECONDS,
    poll=WINDOW_RELOAD_POLL_SECONDS,
    opener=None,
    sleeper=time.sleep,
    clock=time.monotonic,
):
    """True once the replacement runtime actually answers requests.

    Uses the same cheap status endpoint app/desktop_window.py's own
    readiness probe does (not the full dashboard page, which renders
    slowly right after sign-in) - deliberately not imported from there,
    to keep this foundational module from depending on the window
    process's own module.
    """

    import urllib.error
    import urllib.request

    fetch = opener or urllib.request.urlopen
    target = (
        str(url or dashboard_url()).rstrip("/")
        + WINDOW_RELOAD_READINESS_PATH
    )
    deadline = clock() + float(timeout)

    while clock() < deadline:

        try:
            fetch(target, timeout=5.0)
            return True
        except urllib.error.HTTPError:
            # Any HTTP status, even an error, proves the server answered.
            return True
        except (urllib.error.URLError, TimeoutError, OSError):
            sleeper(poll)

    return False


def wait_then_reload_window(
    is_running,
    launch,
    reload_signal=None,
    ready=None,
    timeout=RESTART_HELPER_TIMEOUT_SECONDS,
    poll=RESTART_HELPER_POLL_SECONDS,
    sleeper=time.sleep,
    clock=time.monotonic,
):
    """wait_then_launch(), then tell any still-open window to reload.

    spawn_restart_helper() (below) is only ever used for the two restart
    paths that deliberately leave an existing window open (the
    dashboard's own Restart button and a phone-triggered restart - see
    keep_window_through_restart() above) - tray Stop/Restart/Exit close
    the window directly and never go through this helper at all. So
    reaching this point always means "reload if a window happens to be
    open"; there's no need to know whether one actually is - signalling
    the named event is a harmless no-op when no window process exists
    to have created it.
    """

    launched = wait_then_launch(
        is_running,
        launch,
        timeout=timeout,
        poll=poll,
        sleeper=sleeper,
        clock=clock,
    )

    if not launched:
        return False

    confirm_ready = ready or wait_for_dashboard_ready
    signal = reload_signal or signal_window_reload

    if confirm_ready(sleeper=sleeper, clock=clock):
        signal()

    return True


def spawn_restart_helper(
    popen=None,
    frozen=None,
    argv0=None,
    exists=None,
):

    # Runs the wait-then-relaunch sequence (wait_then_launch, above)
    # in an independent process rather than inline. A request handler
    # inside Orion's own runtime cannot safely do this itself: it
    # lives on a daemon thread that is killed the instant the process
    # it's waiting to exit actually exits, before it would ever reach
    # the "launch the replacement" step.
    # Packaged MSI builds have no first-party .py files, so the helper
    # is background.exe --restart-wait rather than pythonw + script.
    creationflags = 0
    launcher = popen or subprocess.Popen

    if os.name == "nt":
        creationflags = (
            CREATE_NEW_PROCESS_GROUP
            | DETACHED_PROCESS
        )

    if running_frozen(argv0=argv0, frozen=frozen):
        frozen_background = frozen_background_executable(
            argv0=argv0,
            exists=exists,
        )

        if frozen_background is None:
            raise FileNotFoundError(
                "StreamGaffer could not find background.exe to restart."
            )

        return launcher(
            [str(frozen_background), "--restart-wait"],
            cwd=str(frozen_background.parent),
            close_fds=True,
            creationflags=creationflags,
        )

    return launcher(
        [
            str(pythonw_executable()),
            str(RESTART_HELPER_SCRIPT),
        ],
        cwd=str(PROJECT_ROOT),
        close_fds=True,
        creationflags=creationflags,
    )


class OrionLifecycleController:

    def __init__(
        self,
        running=None,
        launcher=None,
        stop_request=None,
        opener=None,
        sleeper=None,
        monotonic=None,
        timeout=15.0,
    ):

        self.running = running or runtime_is_running
        self.launcher = launcher or launch_runtime
        self.stop_request = (
            stop_request or signal_runtime_stop
        )
        self.opener = opener or webbrowser.open
        self.sleeper = sleeper or time.sleep
        self.monotonic = monotonic or time.monotonic
        self.timeout = float(timeout)

    def status(self):

        return "running" if self.running() else "stopped"

    def _wait_for(self, expected):

        deadline = self.monotonic() + self.timeout

        while self.monotonic() < deadline:
            if bool(self.running()) is expected:
                return True
            self.sleeper(0.1)

        return bool(self.running()) is expected

    def start(self):

        if self.running():
            return {
                "ok": True,
                "status": "running",
                "message": "StreamGaffer is already running.",
            }

        try:
            self.launcher()
        except OSError as error:
            return {
                "ok": False,
                "status": "stopped",
                "message": f"StreamGaffer could not start: {error}",
            }

        ready = self._wait_for(True)

        return {
            "ok": ready,
            "status": "running" if ready else "stopped",
            "message": (
                "StreamGaffer started."
                if ready
                else "StreamGaffer did not start within the expected time."
            ),
        }

    def stop(self):

        if not self.running():
            return {
                "ok": True,
                "status": "stopped",
                "message": "StreamGaffer is already stopped.",
            }

        if not self.stop_request():
            return {
                "ok": False,
                "status": "running",
                "message": "StreamGaffer did not accept the safe stop request.",
            }

        stopped = self._wait_for(False)

        return {
            "ok": stopped,
            "status": "stopped" if stopped else "running",
            "message": (
                "StreamGaffer stopped safely."
                if stopped
                else "StreamGaffer is still finishing its current recovery work."
            ),
        }

    def restart(self):

        stopped = self.stop()

        if not stopped["ok"]:
            return stopped

        return self.start()

    def open_dashboard(self):

        started = self.start()

        if not started["ok"]:
            return started

        opened = bool(self.opener(dashboard_url()))

        return {
            "ok": opened,
            "status": "running",
            "message": (
                "StreamGaffer opened."
                if opened
                else "StreamGaffer is running, but the browser could not be opened."
            ),
        }

    def restart_and_open_dashboard(self):

        # Pressed from the tray itself - unlike a restart triggered
        # from inside the dashboard or the phone (see
        # keep_window_through_restart() above), there is no window
        # open yet to keep open here, so a tray-initiated restart
        # opens a fresh one once the runtime is confirmed back.
        restarted = self.restart()

        if not restarted["ok"]:
            return restarted

        opened = bool(self.opener(dashboard_url()))

        return {
            "ok": opened,
            "status": "running",
            "message": (
                "StreamGaffer restarted."
                if opened
                else "StreamGaffer restarted, but the window could not be opened."
            ),
        }


class StartupRegistration:

    def __init__(self, registry=None):

        if registry is None and os.name == "nt":
            import winreg
            registry = winreg

        self.registry = registry

    @staticmethod
    def command():

        if running_frozen():
            return f'"{Path(sys.argv[0]).resolve()}"'

        return f'wscript.exe //B //Nologo "{TRAY_LAUNCHER}"'

    @staticmethod
    def legacy_command():

        return (
            'powershell.exe -NoProfile -WindowStyle Hidden '
            '-ExecutionPolicy Bypass -File '
            f'"{TRAY_SCRIPT}"'
        )

    def current_value(self):

        if self.registry is None:
            return ""

        try:
            with self.registry.OpenKey(
                self.registry.HKEY_CURRENT_USER,
                STARTUP_KEY,
            ) as key:
                value, _ = self.registry.QueryValueEx(
                    key,
                    STARTUP_VALUE,
                )
        except (FileNotFoundError, OSError):
            return ""

        return str(value).strip()

    def owned_commands(self):

        commands = {self.command()}
        if not running_frozen():
            commands.add(self.legacy_command())
        return commands

    def owns_current_value(self):

        value = self.current_value()
        return bool(value) and value in self.owned_commands()

    def enabled(self):

        return self.owns_current_value()

    def set_enabled(self, enabled):

        if self.registry is None:
            return False

        current = self.current_value()
        if current and not self.owns_current_value():
            # Keep the source-install cinema launcher (same Run value
            # name) instead of pointing it at a packaged tray exe.
            return False

        with self.registry.CreateKey(
            self.registry.HKEY_CURRENT_USER,
            STARTUP_KEY,
        ) as key:
            if enabled:
                self.registry.SetValueEx(
                    key,
                    STARTUP_VALUE,
                    0,
                    self.registry.REG_SZ,
                    self.command(),
                )
            else:
                try:
                    self.registry.DeleteValue(
                        key,
                        STARTUP_VALUE,
                    )
                except FileNotFoundError:
                    pass

        return self.enabled() is bool(enabled)
