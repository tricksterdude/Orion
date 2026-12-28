import json
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace

from app.audio.windows_output import WindowsAudioOutputError
from app.receivers.models import ReceiverCapabilities
from app.system_diagnostics import SystemDiagnostics
from app.televisions.models import TelevisionCapabilities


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


class FakePotPlayer:

    def __init__(self, **status):

        self.status_value = status
        self.status_calls = 0

    def status(self):

        self.status_calls += 1
        return self.status_value


class FakeMpv:

    def __init__(self, reachable=False):

        self.reachable = reachable
        self.reachable_calls = 0

    def is_reachable(self):

        self.reachable_calls += 1
        return self.reachable


class FakeConfiguration:

    def __init__(self, providers=None, stremio_external_player=None):

        self.providers = list(providers or [])
        self.stremio_external_player = stremio_external_player

    def read(self, kind):

        if kind == "providers":
            return {
                "providers": list(self.providers),
            }

        if kind == "media":
            playback = {}

            if self.stremio_external_player is not None:
                playback["stremio_external_player"] = (
                    self.stremio_external_player
                )

            return {"playback": playback}

        raise AssertionError(f"Unexpected configuration kind: {kind!r}")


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

    def __init__(self, result=None, adapter=None):

        self.result = result
        self.adapter = adapter

    def observe(self):

        return self.result

    def configured(self):

        return self.adapter


class SignalTelevision:

    def __init__(self, **capabilities):

        self.CAPABILITIES = TelevisionCapabilities(**capabilities)


class SignalReceiver:

    def __init__(self, **capabilities):

        self.CAPABILITIES = ReceiverCapabilities(**capabilities)


class FakeTelevisionManager:

    def __init__(self, adapter=None, error=None):

        self.adapter = adapter
        self.error = error

    def configured(self):

        if self.error is not None:

            raise self.error

        return self.adapter

    def paired(self):

        # A configured television is paired and answering, so only the
        # signal-reporting row is under test.
        return self.adapter is not None

    def observe(self):

        if self.adapter is None:

            return None

        return {"available": True, "model": "LG C3", "power": "on"}


class FakeSpatialAudioTools:

    def __init__(self, available=False):

        self.available_value = available

    def available(self):

        return self.available_value


class FakeSpatialAudioController:

    def __init__(self, mode="guided", tools_available=False):

        self.mode_value = mode
        self.tools = FakeSpatialAudioTools(tools_available)

    def mode(self):

        return self.mode_value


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
    mpv=None,
    mpc_be=None,
    potplayer=None,
    configuration=None,
    audio_output=None,
    receiver_manager=None,
    television_manager=None,
    spatial_audio_controller=None,
    clock=None,
    ffprobe_bundle_missing=None,
    player_connection_sources=(),
    player_port_fixes=(),
    mobile_connection_problem=None,
):

    # player_connection_sources defaults to none at all, never the
    # real MPC-HC/MPC-BE on whichever PC runs this test - found
    # 2026-10-03 when Richard's own PC really did have MPC-HC's port
    # reserved by Windows and every "healthy" assertion here failed.
    return SystemDiagnostics(
        project_root=root,
        player_connection_sources=player_connection_sources,
        player_port_fixes=player_port_fixes,
        mobile_connection_problem=(
            mobile_connection_problem or (lambda: None)
        ),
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
        television_manager=(
            television_manager or FakeTelevisionManager()
        ),
        spatial_audio_controller=(
            spatial_audio_controller or FakeSpatialAudioController()
        ),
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
        mpv_controller=(
            mpv or FakeMpv()
        ),
        mpc_be_controller=(
            mpc_be or FakeMpv()
        ),
        potplayer_controller=(
            potplayer or FakePotPlayer(ready=False)
        ),
        configuration=(
            configuration or FakeConfiguration()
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

    # Rule 0: no configured television or receiver can report the incoming
    # signal, so there is no verification row and the headline is plain
    # Healthy.
    assert snapshot["status"] == "healthy"
    assert snapshot["label"] == "Healthy"
    assert snapshot["counts"] == {
        "healthy": 9,
        "warning": 0,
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
        "single_instance",
        "stremio",
        "services",
    ]

    plain_report = diagnostics.report(snapshot).casefold()

    for phrase in (
        "signal reporting",
        "verification",
        "independent output",
        "proof",
        "unavailable",
        "cannot report",
    ):
        assert phrase not in plain_report, phrase

    print("✓ With no signal-capable device Diagnostics is plain Healthy")

    def signal_check(manager_diagnostics):

        result = manager_diagnostics.run(services=services)
        matches = [
            check
            for check in result["checks"]
            if check["id"] == "output_signal_capability"
        ]

        return result, (matches[0] if matches else None)

    # Adapters that exist but only report their own state (like today's LG
    # and Denon/Marantz) are not signal-capable either.
    state_only_result, state_only_check = signal_check(
        build_diagnostics(
            root,
            receiver_manager=FakeReceiverManager(
                adapter=SignalReceiver(sound_mode=True, control=True)
            ),
            television_manager=FakeTelevisionManager(
                adapter=SignalTelevision(
                    power_state=True,
                    picture_mode=True,
                )
            ),
        )
    )

    assert state_only_check is None
    assert state_only_result["status"] == "healthy"

    full_result, full_check = signal_check(
        build_diagnostics(
            root,
            receiver_manager=FakeReceiverManager(
                adapter=SignalReceiver(signal_format=True)
            ),
            television_manager=FakeTelevisionManager(
                adapter=SignalTelevision(
                    signal_resolution=True,
                    signal_refresh_rate=True,
                    signal_dynamic_range=True,
                )
            ),
        )
    )

    assert full_check["status"] == "healthy"
    assert full_check["name"] == "Signal reporting"
    assert "television and receiver can report" in full_check["summary"]
    assert full_check["detail"] == (
        "Television: resolution · refresh rate · HDR/Dolby Vision · "
        "Receiver: audio format"
    )
    assert full_result["status"] == "healthy"
    assert full_result["counts"]["healthy"] == 10

    partial_result, partial_check = signal_check(
        build_diagnostics(
            root,
            television_manager=FakeTelevisionManager(
                adapter=SignalTelevision(signal_resolution=True)
            ),
        )
    )

    # Only what the device CAN report is described; the missing audio side
    # is not mentioned and does not lower the result.
    assert partial_check["status"] == "healthy"
    assert partial_check["summary"] == (
        "Your television can report the picture signal it receives."
    )
    assert partial_check["detail"] == "Television: resolution"
    assert "unavailable" not in str(partial_check).casefold()
    assert "audio" not in str(partial_check).casefold()
    assert partial_result["status"] == "healthy"

    audio_result, audio_only_check = signal_check(
        build_diagnostics(
            root,
            receiver_manager=FakeReceiverManager(
                adapter=SignalReceiver(signal_format=True)
            ),
        )
    )

    assert audio_only_check["status"] == "healthy"
    assert audio_only_check["summary"] == (
        "Your receiver can report the audio format it receives."
    )
    assert audio_only_check["detail"] == "Receiver: audio format"

    report_with_signal = build_diagnostics(
        root,
        television_manager=FakeTelevisionManager(
            adapter=SignalTelevision(signal_resolution=True)
        ),
    )
    signal_snapshot = report_with_signal.run(services=services)
    assert "Signal reporting" in report_with_signal.report(signal_snapshot)

    # A configuration that cannot be read safely is a real problem, so it
    # remains an actionable warning.
    broken_result, broken_check = signal_check(
        build_diagnostics(
            root,
            television_manager=FakeTelevisionManager(
                error=RuntimeError("boom")
            ),
        )
    )

    assert broken_check["status"] == "warning"
    assert "could not safely read" in broken_check["summary"]
    assert broken_result["status"] == "warning"

    print("✓ A capable device is described; a broken setup still warns")

    def spatial_audio_check(manager_diagnostics):

        result = manager_diagnostics.run(services=services)
        matches = [
            check
            for check in result["checks"]
            if check["id"] == "spatial_audio_tools"
        ]

        return result, (matches[0] if matches else None)

    guided_result, guided_check = spatial_audio_check(
        build_diagnostics(
            root,
            spatial_audio_controller=FakeSpatialAudioController(
                mode="guided",
                tools_available=False,
            ),
        )
    )

    # Guided mode needs neither tool, so this check does not apply and
    # adds no row at all - not even a healthy one.
    assert guided_check is None
    assert guided_result["status"] == "healthy"

    automatic_ready_result, automatic_ready_check = spatial_audio_check(
        build_diagnostics(
            root,
            spatial_audio_controller=FakeSpatialAudioController(
                mode="automatic",
                tools_available=True,
            ),
        )
    )

    assert automatic_ready_check["status"] == "healthy"
    assert automatic_ready_result["status"] == "healthy"

    automatic_missing_result, automatic_missing_check = (
        spatial_audio_check(
            build_diagnostics(
                root,
                spatial_audio_controller=FakeSpatialAudioController(
                    mode="automatic",
                    tools_available=False,
                ),
            )
        )
    )

    assert automatic_missing_check["status"] == "warning"
    assert "not installed" in automatic_missing_check["summary"]
    assert "Guided" in automatic_missing_check["guidance"]
    assert automatic_missing_result["status"] == "warning"

    print(
        "✓ Automatic spatial-audio switching gets a Diagnostics row only "
        "when it is actually enabled"
    )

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
    # PC plugged into the TV, TV passing the sound to the receiver (ARC/eARC):
    # Windows' default output is the TV's (test PC, 9 October 2026). Say what to
    # do instead of just calling it a mismatch.
    tv_audio = build_diagnostics(
        root,
        audio_output=FakeAudioOutput(
            name="LG TV SSCR2 (NVIDIA High Definition Audio)"
        ),
    )
    tv_audio_check = next(
        check
        for check in tv_audio.run(services=services)["checks"]
        if check["id"] == "audio_output"
    )
    assert tv_audio_check["status"] == "warning"
    assert "TV output" in tv_audio_check["summary"]
    assert "ARC or eARC" in tv_audio_check["guidance"]
    assert "LG TV SSCR2 (NVIDIA High Definition Audio)" in tv_audio_check["guidance"]

    print("✓ A TV output gets a plain explanation of what to enter")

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

    empty_snapshot = diagnostics.run(
        services=[],
        force=True,
    )
    empty_check = next(
        check
        for check in empty_snapshot["checks"]
        if check["id"] == "services"
    )

    assert empty_check["status"] == "healthy"
    assert empty_check["summary"] == (
        "Nothing is being monitored."
    )
    assert "warning" != empty_check["status"]
    assert "action_required" != empty_check["status"]

    print("✓ An empty service list is not reported as a failure")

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

    broken_stremio_check = next(
        check
        for check in broken_stremio_snapshot["checks"]
        if check["id"] == "stremio"
    )

    assert broken_stremio_check["status"] == "action_required"
    assert "turn on External" in broken_stremio_check["guidance"]

    print("✓ Stremio opened without detection is identified")

    stremio_mpv_configured_but_stopped = build_diagnostics(
        root,
        stremio=FakeStremio(
            running=True,
            ready=False,
        ),
        mpv=FakeMpv(reachable=False),
        configuration=FakeConfiguration(providers=["mpv"]),
    )

    stremio_mpv_stopped_snapshot = (
        stremio_mpv_configured_but_stopped.run(services=services)
    )

    stremio_mpv_stopped_check = next(
        check
        for check in stremio_mpv_stopped_snapshot["checks"]
        if check["id"] == "stremio"
    )

    assert stremio_mpv_stopped_check["status"] == "warning"
    assert "isn't currently running" in (
        stremio_mpv_stopped_check["summary"]
    )
    assert "turn on External" not in (
        stremio_mpv_stopped_check["guidance"]
    )

    print(
        "✓ mpv configured but not currently running gets a distinct "
        "message from mpv never being set up at all"
    )

    stremio_via_mpv = build_diagnostics(
        root,
        stremio=FakeStremio(
            running=True,
            ready=False,
        ),
        mpv=FakeMpv(reachable=True),
        configuration=FakeConfiguration(providers=["mpv"]),
    )

    stremio_via_mpv_snapshot = stremio_via_mpv.run(
        services=services
    )

    stremio_via_mpv_check = next(
        check
        for check in stremio_via_mpv_snapshot["checks"]
        if check["id"] == "stremio"
    )

    assert stremio_via_mpv_check["status"] == "healthy"
    assert "mpv" in stremio_via_mpv_check["summary"]

    print(
        "✓ Stremio open with mpv detecting its playback is not "
        "reported as needing action"
    )

    # Found live 2026-10-02: this check used to hardcode mpv directly,
    # so configuring MPC-BE as Stremio's external player in Setup
    # still produced a false "mpv isn't running" action-required
    # warning here forever, even when MPC-BE was genuinely running and
    # reachable. These two tests mirror the mpv ones directly above,
    # but with MPC-BE configured.
    stremio_mpc_be_configured_but_stopped = build_diagnostics(
        root,
        stremio=FakeStremio(
            running=True,
            ready=False,
        ),
        mpc_be=FakeMpv(reachable=False),
        configuration=FakeConfiguration(
            providers=["MPC-BE"],
            stremio_external_player="mpc-be",
        ),
    )

    stremio_mpc_be_stopped_snapshot = (
        stremio_mpc_be_configured_but_stopped.run(services=services)
    )

    stremio_mpc_be_stopped_check = next(
        check
        for check in stremio_mpc_be_stopped_snapshot["checks"]
        if check["id"] == "stremio"
    )

    assert stremio_mpc_be_stopped_check["status"] == "warning"
    assert "MPC-BE isn't currently running" in (
        stremio_mpc_be_stopped_check["summary"]
    )
    assert "mpv" not in stremio_mpc_be_stopped_check["summary"]

    print(
        "✓ Configuring MPC-BE as Stremio's external player checks "
        "MPC-BE's own reachability, with MPC-BE named in the "
        "message - not a stale mpv-specific warning"
    )

    stremio_via_mpc_be = build_diagnostics(
        root,
        stremio=FakeStremio(
            running=True,
            ready=False,
        ),
        mpc_be=FakeMpv(reachable=True),
        configuration=FakeConfiguration(
            providers=["MPC-BE"],
            stremio_external_player="mpc-be",
        ),
    )

    stremio_via_mpc_be_snapshot = stremio_via_mpc_be.run(
        services=services
    )

    stremio_via_mpc_be_check = next(
        check
        for check in stremio_via_mpc_be_snapshot["checks"]
        if check["id"] == "stremio"
    )

    assert stremio_via_mpc_be_check["status"] == "healthy"
    assert "MPC-BE" in stremio_via_mpc_be_check["summary"]
    assert "mpv" not in stremio_via_mpc_be_check["summary"]

    print(
        "✓ Stremio open with MPC-BE detecting its playback is "
        "reported healthy, naming MPC-BE, not mpv"
    )

    disabled_potplayer = FakePotPlayer(ready=True)
    disabled_potplayer_snapshot = build_diagnostics(
        root,
        potplayer=disabled_potplayer,
    ).run(services=services)

    assert disabled_potplayer.status_calls == 0
    assert not any(
        check["id"] == "potplayer"
        for check in disabled_potplayer_snapshot["checks"]
    )

    print("✓ PotPlayer diagnostics stay hidden when not selected")

    ready_potplayer = FakePotPlayer(
        ready=True,
        message="PotPlayer getter-only monitoring is ready.",
    )
    ready_potplayer_snapshot = build_diagnostics(
        root,
        potplayer=ready_potplayer,
        configuration=FakeConfiguration(["PotPlayer"]),
    ).run(services=services)
    ready_potplayer_check = next(
        check
        for check in ready_potplayer_snapshot["checks"]
        if check["id"] == "potplayer"
    )

    assert ready_potplayer.status_calls == 1
    assert ready_potplayer_check["status"] == "healthy"
    assert ready_potplayer_check["summary"] == (
        "PotPlayer getter-only playback monitoring is ready."
    )

    unavailable_potplayer = FakePotPlayer(
        ready=False,
        message=(
            "This PotPlayer build has not been verified "
            "for safe monitoring."
        ),
    )
    unavailable_potplayer_snapshot = build_diagnostics(
        root,
        potplayer=unavailable_potplayer,
        configuration=FakeConfiguration(["PotPlayer"]),
    ).run(services=services)
    unavailable_potplayer_check = next(
        check
        for check in unavailable_potplayer_snapshot["checks"]
        if check["id"] == "potplayer"
    )

    assert unavailable_potplayer.status_calls == 1
    assert (
        unavailable_potplayer_check["status"]
        == "action_required"
    )
    assert (
        unavailable_potplayer_check["summary"]
        == "This PotPlayer build has not been verified for safe monitoring."
    )
    assert unavailable_potplayer_snapshot["status"] == "action_required"

    print("✓ Selected PotPlayer readiness is surfaced fail-closed")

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

    peek_now = [100.0]
    peek_runner = CommandRunner()
    peek_diagnostics = build_diagnostics(
        root,
        command_runner=peek_runner,
        clock=lambda: peek_now[0],
    )

    assert peek_diagnostics.cached_snapshot() is None

    peek_snapshot = peek_diagnostics.run(services=services)
    calls_after_run = len(peek_runner.calls)

    assert peek_diagnostics.cached_snapshot() == peek_snapshot
    assert len(peek_runner.calls) == calls_after_run

    peek_now[0] += peek_diagnostics.CACHE_SECONDS + 1

    assert peek_diagnostics.cached_snapshot() is None
    assert len(peek_runner.calls) == calls_after_run

    print("✓ A cached snapshot can be read without triggering a fresh run")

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

    # ---- Windows reserving a player's (or StreamGaffer's) port --------

    class ConnectionPlayer:

        def __init__(self, installed=True, problem=None, explode=False):
            self.installed = installed
            self.problem = problem
            self.explode = explode

        def is_installed(self):
            if self.explode:
                raise RuntimeError("private local failure")
            return self.installed

        def port_problem(self):
            return self.problem

    def connection_check(sources=(), mobile=None, fixes=()):
        snapshot = build_diagnostics(
            root,
            player_connection_sources=sources,
            player_port_fixes=fixes,
            mobile_connection_problem=(lambda: mobile),
        ).run(services=services, force=True)

        return next(
            (
                check
                for check in snapshot["checks"]
                if check["id"] == "connections"
            ),
            None,
        )

    assert connection_check() is None
    assert connection_check(
        sources=(
            ("MPC-HC", ConnectionPlayer()),
            ("MPC-BE", ConnectionPlayer()),
        )
    ) is None

    print(
        "✓ With every connection working there is no connections row "
        "at all - nothing for a user to read or worry about"
    )

    HC_MESSAGE = (
        "Windows has taken over the connection MPC-HC uses to tell "
        "StreamGaffer what is playing (port 13579)."
    )
    BE_MESSAGE = (
        "Windows has taken over the connection MPC-BE uses to tell "
        "StreamGaffer what is playing (port 13580)."
    )

    blocked = connection_check(
        sources=(
            (
                "MPC-HC",
                ConnectionPlayer(problem={"message": HC_MESSAGE}),
            ),
            ("MPC-BE", ConnectionPlayer()),
        )
    )

    assert blocked["status"] == "action_required"
    assert blocked["name"] == "Player and phone connections"
    assert blocked["summary"] == HC_MESSAGE
    assert "close and reopen that player" in blocked["guidance"]

    print(
        "✓ A player whose port Windows has reserved gets its own "
        "plain-English row saying so - Richard's real case 2026-10-03, "
        "where MPC-HC silently stopped being detected after a reboot"
    )

    both = connection_check(
        sources=(
            (
                "MPC-HC",
                ConnectionPlayer(problem={"message": HC_MESSAGE}),
            ),
            (
                "MPC-BE",
                ConnectionPlayer(problem={"message": BE_MESSAGE}),
            ),
        )
    )

    assert both["summary"] == f"{HC_MESSAGE} {BE_MESSAGE}"

    print("✓ Two blocked players are both named in the one row")

    assert connection_check(
        sources=(
            (
                "MPC-HC",
                ConnectionPlayer(
                    installed=False, problem={"message": HC_MESSAGE}
                ),
            ),
        )
    ) is None

    print(
        "✓ A player that is not installed is never reported, even if "
        "Windows has reserved the port it would have used"
    )

    MOBILE_MESSAGE = (
        "Windows has taken over the connection the phone apps use to "
        "reach StreamGaffer securely (port 8766)."
    )

    phone = connection_check(mobile=MOBILE_MESSAGE)

    assert phone["status"] == "action_required"
    assert phone["summary"] == MOBILE_MESSAGE

    print(
        "✓ StreamGaffer's own phone connection being blocked is "
        "reported the same way"
    )

    assert connection_check(
        sources=(("MPC-HC", ConnectionPlayer(explode=True)),)
    ) is None

    class AddressPlayer:
        """Kodi/VLC shape: no is_installed(), only whether an
        address has been saved."""

        def __init__(self, configured, problem):
            self.configured = configured
            self.problem = problem

        def is_configured(self):
            return self.configured

        def port_problem(self):
            return self.problem

    KODI_MESSAGE = "Windows has taken over the connection Kodi uses."

    kodi_blocked = connection_check(
        sources=(
            ("Kodi", AddressPlayer(True, {"message": KODI_MESSAGE})),
        )
    )

    assert kodi_blocked["summary"] == KODI_MESSAGE
    assert connection_check(
        sources=(
            ("Kodi", AddressPlayer(False, {"message": KODI_MESSAGE})),
        )
    ) is None

    print(
        "✓ Kodi and VLC are covered too, and only once an address "
        "for them has actually been saved"
    )

    print(
        "✓ A player check that fails outright is skipped, never "
        "turned into a false alarm"
    )

    # ---- One-click fix buttons on the connections row ----------------

    class FakeFix:

        def __init__(self, plan, installed=True):
            self.player_id = "mpc-hc"
            self.name = "MPC-HC"
            self.controller = ConnectionPlayer(installed=installed)
            self._plan = plan
            self.fixed = 0

        def plan(self):
            return self._plan

        def fix(self):
            self.fixed += 1
            return {"ok": True, "message": "Fixed."}

    reserved_fix = FakeFix(
        {"kind": "reserved", "can_fix": True, "message": HC_MESSAGE}
    )
    fixable = connection_check(
        sources=(
            (
                "MPC-HC",
                ConnectionPlayer(problem={"message": HC_MESSAGE}),
            ),
        ),
        fixes=(reserved_fix,),
    )

    assert fixable["summary"] == HC_MESSAGE
    assert fixable["fixes"] == [
        {"player_id": "mpc-hc", "name": "MPC-HC"}
    ]
    assert "Press the Fix button" in fixable["guidance"]
    assert blocked["fixes"] == []

    print(
        "✓ A blocked player StreamGaffer can repair gets a Fix button "
        "and is not described twice"
    )

    MISMATCH = "MPC-HC and StreamGaffer are set to different numbers."
    mismatch = connection_check(
        fixes=(
            FakeFix(
                {"kind": "mismatch", "can_fix": True, "message": MISMATCH}
            ),
        )
    )

    assert mismatch["summary"] == MISMATCH
    assert len(mismatch["fixes"]) == 1

    print(
        "✓ A player set to a different number from StreamGaffer is "
        "reported and fixable - what Richard's PC was really left in"
    )

    unfixable = connection_check(
        fixes=(
            FakeFix(
                {"kind": "mismatch", "can_fix": False, "message": MISMATCH}
            ),
        )
    )

    assert unfixable["fixes"] == []
    assert "close and reopen that player" in unfixable["guidance"]
    assert connection_check(fixes=(FakeFix(None),)) is None
    assert connection_check(
        fixes=(
            FakeFix(
                {"kind": "mismatch", "can_fix": True, "message": MISMATCH},
                installed=False,
            ),
        )
    ) is None

    print(
        "✓ No button when StreamGaffer cannot do it itself, and no "
        "row for a healthy or missing player"
    )

    runner = build_diagnostics(root, player_port_fixes=(reserved_fix,))
    runner.run(services=services, force=True)

    assert runner.cached_snapshot() is not None
    assert runner.fix_player_connection("mpc-hc")["ok"] is True
    assert reserved_fix.fixed == 1
    assert runner.cached_snapshot() is None
    assert runner.fix_player_connection("vlc")["ok"] is False
    assert reserved_fix.fixed == 1

    print(
        "✓ Pressing Fix runs that player's repair and throws away the "
        "old results; an unknown player is refused"
    )

    # ---- Connection protection row -----------------------------------

    class FakeProtection:

        def __init__(self, unprotected=(), protected=(), at_risk=False,
                     pending=False):
            self._status = {
                "unprotected": [{"name": n} for n in unprotected],
                "protected": [{"name": n} for n in protected],
                "at_risk": at_risk,
                "pending": pending,
            }
            self.protect_calls = 0

        def status(self):
            return self._status

        def protect(self):
            self.protect_calls += 1
            return {"ok": True, "message": "Protected."}

    def protection_check(protection):
        diagnostics = SystemDiagnostics.__new__(SystemDiagnostics)
        diagnostics.port_protection = protection

        return diagnostics._protection_check()

    assert protection_check(None) is None
    assert protection_check(FakeProtection()) is None
    assert not any(
        check["id"] == "connection_protection"
        for check in build_diagnostics(root).run(
            services=services, force=True
        )["checks"]
    )

    done = protection_check(FakeProtection(protected=("StreamGaffer",)))

    assert done["status"] == "healthy"
    assert "protect" not in done

    optional = protection_check(
        FakeProtection(unprotected=("StreamGaffer", "MPC-HC"))
    )

    assert optional["status"] == "healthy"
    assert optional["protect"] is True
    assert optional["summary"] == (
        "Optional. Not yet protected: StreamGaffer and MPC-HC."
    )

    exposed = protection_check(
        FakeProtection(
            unprotected=("StreamGaffer",), at_risk=True, pending=True
        )
    )

    assert exposed["status"] == "warning"
    assert "Docker or WSL" in exposed["summary"]
    assert "next time StreamGaffer starts" in exposed["summary"]
    assert exposed["restart"] is True
    assert exposed["protect"] is False
    assert "Press Restart StreamGaffer" in exposed["guidance"]
    assert optional["restart"] is False

    print(
        "✓ Protection is a warning only on a PC where Windows really "
        "takes connections, optional elsewhere, and absent in tests"
    )

    protector = build_diagnostics(root)
    protector.port_protection = FakeProtection(unprotected=("MPC-HC",))
    protector.run(services=services, force=True)

    assert protector.protect_connections()["ok"] is True
    assert protector.port_protection.protect_calls == 1
    assert protector.cached_snapshot() is None

    protector.port_protection = None

    assert protector.protect_connections()["ok"] is False

    print("✓ Pressing Protect runs it and throws away the old results")

    # ---- Nuvio not yet seen to report playback ----------------------

    class FakeNuvio:

        def __init__(
            self, installed=True, confirmed=True, version="1.1.27"
        ):
            self._status = {
                "installed": installed,
                "telemetry_confirmed": confirmed,
                "version": version,
            }

        def status(self):
            return self._status

    def nuvio_check(controller):
        diagnostics = SystemDiagnostics.__new__(SystemDiagnostics)
        diagnostics.nuvio_controller = controller

        return diagnostics._nuvio_version_check()

    assert nuvio_check(None) is None
    assert nuvio_check(FakeNuvio()) is None
    assert nuvio_check(FakeNuvio(installed=False, confirmed=False)) is None
    assert not any(
        check["id"] == "nuvio_version"
        for check in build_diagnostics(root).run(
            services=services, force=True
        )["checks"]
    )

    unconfirmed = nuvio_check(FakeNuvio(confirmed=False, version="1.1.28"))

    assert unconfirmed["status"] == "warning"
    assert "nuvio 1.1.28" in unconfirmed["summary"].casefold()
    assert "has not seen playback signals" in unconfirmed["summary"]
    assert "Detection stays on" in unconfirmed["summary"]
    assert "Nuvio itself still works normally" in unconfirmed["summary"]
    assert "update streamgaffer" in unconfirmed["guidance"].casefold()

    unreadable = nuvio_check(FakeNuvio(confirmed=False, version=None))

    assert unreadable["status"] == "warning"
    assert "could not read which version" in unreadable["summary"]

    # The safe report must still say which version, or it is no use
    # for getting that version checked.
    assert "1.1.28" in SystemDiagnostics._redact(unconfirmed["summary"])

    print(
        "✓ A Nuvio version not seen to report playback yet gets a plain "
        "on-screen note instead of detection silently stopping - what "
        "happened on Richard's PC on 2026-10-03"
    )

finally:

    temporary.cleanup()

print()
print("✓ Orion system diagnostics test passed")
