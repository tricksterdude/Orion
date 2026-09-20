import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from app.cinema_checkup import CinemaCheckup, CinemaCheckupError


print("=" * 60)
print("CINEMA CHECKUP TEST")
print("=" * 60)
print()


PROFILE = {
    "version": 1,
    "media": {
        "display": {
            "name": "Cinema display",
            "resolution": "3840x2160",
            "desktop_refresh_rate": 120,
            "hdr": True,
        },
        "audio": {
            "receiver": "Living room AVR",
            "preferred_format": "Automatic",
            "receiver_adapter": "denon_marantz",
            "receiver_host": "192.168.1.50",
            "spatial_control": "automatic",
        },
        "playback": {
            "player": "Stremio",
            "restore_desktop_after_playback": True,
        },
    },
    "services": [
        {
            "name": "AIOStreams",
            "container": "aiostreams",
            "port": 3500,
            "url": "http://localhost:3500",
        }
    ],
    "providers": ["AIOStreams"],
}


class FakeDiagnostics:

    def __init__(self):

        self.calls = []

    def run(self, services=None, force=False):

        self.calls.append(
            {
                "services": services,
                "force": force,
            }
        )

        identifiers = (
            "configuration",
            "docker",
            "ffprobe",
            "display",
            "audio_output",
            "single_instance",
            "stremio",
            "services",
        )

        return {
            "checks": [
                {
                    "id": identifier,
                    "name": identifier.replace("_", " ").title(),
                    "status": "healthy",
                    "label": "Healthy",
                    "summary": "The check passed.",
                    "guidance": "No action is required.",
                    "detail": None,
                }
                for identifier in identifiers
            ]
        }


class FakeProfile:

    def __init__(self):

        self.is_completed = True
        self.profile = json.loads(json.dumps(PROFILE))

    def snapshot(self):

        return json.loads(json.dumps(self.profile))

    def completed(self):

        return self.is_completed


class FakeDisplay:

    def __init__(self):

        self.mode = SimpleNamespace(
            width=3840,
            height=2160,
            refresh=120,
        )

    def current_mode(self):

        return self.mode


class FakeDisplayRecovery:

    def __init__(self):

        self.pending = False

    def has_saved_mode(self):

        return self.pending


class FakeSpatialAudio:

    def __init__(self):

        self.result = {
            "mode": "automatic",
            "helpers_available": True,
            "checkpoint_pending": False,
        }

    def status(self):

        return dict(self.result)


class FakeNuvio:

    def __init__(self):

        self.installed = True
        self.running = False
        self.capture_active = False
        self.supported = True

    def status(self):

        return {
            "installed": self.installed,
            "running": self.running,
            "playback_capture_active": self.capture_active,
            "playback_detection": self.supported,
            "version": "1.1.22",
        }


class FakeHistory:

    def __init__(self):

        self.sessions = [
            {
                "playback": {
                    "source": "AIOStreams",
                    "fps": 23.976,
                    "dynamic_range": "Dolby Vision",
                    "video_signal_source": "stream_metadata",
                    "video_bit_depth": 10,
                    "chroma_subsampling": "4:2:0",
                    "color_primaries": "BT.2020",
                    "audio_profile": (
                        "Dolby TrueHD + Dolby Atmos"
                    ),
                    "immersive_audio": "Dolby Atmos",
                },
                "video_signal": {
                    "status": "healthy",
                    "dynamic_range": "Dolby Vision",
                    "signal_source": "stream_metadata",
                    "video_bit_depth": 10,
                    "chroma_subsampling": "4:2:0",
                    "color_primaries": "BT.2020",
                    "display_hdr_capable": True,
                    "compatibility": "configured",
                    "output_verified": False,
                    "summary": (
                        "The Dolby Vision source is compatible with the "
                        "configured HDR display capability."
                    ),
                    "guidance": "No profile change is required.",
                    "detail": "10-bit · 4:2:0 · BT.2020",
                    "scope": (
                        "Source metadata and configured capability only; "
                        "actual output is not measured."
                    ),
                },
                "audio_output": {
                    "name": "DENON-AVR HDMI",
                },
                "receiver": {
                    "available": True,
                    "sound_mode": "DOLBY AUDIO-DSUR",
                    "listening_mode_matches_source": True,
                    "listening_mode_match_quality": "compatible",
                },
                "display_restored": True,
                "audio_restored": True,
            }
        ]

    def read(self, limit=100):

        return self.sessions[:limit]


def find_check(snapshot, identifier):

    return next(
        check
        for check in snapshot["checks"]
        if check["id"] == identifier
    )


with TemporaryDirectory() as directory:

    diagnostics = FakeDiagnostics()
    profile = FakeProfile()
    display = FakeDisplay()
    display_recovery = FakeDisplayRecovery()
    spatial_audio = FakeSpatialAudio()
    nuvio = FakeNuvio()
    history = FakeHistory()
    path = Path(directory) / "cinema_checkup.json"
    checkup = CinemaCheckup(
        diagnostics=diagnostics,
        setup_profile=profile,
        display=display,
        display_recovery=display_recovery,
        spatial_audio=spatial_audio,
        history=history,
        nuvio=nuvio,
        path=path,
    )
    services = [{"name": "AIOStreams"}]

    result = checkup.run(services=services)

    assert result["status"] == "warning"
    assert result["label"] == "Ready with notes"
    assert result["counts"] == {
        "healthy": 13,
        "warning": 2,
        "action_required": 0,
    }
    assert diagnostics.calls == [
        {
            "services": services,
            "force": True,
        }
    ]
    assert path.is_file()
    assert checkup.latest() == result
    assert find_check(result, "docker")["category"] == "Foundation"
    assert find_check(result, "audio_output")["category"] == "Audio"
    assert find_check(result, "docker")["label"] == "Ready"
    assert find_check(result, "picture_signal")["status"] == "healthy"
    assert find_check(result, "audio_signal")["status"] == "warning"
    assert find_check(result, "output_signal")["status"] == "warning"
    assert "No configured device" in find_check(
        result,
        "output_signal",
    )["summary"]

    print("✓ Complete cinema path keeps unverified output as a saved note")
    print("✓ Existing diagnostics are refreshed and grouped clearly")

    profile.profile["media"]["playback"]["player"] = "Nuvio Desktop"
    result = checkup.run(services=services)

    assert result["status"] == "warning"
    assert find_check(result, "nuvio")["status"] == "warning"
    assert "1.1.22" in find_check(result, "nuvio")["detail"]
    assert not any(
        check["id"] == "stremio"
        for check in result["checks"]
    )

    assert checkup.acknowledge_notes() is True
    acknowledged = checkup.latest()
    assert acknowledged["status"] == "healthy"
    assert acknowledged["display_status"] == "healthy"
    assert acknowledged["label"] == "Ready"
    assert acknowledged["counts"]["warning"] == 1
    assert acknowledged["has_acknowledgeable_notes"] is False
    assert find_check(
        acknowledged,
        "output_signal",
    )["acknowledgeable"] is False
    assert checkup.acknowledge_notes() is False

    print("✓ Read notes return Ready without hiding unavailable signal proof")

    nuvio.running = True
    result = checkup.run(services=services)

    assert result["status"] == "action_required"
    nuvio_check = find_check(result, "nuvio")
    assert nuvio_check["status"] == "action_required"
    assert "without StreamGaffer's playback detection" in (
        nuvio_check["summary"]
    )

    nuvio.capture_active = True
    result = checkup.run(services=services)

    running_check = find_check(result, "nuvio")
    assert running_check["status"] == "healthy"
    assert "detection active" in running_check["summary"]

    print(
        "✓ Nuvio running without StreamGaffer's capture is a persistent, "
        "actionable warning, and clears once capture is confirmed active"
    )

    nuvio.supported = False
    result = checkup.run(services=services)

    unsupported_check = find_check(result, "nuvio")
    assert unsupported_check["status"] == "warning"
    assert "not yet been verified" in unsupported_check["summary"]

    nuvio.supported = True
    nuvio.running = False
    nuvio.capture_active = False

    print(
        "✓ An unverified Nuvio version is flagged even while running"
    )

    nuvio.installed = False
    result = checkup.run(services=services)

    assert result["status"] == "action_required"
    assert result["notes_acknowledged"] is False
    assert find_check(result, "nuvio")["status"] == "action_required"

    profile.profile["media"]["playback"]["player"] = "Stremio"
    nuvio.installed = True

    print("✓ Nuvio readiness is kept separate from playback telemetry")

    saved = path.read_text(encoding="utf-8")

    try:
        checkup.run(
            services=services,
            playback_active=True,
        )
        raise AssertionError(
            "Active playback should block Cinema Checkup"
        )
    except CinemaCheckupError as error:
        assert "cannot run during playback" in str(error)

    assert path.read_text(encoding="utf-8") == saved

    print("✓ Active playback is refused without replacing the last result")

    display.mode = SimpleNamespace(
        width=3840,
        height=2160,
        refresh=23,
    )
    result = checkup.run()

    assert result["status"] == "warning"
    assert (
        find_check(result, "desktop_baseline")["status"]
        == "warning"
    )

    print("✓ Temporary cinema refresh is not mistaken for the desktop baseline")

    display.mode = SimpleNamespace(
        width=3840,
        height=2160,
        refresh=120,
    )
    display_recovery.pending = True
    result = checkup.run()

    assert result["status"] == "action_required"
    assert find_check(result, "recovery")["status"] == "action_required"

    print("✓ Unfinished recovery checkpoints require attention")

    display_recovery.pending = False
    history.sessions = []
    result = checkup.run()

    assert result["status"] == "warning"
    assert (
        find_check(result, "playback_evidence")["status"]
        == "warning"
    )

    history.sessions = [
        {
            "playback": {"source": "AIOStreams"},
            "display_restored": False,
            "audio_restored": True,
            "receiver_restored": True,
        }
    ]
    result = checkup.run()

    assert result["status"] == "action_required"
    assert (
        find_check(result, "playback_evidence")["status"]
        == "action_required"
    )

    print("✓ Missing and failed playback recovery evidence is explained")

    history.sessions[0]["display_restored"] = True
    history.sessions[0]["receiver_restored"] = False
    result = checkup.run()

    assert result["status"] == "action_required"
    assert "AV receiver" in (
        find_check(result, "playback_evidence")["detail"]
    )

    print("✓ Failed AVR restoration is included in recovery evidence")

    history.sessions = [
        {
            "playback": {
                "source": "AIOStreams",
                "fps": 23.976,
                "dynamic_range": "SDR",
                "video_signal_source": "stream_metadata",
                "audio_codec": "Dolby TrueHD",
                "immersive_audio": "Dolby Atmos",
            },
            "audio_output": {"name": "DENON-AVR HDMI"},
            "receiver": {
                "available": True,
                "sound_mode": "DTS:X MSTR",
                "listening_mode_matches_source": False,
                "listening_mode_match_quality": "mismatch",
            },
            "display_restored": True,
            "audio_restored": True,
            "receiver_restored": True,
        }
    ]
    result = checkup.run()

    assert result["status"] == "warning"
    assert find_check(result, "audio_signal")["status"] == "warning"
    assert "label alone cannot verify" in find_check(
        result,
        "audio_signal",
    )["summary"]

    print("✓ Listening-mode differences are not treated as signal proof")

    audio_signal_check = find_check(result, "audio_signal")

    assert "DENON-AVR HDMI" in audio_signal_check["detail"]
    assert "DTS:X MSTR" in audio_signal_check["detail"]
    assert (
        "DENON-AVR HDMI"
        not in audio_signal_check["report_detail"]
    )
    assert "DTS:X MSTR" in audio_signal_check["report_detail"]
    assert "Dolby TrueHD" in audio_signal_check["report_detail"]

    print(
        "✓ The exported report_detail excludes the Windows audio "
        "endpoint device name while the on-screen detail keeps it"
    )

    report_text = checkup.report(result)

    assert "DENON-AVR HDMI" not in report_text
    assert "DTS:X MSTR" in report_text
    assert "Overall status:" in report_text

    print("✓ CinemaCheckup.report() produces a redacted text summary")

    path.write_text("not-json", encoding="utf-8")
    assert checkup.latest() is None

    print("✓ Corrupt saved results fail closed")

print()
print("✓ Cinema Checkup test passed")
