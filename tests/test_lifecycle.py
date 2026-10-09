import sys
from pathlib import Path

from app.lifecycle import (
    OrionLifecycleController,
    RuntimeStopSignal,
    StartupRegistration,
    frozen_background_executable,
    running_frozen,
    runtime_is_running,
    signal_runtime_stop,
    signal_window_reload,
    spawn_restart_helper,
    wait_for_dashboard_ready,
    wait_then_launch,
    wait_then_reload_window,
)
from app.product_identity import WINDOW_RELOAD_EVENT


print("=" * 60)
print("ORION LIFECYCLE TEST")
print("=" * 60)
print()


class Kernel:

    def __init__(self, already_exists=False):
        self.already_exists = already_exists
        self.closed = []
        self.signalled = []
        self.reset = []
        self.opened = []

    def CreateEventW(self, *_):
        return 11

    def ResetEvent(self, handle):
        self.reset.append(handle)
        return True

    def WaitForSingleObject(self, handle, timeout):
        return 0 if self.signalled else 258

    def OpenEventW(self, _access, _inherit, name):
        self.opened.append(name)
        return 11

    def SetEvent(self, handle):
        self.signalled.append(handle)
        return True

    def CreateMutexW(self, *_):
        return 12

    def GetLastError(self):
        return 183 if self.already_exists else 0

    def CloseHandle(self, handle):
        self.closed.append(handle)
        return True


kernel = Kernel(already_exists=True)
signal = RuntimeStopSignal(kernel32=kernel)
assert signal.requested() is False
assert signal_runtime_stop(kernel32=kernel) is True
assert signal.requested() is True
signal.close()
assert kernel.reset == [11, 11]
assert kernel.closed == [11, 11, 11, 11]
assert runtime_is_running(kernel32=kernel) is True
assert kernel.closed[-1] == 12

print("✓ Runtime stop requests use a cooperative Windows signal")

reload_kernel = Kernel()
assert signal_window_reload(kernel32=reload_kernel) is True
assert reload_kernel.opened == [WINDOW_RELOAD_EVENT]
assert reload_kernel.signalled == [11]
assert reload_kernel.closed == [11]

print(
    "✓ A window reload request opens and signals the same named event "
    "the window process itself listens on"
)


class NoWindowKernel(Kernel):
    """No window process is running, so nothing ever created this
    event - OpenEventW fails the way the real Windows API does."""

    def OpenEventW(self, *args):
        super().OpenEventW(*args)
        return 0


no_window_kernel = NoWindowKernel()
assert signal_window_reload(kernel32=no_window_kernel) is False
assert no_window_kernel.signalled == []

print(
    "✓ Signalling a reload when no window is open is a harmless no-op, "
    "not an error"
)


class RecordingOpener:

    def __init__(self, fail_times=0):
        self.calls = 0
        self.fail_times = fail_times

    def __call__(self, url, timeout=None):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise OSError("connection refused")
        return True


flaky_opener = RecordingOpener(fail_times=2)
assert wait_for_dashboard_ready(
    "http://127.0.0.1:8765",
    timeout=5,
    opener=flaky_opener,
    sleeper=lambda _delay: None,
) is True
assert flaky_opener.calls == 3

never_opener = RecordingOpener(fail_times=float("inf"))
assert wait_for_dashboard_ready(
    "http://127.0.0.1:8765",
    timeout=0.05,
    opener=never_opener,
    sleeper=lambda _delay: None,
) is False

print(
    "✓ The replacement runtime is only considered ready once it "
    "genuinely answers, and a server that never comes up is reported "
    "honestly rather than hanging forever"
)


class RuntimeState:

    def __init__(self):
        self.running = False
        self.launches = 0
        self.stops = 0
        self.opened = []

    def launch(self):
        self.launches += 1
        self.running = True

    def stop(self):
        self.stops += 1
        self.running = False
        return True


state = RuntimeState()
controller = OrionLifecycleController(
    running=lambda: state.running,
    launcher=state.launch,
    stop_request=state.stop,
    opener=lambda url: state.opened.append(url) or True,
    sleeper=lambda _: None,
)

assert controller.start()["ok"] is True
assert state.launches == 1
assert controller.start()["message"] == "StreamGaffer is already running."
assert state.launches == 1
assert controller.restart()["ok"] is True
assert state.stops == 1
assert state.launches == 2
assert controller.open_dashboard()["ok"] is True
assert state.opened == ["http://127.0.0.1:8765"]
assert controller.stop()["ok"] is True
assert state.running is False

print("✓ Start, open, restart and safe stop are coordinated externally")

# The tray's own Start/Restart action - unlike a restart from inside
# the dashboard or the phone, there's no window open yet to keep open,
# so this always opens a fresh one once the runtime is confirmed back.
assert controller.open_dashboard()["ok"] is True
state.opened.clear()

assert controller.restart_and_open_dashboard()["ok"] is True
assert state.stops == 3
assert state.launches == 4
assert state.opened == ["http://127.0.0.1:8765"]

print(
    "✓ The tray's own restart action opens the window once the "
    "runtime is confirmed back, the same as Start from stopped"
)


class CountedRunning:

    def __init__(self, stop_after):
        self.calls = 0
        self.stop_after = stop_after

    def __call__(self):
        self.calls += 1
        return self.calls <= self.stop_after


launches = []
launched_once = wait_then_launch(
    CountedRunning(stop_after=3),
    lambda: launches.append(True),
    timeout=5,
    poll=0,
    sleeper=lambda _: None,
)

assert launched_once is True
assert launches == [True]

print(
    "✓ The restart helper launches a replacement once the old "
    "instance actually exits"
)

never_launched = []
gave_up = wait_then_launch(
    lambda: True,
    lambda: never_launched.append(True),
    timeout=0.05,
    poll=0,
    sleeper=lambda _: None,
)

assert gave_up is False
assert never_launched == []

print(
    "✓ The restart helper refuses to launch a second instance if the "
    "old one never exits"
)

reloaded = []
ready_result = wait_then_reload_window(
    CountedRunning(stop_after=2),
    lambda: None,
    reload_signal=lambda: reloaded.append(True),
    ready=lambda **_kw: True,
    timeout=5,
    poll=0,
    sleeper=lambda _delay: None,
)
assert ready_result is True
assert reloaded == [True]

print(
    "✓ Once the replacement is confirmed ready, any open window is "
    "told to reload"
)

not_reloaded = []
not_ready_result = wait_then_reload_window(
    CountedRunning(stop_after=2),
    lambda: None,
    reload_signal=lambda: not_reloaded.append(True),
    ready=lambda **_kw: False,
    timeout=5,
    poll=0,
    sleeper=lambda _delay: None,
)
assert not_ready_result is True
assert not_reloaded == []

print(
    "✓ A replacement that never actually answers is never told to "
    "reload a window onto a dead page"
)

never_launched_reload = []
gave_up_reload = wait_then_reload_window(
    lambda: True,
    lambda: None,
    reload_signal=lambda: never_launched_reload.append(True),
    ready=lambda **_kw: True,
    timeout=0.05,
    poll=0,
    sleeper=lambda _delay: None,
)
assert gave_up_reload is False
assert never_launched_reload == []

print(
    "✓ If the old instance never actually exits, no replacement is "
    "launched and no reload is attempted"
)


class RegistryKey:

    def __init__(self, registry):
        self.registry = registry

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class Registry:

    HKEY_CURRENT_USER = object()
    REG_SZ = 1

    def __init__(self):
        self.values = {}

    def OpenKey(self, *_):
        if not self.values:
            raise FileNotFoundError
        return RegistryKey(self)

    def CreateKey(self, *_):
        return RegistryKey(self)

    def QueryValueEx(self, key, name):
        if name not in self.values:
            raise FileNotFoundError
        return self.values[name], self.REG_SZ

    def SetValueEx(self, key, name, reserved, value_type, value):
        self.values[name] = value

    def DeleteValue(self, key, name):
        if name not in self.values:
            raise FileNotFoundError
        del self.values[name]


registry = Registry()
startup = StartupRegistration(registry=registry)
assert startup.enabled() is False
assert startup.set_enabled(True) is True
assert startup.enabled() is True
assert "wscript.exe" in registry.values["OrionHomeCinema"]
assert "orion-launch.vbs" in registry.values["OrionHomeCinema"]
assert startup.set_enabled(False) is True
assert startup.enabled() is False

registry.values["OrionHomeCinema"] = startup.legacy_command()
assert startup.enabled() is True
assert startup.set_enabled(True) is True
assert "orion-launch.vbs" in registry.values["OrionHomeCinema"]
assert "powershell.exe" not in registry.values["OrionHomeCinema"]

print("✓ Start-with-Windows registration is explicit and reversible")

# Nuitka standalone does not set sys.frozen; argv[0] is the .exe.
original_argv0 = sys.argv[0]
packed_argv0 = (
    r"C:\Users\tester\AppData\Local\Programs\StreamGaffer"
    r"\tray_app\tray_app.exe"
)
foreign = Registry()
foreign.values["OrionHomeCinema"] = (
    'wscript.exe //B //Nologo "C:\\Projects\\Orion\\scripts\\orion-launch.vbs"'
)
try:
    sys.argv[0] = packed_argv0
    packed = StartupRegistration(registry=foreign)
    original = foreign.values["OrionHomeCinema"]
    assert packed.enabled() is False
    assert packed.set_enabled(True) is False
    assert foreign.values["OrionHomeCinema"] == original
    assert packed.set_enabled(False) is False
    assert foreign.values["OrionHomeCinema"] == original
finally:
    sys.argv[0] = original_argv0

print("✓ A packaged tray does not overwrite an existing cinema startup command")

empty = Registry()
try:
    sys.argv[0] = packed_argv0
    packed_empty = StartupRegistration(registry=empty)
    assert packed_empty.enabled() is False
    assert packed_empty.set_enabled(True) is True
    assert packed_empty.enabled() is True
    assert empty.values["OrionHomeCinema"] == packed_empty.command()
    assert "tray_app.exe" in empty.values["OrionHomeCinema"]
    assert packed_empty.set_enabled(False) is True
    assert packed_empty.enabled() is False
    assert "OrionHomeCinema" not in empty.values
finally:
    sys.argv[0] = original_argv0

print("✓ A packaged tray can create and remove its own Start with Windows entry")

tray_script = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "orion-tray.ps1"
).read_text(encoding="utf-8-sig")
assert "Update-OrionPlayerMenu" in tray_script
assert '"Launch $($player.name)"' in tray_script
assert 'Test-SupportedPlayerInstalled' not in tray_script
assert "/tray/players/$PlayerId/launch" in tray_script
assert "$script:PlayerLaunchTimeoutSeconds = 180" in tray_script
assert "-TimeoutSec $script:PlayerLaunchTimeoutSeconds" in tray_script
assert "-TimeoutSec 20" not in tray_script
assert 'assets\\orion.ico' in tray_script
assert 'Join-Path $PSScriptRoot "background.exe"' in tray_script
assert 'Join-Path $PSScriptRoot "assets\\orion.ico"' in tray_script
assert "Native window was not found" in tray_script
assert 'orion-launch.vbs' in tray_script
assert '"Segoe UI Variable Text"' in tray_script
assert '"Segoe UI"' in tray_script
assert "$menu.Font = $menuFont" in tray_script
assert "SetProcessDpiAwarenessContext" in tray_script
assert "OrionMenuColors" in tray_script
assert "$menu.ShowCheckMargin = $false" in tray_script
assert "[char]0x2713" in tray_script
assert "CreateRoundRectRgn" in tray_script
assert "$menu.MinimumSize" in tray_script
assert "$menu.DropShadowEnabled = $true" in tray_script
assert "[switch]$OpenDashboard" in tray_script
assert "if ($OpenDashboard)" in tray_script
assert "Open StreamGaffer" in tray_script
assert "Stop StreamGaffer" in tray_script
assert "Exit StreamGaffer" in tray_script
assert "Close-OrionDesktopWindow" in tray_script
assert "FindWindowW" in tray_script
assert "PostMessageW" in tray_script
assert "desktop_window.exe" in tray_script
assert "Local\\OrionHomeCinemaStop" in tray_script
assert "Local\\StreamGafferStop" in tray_script
assert "background.exe" in tray_script
assert "desktop_window\\desktop_window.exe" in tray_script
assert "Get-PackagedTrayCommand" in tray_script
assert "tray_app\\tray_app.exe" in tray_script
assert "Resolve-TrayIcon" in tray_script
assert "ExtractAssociatedIcon" in tray_script
assert "Wait-OrionDashboard" in tray_script
assert "/tray/players" in tray_script
assert 'Join-Path $env:LOCALAPPDATA "Orion\\logs"' in tray_script

print("✓ Tray exposes supported player launch actions")
print("✓ Tray allows the bounded player launch path to finish")

assert running_frozen(argv0="scripts/tray_app.py") is False
assert running_frozen(argv0="background.py") is False
assert running_frozen(argv0="C:/Programs/StreamGaffer/tray_app.exe") is True
assert running_frozen(argv0="scripts/tray_app.py", frozen=True) is True

print("✓ running_frozen() tells a compiled exe apart from a dev interpreter")

frozen_exe = frozen_background_executable(
    argv0="C:/Programs/StreamGaffer/tray_app/tray_app.exe",
    exists=lambda path: str(path).endswith("background.exe"),
)
assert frozen_exe == (
    Path("C:/Programs/StreamGaffer") / "background.exe"
)

missing = frozen_background_executable(
    argv0="C:/env/Scripts/python.exe",
    exists=lambda _path: False,
)
assert missing is None

print(
    "✓ frozen_background_executable() resolves the installed layout "
    "and returns None when it isn't there"
)

from_runtime = frozen_background_executable(
    argv0="C:/Programs/StreamGaffer/background.exe",
    exists=lambda path: str(path).replace("\\", "/").endswith(
        "StreamGaffer/background.exe"
    ),
)
assert from_runtime == Path("C:/Programs/StreamGaffer/background.exe").resolve()

print("✓ frozen_background_executable() keeps background.exe as itself")

captured = {}


def fake_popen(command, **kwargs):

    captured["command"] = command
    captured["kwargs"] = kwargs
    return True


spawn_restart_helper(
    popen=fake_popen,
    frozen=True,
    argv0="C:/Programs/StreamGaffer/background.exe",
    exists=lambda path: str(path).replace("\\", "/").endswith(
        "background.exe"
    ),
)
assert captured["command"][1] == "--restart-wait"
assert captured["command"][0].replace("\\", "/").endswith(
    "StreamGaffer/background.exe"
)

print("✓ Packaged restart helper relaunches background.exe --restart-wait")

background_source = (
    Path(__file__).resolve().parents[1] / "background.py"
).read_text(encoding="utf-8")
assert "--restart-wait" in background_source
assert "prepare_user_data_root" in background_source
assert "migrate_install_folder_user_data" in background_source
assert "os.chdir(USER_DATA_ROOT)" in background_source

print("✓ background.py accepts the packaged restart-wait flag")

# After "stopped" the process must really end, and the instance lock must
# not be handed back early (found on the test PC, 8 October 2026: an old copy
# said stopped, stayed alive holding the ports, and the replacement could
# not start).
from app.lifecycle import (
    EXIT_WATCHDOG_SECONDS,
    RESTART_HELPER_TIMEOUT_SECONDS,
    start_exit_watchdog,
)


class FakeTimer:
    def __init__(self, seconds, function):
        self.seconds = seconds
        self.function = function
        self.daemon = False
        self.started = False

    def start(self):
        self.started = True


exits = []
flushes = []
timer = start_exit_watchdog(
    exit_function=exits.append,
    timer_factory=FakeTimer,
    flush=lambda: flushes.append(True),
)
assert timer.started and timer.daemon is True
assert timer.seconds == EXIT_WATCHDOG_SECONDS and EXIT_WATCHDOG_SECONDS < 15
assert exits == []  # nothing happens until the time is up
timer.function()
assert exits == [0] and flushes == [True]

# a flush that fails must not stop the exit
exits.clear()
broken = start_exit_watchdog(
    exit_function=exits.append,
    timer_factory=FakeTimer,
    flush=lambda: (_ for _ in ()).throw(OSError("log closed")),
)
broken.function()
assert exits == [0]

assert "start_exit_watchdog(" in background_source
assert "release_single_instance(mutex)" not in background_source, (
    "the lock must stay held until the process really ends"
)

# the restart helper waits longer than the watchdog, so it never gives up first
assert RESTART_HELPER_TIMEOUT_SECONDS > EXIT_WATCHDOG_SECONDS + 5

print(
    "✓ After StreamGaffer says stopped, a watchdog ends the process within "
    "seconds and the instance lock is only let go when it really exits, so a "
    "restart can never be left hanging behind a copy that will not quit"
)

# An outside helper force-ends this exact process if shutdown never finishes,
# and a thread dump is written for the logs (found on the test PC, 8 October
# 2026: "stopped" logged, process alive for minutes, in-process timer not enough).
import app.lifecycle as lifecycle_module
from tempfile import TemporaryDirectory

launched = []
dumped = []

lifecycle_module._exit_safety_net_armed = False
with TemporaryDirectory() as log_folder:
    armed = lifecycle_module.arm_exit_safety_net(
        log_folder,
        kill_seconds=20,
        dump_seconds=12,
        pid=4242,
        image="background.exe",
        popen=lambda command, **kwargs: launched.append((command, kwargs)),
        dumper=lambda seconds, file=None: dumped.append((seconds, file)),
    )
    assert armed is True
    command = launched[0][0]
    assert command[0] == "powershell.exe" and command[-2] == "-Command"
    script = command[-1]
    assert "Start-Sleep -Seconds 20" in script and "Get-Process -Id 4242" in script
    assert "ProcessName -eq 'background'" in script and "Stop-Process -Id 4242 -Force" in script
    assert dumped and dumped[0][0] == 12.0
    assert (Path(log_folder) / "exit-hang-threads.txt").is_file()
    # only the first call arms anything
    assert lifecycle_module.arm_exit_safety_net(
        log_folder, popen=lambda *a, **k: launched.append(a), dumper=lambda *a, **k: None
    ) is False
    assert len(launched) == 1
    dumped[0][1].close()

# a strange image name is never put on a command line
lifecycle_module._exit_safety_net_armed = False
launched.clear()
assert lifecycle_module.arm_exit_safety_net(
    None, image="bad name & calc", popen=lambda *a, **k: launched.append(a)
) is False and not launched
lifecycle_module._exit_safety_net_armed = False

assert "arm_exit_safety_net(" in background_source
assert "def stop_requested" in background_source
# The main thread ends the process itself after "stopped" instead of letting
# Python wind down: winding down flushes the log and waits for the log lock, and
# a frozen background thread holding it hung the shutdown for ever (test PC,
# 9 October 2026; the thread dump showed logging acquire <- flush <- background.py).
assert "hard_exit(" in background_source
assert background_source.index("hard_exit(") > background_source.index("background runtime stopped")
# the outside helper reports what it found, next to the logs
launched.clear()
lifecycle_module._exit_safety_net_armed = False
with TemporaryDirectory() as log_folder2:
    lifecycle_module.arm_exit_safety_net(
        log_folder2, pid=77, image="background.exe",
        popen=lambda command, **kwargs: launched.append(command),
        dumper=lambda seconds, file=None: dumped.append((seconds, file)),
    )
    assert "exit-kill-helper.txt" in launched[0][-1] and "ended it" in launched[0][-1]
    dumped[-1][1].close()
lifecycle_module._exit_safety_net_armed = False

print(
    "✓ When shutdown starts, an outside helper is set to force-end this exact "
    "process and a thread dump is written if it has not finished"
)
original_argv0 = sys.argv[0]
sys.frozen = True
try:
    command = StartupRegistration.command()
finally:
    del sys.frozen

assert command == f'"{Path(original_argv0).resolve()}"'
assert "wscript.exe" not in command

print(
    "✓ StartupRegistration.command() points at the compiled exe itself "
    "once frozen"
)

print()
print("✓ Orion lifecycle test passed")
