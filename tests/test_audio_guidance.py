from types import SimpleNamespace

from app.audio.guidance_status import AudioGuidanceStatus
from app.audio.windows_settings import WindowsSoundSettings


print("=" * 60)
print("LIVE AUDIO GUIDANCE TEST")
print("=" * 60)
print()


request = SimpleNamespace(
    title="Atmos Test",
    dynamic_range="Dolby Vision",
    video_signal_source="stream_metadata",
    video_bit_depth=10,
    chroma_subsampling="4:2:0",
    color_primaries="BT.2020",
    audio_codec="Dolby TrueHD",
    audio_profile="Dolby TrueHD + Dolby Atmos",
    immersive_audio="Dolby Atmos",
)

status = AudioGuidanceStatus()

checking = status.update(
    request,
    audio_output={"name": "DENON-AVR HDMI"},
    processing={
        "processor": "Dolby Access",
        "installed": True,
    },
    receiver={
        "available": True,
        "name": "Denon / Marantz",
        "sound_mode": "STEREO",
        "selected_input": "AUX1",
        "listening_mode_matches_source": False,
        "listening_mode_match_quality": "mismatch",
    },
    settled=False,
)

assert checking["active"] is True
assert checking["state"] == "checking"
assert checking["processor"] == "Dolby Access"

mismatch = status.update(
    request,
    audio_output={"name": "DENON-AVR HDMI"},
    processing={
        "processor": "Dolby Access",
        "installed": True,
    },
    receiver={
        "available": True,
        "name": "Denon / Marantz",
        "sound_mode": "DTS:X MSTR",
        "selected_input": "AUX1",
        "listening_mode_matches_source": False,
        "listening_mode_match_quality": "mismatch",
    },
    settled=True,
)

assert mismatch["state"] == "mismatch"
assert mismatch["expected_audio"] == "Dolby Atmos"
assert mismatch["stream_picture"] == (
    "Dolby Vision · 10-bit · 4:2:0 · BT.2020"
)
assert mismatch["picture_signal_source"] == "stream_metadata"
assert mismatch["receiver_mode"] == "DTS:X MSTR"
assert mismatch["matches"] is False

matched = status.update(
    request,
    receiver={
        "available": True,
        "name": "Denon / Marantz",
        "sound_mode": "DOLBY ATMOS",
        "listening_mode_matches_source": True,
        "listening_mode_match_quality": "exact",
    },
    settled=True,
)

assert matched["state"] == "matched"
assert matched["matches"] is True

compatible = status.update(
    request,
    receiver={
        "available": True,
        "name": "Denon / Marantz",
        "sound_mode": "DOLBY AUDIO-DSUR",
        "listening_mode_matches_source": True,
        "listening_mode_match_quality": "compatible",
    },
    settled=True,
)

assert compatible["state"] == "compatible"
assert compatible["match_quality"] == "compatible"

recovery_failed = status.recovery_failed()
assert recovery_failed["active"] is True
assert recovery_failed["state"] == "recovery_failed"
assert recovery_failed["automatic"] is True

status.clear()
assert status.get()["active"] is False
assert status.get()["session_id"] is None
assert status.get()["guided_recommendation"] is None

print("✓ Checking, mismatch and matched states published safely")

guided = status.update(
    request,
    session_id="session-1",
    guided_recommendation=(
        "This title appears to be Dolby Atmos - in Windows Sound "
        "settings, consider selecting Dolby Atmos for home theater "
        "for your receiver's output."
    ),
)

assert guided["session_id"] == "session-1"
assert guided["guided_recommendation"] == (
    "This title appears to be Dolby Atmos - in Windows Sound "
    "settings, consider selecting Dolby Atmos for home theater "
    "for your receiver's output."
)

no_recommendation = status.update(request, session_id="session-2")

assert no_recommendation["session_id"] == "session-2"
assert no_recommendation["guided_recommendation"] is None

status.clear()
assert status.get()["session_id"] is None
assert status.get()["guided_recommendation"] is None

print("✓ Guided-mode recommendation and its session id publish and clear")


opened = []

settings = WindowsSoundSettings(
    launcher=opened.append,
    platform_name="nt",
)

result = settings.open()

assert result["ok"] is True
assert opened == ["ms-settings:sound"]
assert "Denon" not in result["message"]
assert "receiver is connected to" not in result["message"]

named = settings.open(
    output_name="LG TV SSCR2 (NVIDIA High Definition Audio)",
    recommendation="Set Spatial sound to Dolby Atmos for Home Theater.",
)
assert "LG TV SSCR2" in named["message"]
assert "Dolby Atmos for Home Theater" in named["message"]
assert "Denon" not in named["message"]

only_output = settings.open(output_name="LG TV SSCR2")
assert "LG TV SSCR2" in only_output["message"]

unsupported = WindowsSoundSettings(
    launcher=opened.append,
    platform_name="posix",
).open()

assert unsupported["ok"] is False


def failed_launcher(uri):

    raise OSError("unavailable")


failed = WindowsSoundSettings(
    launcher=failed_launcher,
    platform_name="nt",
).open()

assert failed["ok"] is False

print("✓ Official Windows sound-settings URI opens and fails safely")
print()
print("✓ Live audio guidance test passed")
