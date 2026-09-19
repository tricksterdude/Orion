import json
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace

from app.audio.windows_output import WindowsAudioOutputError
from app.system_diagnostics import SystemDiagnostics


print("=" * 60)
print("ORION SYSTEM DIAGNOSTICS TEST")
print("=" * 60)
print()


class FakeProcess:

    def __init__(self, process_id, parent_id, command):

        self.info = {
            "pid": process_id,
            "ppid": parent_id,
            "name": "pythonw.exe",
            "cmdline": command,
        }


class FakeStremio:

    def __init__(self, running=False, ready=False, installed=True):

        self.running = running
        self.ready = ready
        self.executable = SimpleNamespace(
            is_file=lambda: installed
        )

    def is_running(self):

        return self.running

    def status(self):

        return {
            "ready": self.ready,
        }


class FakeDisplay:

    def current_mode(self):

        return SimpleNamespace(
            width=3840,
            height=2160,
            refresh=120,
        )


class FakeAudioOutput:

    def __init__(
        self,
        name="Living room AVR HDMI",
        active=True,
        available=True,
    ):

        self.name = name
        self.active = active
        self.available = available

    def default_endpoint(self):

        if not self.available:

            raise WindowsAudioOutputError(
                "Audio unavailable"
            )

        return SimpleNamespace(
            name=self.name,
            active=self.active,
            form_factor="HDMI/display audio",
        )


class FakeSpatialProcessors:

    def installed(self):

        return [
            {
                "id": "dolby_access",
                "name": "Dolby Access",
            },
            {
                "id": "dts_sound_unbound",
                "name": "DTS Sound Unbound",
            },
        ]


class FakeReceiverManager:

    def __init__(self, result=None):

        self.result = result

    def observe(self):

        return self.result

    def configured(self):

        return None


class FakeTelevisionManager:

    def configured(self):

        return None

    def paired(self):

        return False

    def observe(self):

        return None


class CommandRunner:

    def __init__(self, failures=None):

        self.failures = set(failures or [])
        self.calls = []

    def __call__(self, command, timeout):

        self.calls.append((command, timeout))

        name = "ffprobe" if "-version" in command else "docker"

        return subprocess.CompletedProcess(
            command,
            1 if name in self.failures else 0,
            stdout="available",
            stderr="not available",
        )


class TimeoutRunner:

    def __init__(self, succeeds_after=None):

        self.succeeds_after = succeeds_after
        self.calls = []

    def __call__(self, command, timeout):

        self.calls.append((command, timeout))

        if (
            self.succeeds_after is None
            or len(self.calls) <= self.succeeds_after
        ):

            raise subprocess.TimeoutExpired(command, timeout)

        return subprocess.CompletedProcess(
            command,
            0,
            stdout="available",
            stderr="",
        )


def write_config(root, filename, data):

    config_directory = root / "config"
    config_directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    with (
        config_directory / filename
    ).open("w", encoding="utf-8") as file:

        json.dump(data, file)


def project_root():

    temporary = tempfile.TemporaryDirectory()
    root = Path(temporary.name)

    write_config(
        root,
        "settings.json",
        {"application": "Orion"},
    )
    write_config(
        root,
        "services.json",
        {"services": []},
    )
    write_config(
        root,
        "providers.json",
        {"providers": []},
    )
    media_directory = root / "data" / "profile"
    media_directory.mkdir(parents=True, exist_ok=True)
    (media_directory / "media.json").write_text(
        json.dumps(
            {
                "audio": {
                    "receiver": "Living room AVR",
                }
            }
        ),
        encoding="utf-8",
    )

    return temporary, root


def build_diagnostics(
    root,
    command_runner=None,
    processes=None,
    stremio=None,
    audio_output=None,
    receiver_manager=None,
    clock=None,
    ffprobe_bundle_missing=None,
):

    return SystemDiagnostics(
        project_root=root,
        docker_resolver=lambda: "docker.exe",
        ffprobe_resolver=lambda: "ffprobe.exe",
        ffprobe_bundle_missing=(
            ffprobe_bundle_missing or (lambda: False)
        ),
        display_factory=FakeDisplay,
        audio_output_factory=(
            lambda: audio_output or FakeAudioOutput()
        ),
        spatial_processors_factory=FakeSpatialProcessors,
        receiver_manager=(
            receiver_manager or FakeReceiverManager()
        ),
        television_manager=FakeTelevisionManager(),
        command_runner=command_runner or CommandRunner(),
        process_iter=(
            lambda attributes: processes
            if processes is not None
            else [
                FakeProcess(
                    100,
                    50,
                    ["pythonw.exe", "background.py"],
                ),
                FakeProcess(
                    101,
                    100,
                    ["pythonw.exe", "background.py"],
                ),
            ]
        ),
        stremio_controller=(
            stremio or FakeStremio()
        ),
        clock=clock,
    )


temporary, root = project_root()

try:

    services = [
        {
            "name": "AIOStreams",
            "healthy": True,
        },
        {
            "name": "UsenetStreamer",
            "healthy": True,
        },
    ]

    diagnostics = build_diagnostics(root)
    snapshot = diagnostics.run(
        services=services
    )

    assert snapshot["status"] == "warning"
    assert snapshot["label"] == "Warning"
    assert snapshot["counts"] == {
        "healthy": 9,
        "warning": 1,
        "action_required": 0,
    }
    assert [
        check["id"]
        for check in snapshot["checks"]
    ] == [
        "configuration",
        "docker",
        "ffprobe",
        "display",
        "audio_output",
        "television",
        "output_signal_capability",
        "single_instance",
        "stremio",
        "services",
    ]

    output_check = next(
        check
        for check in snapshot["checks"]
        if check["id"] == "output_signal_capability"
    )
    assert output_check["status"] == "warning"
    assert "cannot independently report" in output_check["summary"]
    assert "HDR/Dolby Vision: unavailable" in output_check["detail"]

    print("✓ Healthy foundations still disclose unavailable signal proof")

    audio_check = next(
        check
        for check in snapshot["checks"]
        if check["id"] == "audio_output"
    )
    assert audio_check["status"] == "healthy"
    assert "Living room AVR HDMI" in audio_check["detail"]
    assert "Dolby Access" in audio_check["detail"]
    assert "DTS Sound Unbound" in audio_check["detail"]

    print("✓ Configured receiver matches Windows audio output")

    unavailable_receiver = build_diagnostics(
        root,
        receiver_manager=FakeReceiverManager(
            {
                "available": False,
                "error": "Receiver status unavailable.",
            }
        ),
    )
    unavailable_snapshot = unavailable_receiver.run(
        services=services
    )
    unavailable_audio = next(
        check
        for check in unavailable_snapshot["checks"]
        if check["id"] == "audio_output"
    )

    assert unavailable_audio["status"] == "warning"
    assert "network status" in unavailable_audio["summary"]

    print("✓ Unavailable configured receiver produces a warning")

    wrong_audio = build_diagnostics(
        root,
        audio_output=FakeAudioOutput(
            name="Television speakers"
        ),
    )
    wrong_audio_snapshot = wrong_audio.run(
        services=services
    )
    wrong_audio_check = next(
        check
        for check in wrong_audio_snapshot["checks"]
        if check["id"] == "audio_output"
    )
    assert wrong_audio_check["status"] == "warning"

    print("✓ Unexpected Windows audio output produces a warning")

    child_process_snapshot = diagnostics.run(
        services=services,
        force=True,
    )

    instance_check = next(
        check
        for check in child_process_snapshot["checks"]
        if check["id"] == "single_instance"
    )

    assert instance_check["status"] == "healthy"

    print("✓ Python launcher child is not counted twice")

    frozen_diagnostics = build_diagnostics(
        root,
        processes=[
            FakeProcess(
                300,
                50,
                [
                    r"C:\Users\young\AppData\Local\Programs\StreamGaffer\background.exe",
                ],
            ),
        ],
    )
    frozen_snapshot = frozen_diagnostics.run(services=services)
    frozen_instance = next(
        check
        for check in frozen_snapshot["checks"]
        if check["id"] == "single_instance"
    )
    assert frozen_instance["status"] == "healthy"

    print("✓ Compiled background.exe counts as the StreamGaffer runtime")

    duplicate_diagnostics = build_diagnostics(
        root,
        processes=[
            FakeProcess(
                100,
                50,
                ["pythonw.exe", "background.py"],
            ),
            FakeProcess(
                200,
                60,
                ["pythonw.exe", "background.py"],
            ),
        ],
    )

    duplicate_snapshot = duplicate_diagnostics.run(
        services=services
    )

    assert duplicate_snapshot["status"] == "action_required"
    assert any(
        check["id"] == "single_instance"
        and check["status"] == "action_required"
        for check in duplicate_snapshot["checks"]
    )

    print("✓ Independent duplicate Orion runtimes are detected")

    failing_runner = CommandRunner(
        failures={"docker", "ffprobe"}
    )
    dependency_diagnostics = build_diagnostics(
        root,
        command_runner=failing_runner,
    )

    dependency_snapshot = dependency_diagnostics.run(
        services=services
    )

    assert dependency_snapshot["counts"][
        "action_required"
    ] == 2

    print("✓ Missing Docker and FFprobe require action")

    damaged_installation = build_diagnostics(
        root,
        ffprobe_bundle_missing=lambda: True,
    )._ffprobe_check()

    assert damaged_installation["status"] == "action_required"
    assert "bundled FFprobe is missing" in damaged_installation["summary"]
    assert "Repair" in damaged_installation["guidance"]

    source_missing = build_diagnostics(
        root,
        command_runner=CommandRunner(failures={"ffprobe"}),
        ffprobe_bundle_missing=lambda: False,
    )._ffprobe_check()

    assert "bundled" not in source_missing["summary"]
    assert "Install FFmpeg" in source_missing["guidance"]

    print("✓ Only a packaged missing bundle is described as damaged")

    retry_runner = TimeoutRunner(succeeds_after=1)
    retry_check = build_diagnostics(
        root,
        command_runner=retry_runner,
    )._ffprobe_check()

    assert retry_check["status"] == "healthy"
    assert [timeout for _, timeout in retry_runner.calls] == [5, 20]

    waiting_runner = TimeoutRunner()
    waiting_check = build_diagnostics(
        root,
        command_runner=waiting_runner,
    )._ffprobe_check()

    assert waiting_check["status"] == "warning"
    assert "still starting" in waiting_check["summary"]
    assert [timeout for _, timeout in waiting_runner.calls] == [5, 20]

    print("✓ Diagnostics alone tolerates first-run antivirus delay")

    offline_snapshot = diagnostics.run(
        services=[
            {"name": "AIOStreams", "healthy": False},
        ],
        force=True,
    )

    service_check = next(
        check
        for check in offline_snapshot["checks"]
        if check["id"] == "services"
    )

    assert service_check["status"] == "warning"
    assert "0 of 1" in service_check["summary"]

    print("✓ Offline configured services produce a warning")

    broken_stremio = build_diagnostics(
        root,
        stremio=FakeStremio(
            running=True,
            ready=False,
        ),
    )

    broken_stremio_snapshot = broken_stremio.run(
        services=services
    )

    assert any(
        check["id"] == "stremio"
        and check["status"] == "action_required"
        for check in broken_stremio_snapshot["checks"]
    )

    print("✓ Stremio opened without detection is identified")

    now = [100.0]
    cache_runner = CommandRunner()
    cached_diagnostics = build_diagnostics(
        root,
        command_runner=cache_runner,
        clock=lambda: now[0],
    )

    first = cached_diagnostics.run(services=services)
    second = cached_diagnostics.run(
        services=[{"name": "Offline", "healthy": False}]
    )

    assert first == second
    assert len(cache_runner.calls) == 2

    cached_diagnostics.run(
        services=services,
        force=True,
    )

    assert len(cache_runner.calls) == 4

    print("✓ Checks are cached briefly and can be refreshed")

    write_config(
        root,
        "services.json",
        {
            "services": [
                {
                    "name": "Invalid service",
                    "container": "invalid",
                    "port": 0,
                    "url": "http://localhost",
                }
            ]
        },
    )

    invalid_config_diagnostics = build_diagnostics(root)
    invalid_config_snapshot = (
        invalid_config_diagnostics.run(
            services=services
        )
    )

    assert any(
        check["id"] == "configuration"
        and check["status"] == "action_required"
        for check in invalid_config_snapshot["checks"]
    )

    print("✓ Invalid configuration structure requires action")

    report_snapshot = dict(snapshot)
    report_snapshot["checks"] = [
        dict(check)
        for check in snapshot["checks"]
    ]
    report_snapshot["checks"][0]["summary"] = (
        "api_key=very-secret-token "
        "https://private.example/stream "
        r"C:\Users\alice\Orion "
        "192.168.1.20:8080 "
        "receiver.local:23"
    )

    report = diagnostics.report(report_snapshot)

    assert "very-secret-token" not in report
    assert "private.example" not in report
    assert "alice" not in report
    assert "192.168.1.20" not in report
    assert "receiver.local" not in report
    assert "[redacted]" in report
    assert "[redacted-address]" in report
    assert report_snapshot["generated_at"] in report
    assert "playback history are excluded" in report
    assert "Living room AVR HDMI" not in report
    assert "active default endpoint" in report
    assert "Dolby Access" in report
    assert "DTS Sound Unbound" in report

    print("✓ Safe report redacts secrets, URLs and account paths")
    print("✓ Safe report redacts bare IP addresses and hostname:port pairs")

finally:

    temporary.cleanup()

print()
print("✓ Orion system diagnostics test passed")
