import json
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from app import nuvio_controller as nuvio_controller_module
from app.nuvio_controller import (
    NuvioController,
    WindowsWindowActivator,
)


print("=" * 60)
print("NUVIO CONTROLLER TEST")
print("=" * 60)
print()


class Process:

    def __init__(self, name=None, executable=None, process_id=None):
        self.info = {
            "name": name,
            "exe": executable,
            "pid": process_id,
        }


class Activator:

    def __init__(self):

        self.calls = []

    def activate(self, **options):

        self.calls.append(options)
        return True


class WindowInventory:

    handles = (101, 303, 202)
    process_ids = {101: 11, 303: 42, 202: 42}
    titles = {
        101: "Nuvio playback notes.txt - Notepad",
        303: "",
        202: "Nuvio",
    }

    def EnumWindows(self, callback, parameter):
        for handle in self.handles:
            callback(handle, parameter)

    @staticmethod
    def IsWindowVisible(handle):
        return True

    def GetWindowThreadProcessId(self, handle, process_id):
        if process_id is not None:
            process_id._obj.value = self.process_ids[handle]
        return self.process_ids[handle]

    def GetWindowTextLengthW(self, handle):
        return len(self.titles[handle])

    def GetWindowTextW(self, handle, buffer, size):
        buffer.value = self.titles[handle]
        return len(buffer.value)


window_activator = WindowsWindowActivator()
window_api = (
    WindowInventory(),
    None,
    lambda callback: callback,
)
assert window_activator._find_window(
    window_api,
    {42},
    "Nuvio",
) == 202

print("✓ Main player window is preferred over an untitled helper")

WindowInventory.process_ids[202] = 77
assert window_activator._find_window(
    window_api,
    {42},
    "Nuvio",
) == 202

print("✓ Exact player title survives a launcher process handover")
print("✓ Foreground activation cannot select a similarly named document")

safe_trace = NuvioController._safe_telemetry_trace(
    "Debug: (NativePlayerControls) attach requested "
    "url=https://media.invalid/private?signed=secret "
    "authorization=Bearer-secret headers={Cookie=private}"
)
assert "media.invalid" not in safe_trace
assert "Bearer-secret" not in safe_trace
assert "Cookie=private" not in safe_trace
assert "<url>" in safe_trace
assert "headers=<redacted>" in safe_trace
assert NuvioController._safe_telemetry_trace(
    "Unrelated application output"
) is None

print("✓ Nuvio lifecycle diagnostics redact stream secrets")


with TemporaryDirectory() as directory:
    root = Path(directory)
    executable = root / "Nuvio" / "Nuvio.exe"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"nuvio")
    configuration = executable.parent / "app" / "nuvio.cfg"
    configuration.parent.mkdir()
    configuration.write_text(
        "java-options=-Djpackage.app-version=1.1.23\n",
        encoding="utf-8",
    )
    launched = []
    activator = Activator()

    controller = NuvioController(
        executable=executable,
        process_iter=lambda fields: [],
        process_launcher=lambda command, **options: launched.append(
            (command, options)
        ),
        window_activator=activator,
    )

    status = controller.status()
    assert status["state"] == "stopped"
    assert status["installed"] is True
    assert status["can_launch"] is True
    assert status["version"] == "1.1.23"
    # Detection is attempted with every installed version: this one has
    # never been seen to report playback yet, so it is not confirmed.
    assert status["playback_detection"] is True
    assert status["telemetry_confirmed"] is False

    result = controller.launch()
    assert result["ok"] is True
    assert launched[0][0] == [str(executable)]
    assert launched[0][1]["cwd"] == str(executable.parent)
    assert launched[0][1]["stdout"] is not None
    assert launched[0][1]["stderr"] is not None
    assert result["foregrounded"] is True
    assert activator.calls

    print("✓ Installed Nuvio is detected and launched safely")

    running = NuvioController(
        executable=executable,
        process_iter=lambda fields: [
            Process(name="Nuvio.exe", process_id=42),
            Process(
                name="javaw.exe",
                executable=str(
                    executable.parent
                    / "runtime"
                    / "bin"
                    / "javaw.exe"
                ),
                process_id=77,
            ),
        ],
        process_launcher=lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("A second Nuvio process was launched")
        ),
        window_activator=activator,
    )

    status = running.status()
    assert status["state"] == "running"
    assert status["can_launch"] is False
    result = running.launch()
    assert result["ok"] is True
    assert result["foregrounded"] is True
    assert 42 in activator.calls[-1]["process_ids"]
    assert 77 in activator.calls[-1]["process_ids"]
    assert callable(
        activator.calls[-1]["process_id_supplier"]
    )

    print("✓ Existing Nuvio sessions are not duplicated")

    configuration.write_text(
        "java-options=-Djpackage.app-version=1.1.25\n",
        encoding="utf-8",
    )
    # A Nuvio update keeps detection on: StreamGaffer tries the new
    # version and says so on screen until it has seen it report
    # playback. This replaces the old silent switch-off for an
    # unlisted version - Richard's PC updating to Nuvio 0.1.27-alpha
    # on 2026-10-03 is what that was about.
    configuration.write_text(
        "java-options=-Djpackage.app-version=1.1.25\n",
        encoding="utf-8",
    )
    updated = NuvioController(
        executable=executable,
        process_iter=lambda fields: [],
    )
    assert updated.status()["version"] == "1.1.25"
    assert updated.status()["playback_detection"] is True
    assert updated.status()["telemetry_confirmed"] is False

    configuration.write_text(
        "java-options=-Djpackage.app-version=1.1.27\n",
        encoding="utf-8",
    )
    newer = NuvioController(
        executable=executable,
        process_iter=lambda fields: [],
    )
    assert newer.status()["version"] == "1.1.27"
    assert newer.status()["playback_detection"] is True
    assert newer.status()["telemetry_confirmed"] is False

    configuration.write_text(
        "java-options=-Djpackage.app-version=9.9.9\n",
        encoding="utf-8",
    )
    invented = NuvioController(
        executable=executable,
        process_iter=lambda fields: [],
    )
    assert invented.status()["playback_detection"] is True
    assert invented.status()["telemetry_confirmed"] is False

    print("✓ A Nuvio update keeps detection on until it has been seen to work")

    missing = NuvioController(
        executable=root / "missing" / "Nuvio.exe",
        process_iter=lambda fields: [],
    )
    assert missing.status()["state"] == "unavailable"
    assert missing.launch()["ok"] is False

    print("✓ Missing Nuvio installations fail closed")

    environment = {
        "ProgramFiles": str(root / "Program Files"),
        "LOCALAPPDATA": str(root / "Local"),
    }
    candidates = NuvioController.candidate_paths(environment)
    assert candidates[0] == (
        root / "Program Files" / "Nuvio" / "Nuvio.exe"
    )
    assert candidates[1] == (
        root / "Local" / "Programs" / "Nuvio" / "Nuvio.exe"
    )

    print("✓ Machine-wide and per-user installs are supported")

with TemporaryDirectory() as directory:
    root = Path(directory)
    executable = root / "Nuvio" / "Nuvio.exe"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"nuvio")
    configuration = executable.parent / "app" / "nuvio.cfg"
    configuration.parent.mkdir()
    configuration.write_text(
        "java-options=-Djpackage.app-version=9.9.9\n",
        encoding="utf-8",
    )

    # --- the first playback StreamGaffer sees confirms the version,
    # on this PC, without a list in the code (the user's "I should not
    # need a list in the code" request). ---

    class Output:
        def __init__(self, lines):
            self.lines = list(lines)

        def __iter__(self):
            return iter(self.lines)

        def close(self):
            pass

    class FakeLauncher:
        pid = 42

        def __init__(self, lines):
            self.stdout = Output(lines)

    class FakeTelemetry:
        """Keeps the test off the real global telemetry singleton."""

        def consume(self, line):
            pass

        def process_stopped(self):
            pass

    lines = [
        "(NativePlayerControls) attach requested",
        "(NativePlayerControls) updateControls title=Example pos=1",
    ]
    launcher = FakeLauncher(lines)
    activator = Activator()
    confirmed_path = root / "data" / "nuvio_telemetry_confirmed.json"
    confirmed = NuvioController(
        executable=executable,
        process_iter=lambda fields: [],
        process_launcher=lambda command, **options: launcher,
        window_activator=activator,
        telemetry=FakeTelemetry(),
        confirmed_versions_path=confirmed_path,
    )
    assert confirmed.status()["telemetry_confirmed"] is False

    confirmed.launch()
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if confirmed.status()["telemetry_confirmed"]:
            break
        time.sleep(0.05)

    assert confirmed.status()["telemetry_confirmed"] is True

    # The saved note lands a moment after the in-memory confirmation -
    # wait for it so the restart check below sees the real file.
    saved_deadline = time.monotonic() + 5.0
    while time.monotonic() < saved_deadline:
        if confirmed_path.is_file():
            break
        time.sleep(0.05)

    # It is remembered on this PC, so a restart of StreamGaffer keeps
    # knowing: a brand-new controller instance loads the saved file.
    restarted = NuvioController(
        executable=executable,
        process_iter=lambda fields: [],
        window_activator=activator,
        confirmed_versions_path=confirmed_path,
    )
    assert restarted.status()["telemetry_confirmed"] is True
    assert json.loads(
        confirmed_path.read_text(encoding="utf-8")
    )["versions"] == ["9.9.9"]

    # Without a saved path nothing is written to disk - the note still
    # works in memory for this session, but no file appears anywhere.
    data_files = sorted(
        path.name for path in (root / "data").iterdir()
    )
    ephemeral = NuvioController(
        executable=executable,
        process_iter=lambda fields: [],
        process_launcher=lambda command, **options: FakeLauncher(lines),
        window_activator=activator,
        telemetry=FakeTelemetry(),
    )
    ephemeral.launch()
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if ephemeral.status()["telemetry_confirmed"]:
            break
        time.sleep(0.05)
    assert ephemeral.status()["telemetry_confirmed"] is True
    assert sorted(
        path.name for path in (root / "data").iterdir()
    ) == data_files
    assert json.loads(
        confirmed_path.read_text(encoding="utf-8")
    )["versions"] == ["9.9.9"]

    print(
        "✓ The first playback StreamGaffer sees confirms the Nuvio "
        "version on this PC, and restarts remember it"
    )


class FakeProcess:

    def __init__(self, pid):
        self.pid = pid
        self._exited = False

    def poll(self):
        return None if not self._exited else 0


with TemporaryDirectory() as directory:
    root = Path(directory)
    executable = root / "Nuvio" / "Nuvio.exe"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"nuvio")

    fake_clock = [1000.0]
    original_monotonic = nuvio_controller_module.time.monotonic
    nuvio_controller_module.time.monotonic = lambda: fake_clock[0]

    try:
        spawned = []
        activator = Activator()
        controller = NuvioController(
            executable=executable,
            # is_running()'s own scan sees nothing, simulating the real
            # detection gap right after a fresh launch - the settle
            # guard, not the process scan, is what has to catch this.
            process_iter=lambda fields: [],
            process_launcher=lambda *a, **k: spawned.append(
                FakeProcess(pid=4242)
            ) or spawned[-1],
            window_activator=activator,
        )

        first = controller.launch()
        assert first["ok"] is True
        assert len(spawned) == 1

        second = controller.launch()
        assert second["ok"] is True
        assert len(spawned) == 1
        assert "still starting up" in second["message"]
        assert 4242 in activator.calls[-1]["process_ids"]

        print(
            "✓ A second launch while the first is still settling "
            "activates the process we just spawned instead of "
            "launching a duplicate"
        )

        fake_clock[0] += NuvioController.LAUNCH_SETTLE_SECONDS + 1

        third = controller.launch()
        assert third["ok"] is True
        assert len(spawned) == 2

        print(
            "✓ Once the settle window passes, a genuinely stopped "
            "Nuvio can be launched again normally"
        )

        fake_clock[0] = 1000.0
        spawned.clear()
        exited_controller = NuvioController(
            executable=executable,
            process_iter=lambda fields: [],
            process_launcher=lambda *a, **k: spawned.append(
                FakeProcess(pid=99)
            ) or spawned[-1],
            window_activator=Activator(),
        )
        exited_controller.launch()
        spawned[-1]._exited = True

        again = exited_controller.launch()
        assert len(spawned) == 2

        print(
            "✓ A process that already exited on its own doesn't block "
            "a real relaunch, even within the settle window"
        )
    finally:
        nuvio_controller_module.time.monotonic = original_monotonic


hang_forever = threading.Event()


class HangingActivator(WindowsWindowActivator):

    def _bring_forward(self, api, handle, show_command=None):
        hang_forever.wait()
        return True

    def _find_window(self, api, process_ids, title_hint):
        return 1


started = time.monotonic()
result = HangingActivator().activate(
    process_ids={1},
    title_hint="Nuvio",
    timeout=1.0,
)
elapsed = time.monotonic() - started
hang_forever.set()

assert result is False
assert elapsed < 5.0, (
    "activate() blocked on a hung window far past its own timeout "
    f"({elapsed:.1f}s for a 1.0s budget)"
)

print(
    "✓ A window that never responds to activation cannot block "
    "activate() past a bounded time, confirmed with a genuinely "
    "hanging Win32 call rather than a fast, well-behaved fake"
)

# --- close(): WM_CLOSE, not a process kill - needed so MPC-HC (and
# any other app with its own save-on-exit routine) gets a real chance
# to save state, confirmed live 2026-10-01 that a hard kill or MPC-HC's
# own Stop command both lose/reset its saved resume position. ---


class NoWindowFound(WindowsWindowActivator):

    def _find_window(self, api, process_ids, title_hint):
        return None


no_window_close_calls = []


class RequestCloseTracker(WindowsWindowActivator):

    def _find_window(self, api, process_ids, title_hint):
        return 999

    @staticmethod
    def _request_close(api, handle, timeout):
        no_window_close_calls.append((handle, timeout))
        return True


assert NoWindowFound().close(
    process_ids={1}, title_hint="MPC-HC"
) is False

print(
    "✓ close() returns False plainly when no matching window is "
    "found, never guessing at a handle"
)

assert RequestCloseTracker().close(
    process_ids={1}, title_hint="MPC-HC", timeout=5.0
) is True
assert no_window_close_calls == [(999, 5.0)]

print(
    "✓ close() finds the real window the same way activate() does, "
    "then sends it the close request with the given timeout"
)


class FailingRequestClose(WindowsWindowActivator):

    def _find_window(self, api, process_ids, title_hint):
        return 999

    @staticmethod
    def _request_close(api, handle, timeout):
        return False


assert FailingRequestClose().close(
    process_ids={1}, title_hint="MPC-HC"
) is False

print(
    "✓ close() reports a window that never actually closed as a "
    "plain failure, not a false success"
)

print()
print("✓ Nuvio controller test passed")
