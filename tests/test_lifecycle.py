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
    spawn_restart_helper,
    wait_then_launch,
)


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

    def CreateEventW(self, *_):
        return 11

    def ResetEvent(self, handle):
        self.reset.append(handle)
        return True

    def WaitForSingleObject(self, handle, timeout):
        return 0 if self.signalled else 258

    def OpenEventW(self, *_):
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
