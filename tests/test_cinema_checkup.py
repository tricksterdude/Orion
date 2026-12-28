import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from app.cinema_checkup import CinemaCheckup, CinemaCheckupError
from app.recovery_status import display_recovery_status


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
        self.confirmed = True

    def status(self):

        return {
            "installed": self.installed,
            "running": self.running,
            "playback_capture_active": self.capture_active,
            "telemetry_confirmed": self.confirmed,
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


def has_check(snapshot, identifier):

    return any(
        check["id"] == identifier
        for check in snapshot["checks"]
    )


PROOF_WORDING = (
    "proof",
    "independent",
    "not measured",
    "unavailable",
    "cannot verify",
    "not verify",
    "verification",
)


def assert_no_proof_wording(snapshot):

    for check in snapshot["checks"]:
        assert check["category"] != "Proof", check
        text = " ".join(
            str(check.get(field) or "")
            for field in ("name", "summary", "guidance", "detail")
        ).casefold()
        for phrase in PROOF_WORDING:
            assert phrase not in text, (phrase, check)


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

    # Rule 0: nothing configured can measure the incoming signal, so there is
    # no proof row and nothing to lower the headline.
    assert result["status"] == "healthy"
    assert result["label"] == "Ready"
    assert result["counts"] == {
        "healthy": 15,
        "warning": 0,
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
    assert find_check(result, "audio_signal")["status"] == "healthy"
    assert not has_check(result, "output_signal")
    assert not has_check(result, "output_signal_capability")
    assert find_check(result, "display_target")["status"] == "healthy"
    assert_no_proof_wording(result)
    assert "Proof" not in checkup.report(result)

    print("✓ With no signal-capable device the checkup is plain Ready")
    print("✓ Existing diagnostics are refreshed and grouped clearly")

    display_recovery_status.set({
        "status": "display_target_unavailable",
        "message": (
            "StreamGaffer could not find the display you selected in "
            "Setup (it may be disconnected or no longer unique). "
            "Display switching is paused until it's reconnected or "
            "a different one is chosen in Setup."
        ),
    })
    lost_display_result = checkup.run(services=services)
    lost_display_check = find_check(lost_display_result, "display_target")

    assert lost_display_check["status"] == "action_required"
    assert (
        "could not find the display you selected"
        in lost_display_check["summary"]
    )
    assert "reselect it" in lost_display_check["guidance"]
    assert lost_display_result["status"] == "action_required"
    assert lost_display_result["counts"]["action_required"] == 1

    display_recovery_status.clear()

    print(
        "✓ A lost display target is its own actionable check, naming "
        "exactly what happened and pointing back to Setup"
    )

    profile.profile["media"]["playback"]["player"] = "Nuvio Desktop"
    result = checkup.run(services=services)

    # Nuvio installed but not open is the normal resting state between
    # films: plain Ready, on every run, with nothing to mark as read.
    idle_check = find_check(result, "nuvio")

    assert idle_check["status"] == "healthy"
    assert idle_check["label"] == "Ready"
    assert "1.1.22" in idle_check["detail"]
    assert "homepage or tray icon" in idle_check["detail"]
    assert result["status"] == "healthy"
    assert result["label"] == "Ready"
    assert result["counts"]["warning"] == 0
    assert result["has_acknowledgeable_notes"] is False
    assert checkup.run(services=services)["status"] == "healthy"
    assert not any(
        check["id"] == "stremio"
        for check in result["checks"]
    )

    print("✓ Nuvio installed but not open is plain Ready on every run")

    # A version StreamGaffer has not seen report playback yet is a real
    # note, and is what "Mark notes as read" clears.
    nuvio.confirmed = False
    result = checkup.run(services=services)

    assert result["status"] == "warning"
    assert find_check(result, "nuvio")["status"] == "warning"
    assert "1.1.22" in find_check(result, "nuvio")["detail"]

    assert checkup.acknowledge_notes() is True
    acknowledged = checkup.latest()
    assert acknowledged["status"] == "healthy"
    assert acknowledged["display_status"] == "healthy"
    assert acknowledged["label"] == "Ready"
    assert acknowledged["counts"]["warning"] == 0
    assert acknowledged["has_acknowledgeable_notes"] is False
    assert checkup.acknowledge_notes() is False

    print("✓ Marking real notes as read returns the headline to Ready")

    nuvio.confirmed = True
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

    nuvio.confirmed = False
    result = checkup.run(services=services)

    unsupported_check = find_check(result, "nuvio")
    assert unsupported_check["status"] == "warning"
    assert "has not seen playback signals" in unsupported_check["summary"]
    assert "Detection stays on" in unsupported_check["guidance"]

    nuvio.confirmed = True
    nuvio.running = False
    nuvio.capture_active = False

    print(
        "✓ A Nuvio version not seen to work yet is flagged even while running"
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

    # Nothing played yet is information, not a note.
    assert result["status"] == "healthy"
    assert result["counts"]["warning"] == 0
    first_run = find_check(result, "playback_evidence")
    assert first_run["status"] == "healthy"
    assert first_run["label"] == "Not yet"
    assert first_run["category"] == "Playback"
    assert "No playback has been recorded yet" in first_run["summary"]
    for identifier in (
        "picture_signal",
        "audio_signal",
        "output_signal",
    ):
        assert not has_check(result, identifier)
    assert_no_proof_wording(result)

    print("✓ No playback yet is shown as information, not a warning")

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
    assert "receiver" in (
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
    assert "differs from the immersive source audio" in find_check(
        result,
        "audio_signal",
    )["summary"]
    assert "Check the receiver" in find_check(
        result,
        "audio_signal",
    )["guidance"]
    assert not has_check(result, "output_signal")

    print("✓ A receiver listening mode that differs is an actionable note")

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

    # A configured television/receiver that CAN report the signal gets a
    # real result: verified, unclear, or could-not-read.
    capable_television = {
        "available": True,
        "capabilities": {
            "signal_resolution": True,
            "signal_refresh_rate": True,
            "signal_dynamic_range": True,
        },
    }
    capable_receiver = {
        "available": True,
        "capabilities": {"signal_format": True},
    }
    base_session = {
        "playback": {
            "source": "AIOStreams",
            "fps": 23.976,
            "dynamic_range": "SDR",
            "video_signal_source": "stream_metadata",
            "audio_codec": "AAC",
        },
        "audio_output": {"name": "DENON-AVR HDMI"},
        "display_restored": True,
        "audio_restored": True,
        "receiver_restored": True,
    }

    history.sessions = [
        {
            **base_session,
            "television": {
                **capable_television,
                "signal": {
                    "status": "verified",
                    "independently_observed": True,
                    "resolution": "3840x2160",
                    "refresh_hz": 23.976,
                    "dynamic_range": "SDR",
                },
            },
            "receiver": {
                **capable_receiver,
                "signal": {
                    "status": "verified",
                    "independently_observed": True,
                    "audio_format": "Dolby Digital",
                },
            },
        }
    ]
    result = checkup.run()
    verified_check = find_check(result, "output_signal")

    assert verified_check["status"] == "healthy"
    assert verified_check["category"] == "Signal"
    assert verified_check["name"] == "Signal reported by your devices"
    assert "reported the signal they received" in verified_check["summary"]
    assert verified_check["detail"] == (
        "Picture: verified · Audio: verified"
    )
    assert result["status"] == "healthy"

    history.sessions[0]["television"]["signal"] = {
        "status": "verified",
        "resolution": "3840x2160",
    }
    result = checkup.run()
    unclear_check = find_check(result, "output_signal")

    assert unclear_check["status"] == "warning"
    assert "unclear" in unclear_check["summary"]
    assert unclear_check["detail"] == (
        "Picture: unclear · Audio: verified"
    )
    assert result["status"] == "warning"

    history.sessions[0]["television"]["signal"] = None
    history.sessions[0]["receiver"]["signal"] = None
    result = checkup.run()
    unread_check = find_check(result, "output_signal")

    assert unread_check["status"] == "warning"
    assert "could not report the signal this time" in (
        unread_check["summary"]
    )
    assert unread_check["detail"] == (
        "Picture: not read this time · Audio: not read this time"
    )
    assert result["status"] == "warning"

    # Only the receiver is capable: the television is not mentioned at all.
    history.sessions[0]["television"] = {
        "available": True,
        "capabilities": {"signal_resolution": False},
        "signal": None,
    }
    history.sessions[0]["receiver"]["signal"] = {
        "status": "verified",
        "independently_observed": True,
        "audio_format": "Dolby Digital",
    }
    result = checkup.run()
    audio_only = find_check(result, "output_signal")

    assert audio_only["status"] == "healthy"
    assert audio_only["detail"] == "Audio: verified"

    print("✓ A capable device shows verified, unclear or could-not-read")

    checkup.run()
    saved_document = json.loads(path.read_text(encoding="utf-8"))
    saved_document["version"] = 2
    saved_document["label"] = "Ready with notes"
    path.write_text(json.dumps(saved_document), encoding="utf-8")
    assert checkup.latest() is None

    print("✓ A checkup saved before this wording change is not shown")

    path.write_text("not-json", encoding="utf-8")
    assert checkup.latest() is None

    print("✓ Corrupt saved results fail closed")

with TemporaryDirectory() as directory:

    from app.system_diagnostics import SystemDiagnostics

    class EmptyServiceDiagnostics:

        def run(self, services=None, force=False):

            diagnostics = object.__new__(SystemDiagnostics)
            check = SystemDiagnostics._service_check(
                diagnostics,
                [] if services is None else services,
            )
            return {"checks": [check]}

    empty_profile = FakeProfile()
    empty_profile.profile["services"] = []
    empty_checkup = CinemaCheckup(
        diagnostics=EmptyServiceDiagnostics(),
        setup_profile=empty_profile,
        display=FakeDisplay(),
        display_recovery=FakeDisplayRecovery(),
        spatial_audio=FakeSpatialAudio(),
        history=FakeHistory(),
        nuvio=FakeNuvio(),
        path=Path(directory) / "cinema_checkup.json",
    )
    empty_result = empty_checkup.run(services=[])
    empty_services = find_check(empty_result, "services")

    assert empty_services["status"] == "healthy"
    assert empty_services["summary"] == (
        "Nothing is being monitored."
    )
    assert not any(
        check["id"] == "services"
        and check["status"] in {"warning", "action_required"}
        for check in empty_result["checks"]
    )

    print("✓ Cinema Checkup does not alert when nothing is monitored")

print()
print("✓ Cinema Checkup test passed")
