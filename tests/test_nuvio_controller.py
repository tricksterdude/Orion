from pathlib import Path
from tempfile import TemporaryDirectory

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

print()
print("✓ Nuvio controller test passed")
