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
    assert status["playback_detection"] is True
    assert {
        "1.1.22",
        "1.1.23",
        "1.1.24",
        "1.1.25",
        "1.1.26",
        "1.1.27",
        "1.1.28",
        "1.1.29",
        "1.1.30",
        "1.1.31",
        "1.1.32",
        "1.1.33",
    }.issubset(NuvioController.SUPPORTED_TELEMETRY_VERSIONS)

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
    tested_update = NuvioController(
        executable=executable,
        process_iter=lambda fields: [],
    )
    assert tested_update.status()["version"] == "1.1.25"
    assert tested_update.status()["playback_detection"] is True

    # Nuvio 0.1.27-alpha, the version Richard's PC updated to on
    # 2026-10-03 - before this it read as untested and detection was
    # silently off.
    configuration.write_text(
        "java-options=-Djpackage.app-version=1.1.27\n",
        encoding="utf-8",
    )
    latest = NuvioController(
        executable=executable,
        process_iter=lambda fields: [],
    )
    assert latest.status()["version"] == "1.1.27"
    assert latest.status()["playback_detection"] is True

    configuration.write_text(
        "java-options=-Djpackage.app-version=9.9.9\n",
        encoding="utf-8",
    )
    untested = NuvioController(
        executable=executable,
        process_iter=lambda fields: [],
    )
    assert untested.status()["playback_detection"] is False

    print("✓ Untested Nuvio versions keep playback detection disabled")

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
