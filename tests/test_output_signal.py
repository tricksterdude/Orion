from app.output_signal import OutputSignalReadModel
from app.receivers.models import ReceiverCapabilities
from app.televisions.models import TelevisionCapabilities


print("=" * 60)
print("OUTPUT SIGNAL READ MODEL TEST")
print("=" * 60)
print()


legacy = OutputSignalReadModel.from_session(
    {
        "playback": {
            "title": "Private title",
            "stream_url": "https://private.example/secret",
            "dynamic_range": "Dolby Vision",
        },
        "cinema": {
            "target_mode": {
                "width": 3840,
                "height": 2160,
                "refresh": 24,
            },
        },
        "television": {
            "available": True,
            "picture_mode": "Dolby Vision Cinema",
        },
        "receiver": {
            "available": True,
            "sound_mode": "DOLBY ATMOS",
        },
        "output_signal": {
            "status": "verified",
            "summary": "A legacy record must not be trusted.",
        },
    }
)

assert legacy["status"] == "unavailable"
assert legacy["capable"] is False
assert legacy["picture"]["status"] == "unavailable"
assert legacy["picture"]["capable"] is False
assert legacy["audio"]["status"] == "unavailable"
assert legacy["audio"]["capable"] is False
assert "Private title" not in str(legacy)
assert "private.example" not in str(legacy)
assert "Dolby Vision Cinema" not in str(legacy)
assert "DOLBY ATMOS" not in str(legacy)

print("✓ Legacy, requested and label-only facts fail closed")


verified = OutputSignalReadModel.from_observations(
    television={
        "available": True,
        "model": "Private television name",
        "capabilities": {
            "signal_resolution": True,
            "signal_refresh_rate": True,
            "signal_dynamic_range": True,
        },
        "signal": {
            "status": "verified",
            "independently_observed": True,
            "resolution": "3840x2160",
            "refresh_hz": 23.976,
            "dynamic_range": "Dolby Vision",
        },
    },
    receiver={
        "available": True,
        "host": "192.168.1.200",
        "capabilities": {
            "signal_format": True,
        },
        "signal": {
            "status": "verified",
            "independently_observed": True,
            "audio_format": "Dolby Atmos",
        },
    },
)

assert verified["status"] == "verified"
assert verified["capable"] is True
assert verified["picture"] == {
    "status": "verified",
    "status_label": "Verified",
    "summary": (
        "Signal reported by the television: 3840x2160 · 23.976 Hz · "
        "Dolby Vision."
    ),
    "capable": True,
    "resolution": "3840x2160",
    "refresh_hz": 23.976,
    "dynamic_range": "Dolby Vision",
}
assert verified["audio"]["format"] == "Dolby Atmos"
assert verified["audio"]["capable"] is True
assert (
    verified["audio"]["summary"]
    == "Signal reported by the receiver: Dolby Atmos."
)
assert "Private television name" not in str(verified)
assert "192.168.1.200" not in str(verified)

print("✓ Explicit independent picture and audio facts are allow-listed")


ambiguous = OutputSignalReadModel.from_observations(
    television={
        "available": True,
        "capabilities": {
            "signal_resolution": True,
        },
        "signal": {
            "status": "verified",
            "resolution": "3840x2160",
        },
    },
    receiver={
        "available": True,
        "capabilities": {
            "signal_format": True,
        },
        "signal": {
            "status": "verified",
            "independently_observed": True,
            "audio_format": "https://private.example/secret",
        },
    },
)

assert ambiguous["status"] == "ambiguous"
assert ambiguous["picture"]["status"] == "ambiguous"
assert ambiguous["picture"]["resolution"] is None
assert ambiguous["audio"]["status"] == "ambiguous"
assert ambiguous["audio"]["format"] is None
assert "private.example" not in str(ambiguous)

late_ambiguity = OutputSignalReadModel.from_observations(
    television={
        "available": True,
        "capabilities": {
            "signal_resolution": True,
            "signal_refresh_rate": True,
        },
        "signal": {
            "status": "verified",
            "independently_observed": True,
            "resolution": "3840x2160",
            "refresh_hz": "not-a-rate",
        },
    },
)
assert late_ambiguity["picture"]["status"] == "ambiguous"
assert late_ambiguity["picture"]["resolution"] is None
assert late_ambiguity["picture"]["refresh_hz"] is None

print("✓ Unproven or unrecognised hardware values are hidden as unclear")


# A device that does not declare the capability is not a fault: whatever it
# claims is ignored, and the result stays neutral and non-capable so that no
# page has anything to show about verification.
incapable = OutputSignalReadModel.from_observations(
    television={
        "available": True,
        "capabilities": {
            "power_state": True,
            "signal_resolution": False,
            "signal_refresh_rate": False,
            "signal_dynamic_range": False,
        },
        "signal": {
            "status": "verified",
            "independently_observed": True,
            "resolution": "3840x2160",
        },
    },
    receiver={
        "available": True,
        "capabilities": {"sound_mode": True, "signal_format": False},
        "signal": {
            "status": "verified",
            "independently_observed": True,
            "audio_format": "Dolby Atmos",
        },
    },
)

assert incapable["capable"] is False
assert incapable["status"] == "unavailable"
assert incapable["picture"]["capable"] is False
assert incapable["picture"]["status"] == "unavailable"
assert incapable["picture"]["resolution"] is None
assert incapable["audio"]["capable"] is False
assert incapable["audio"]["status"] == "unavailable"
assert incapable["audio"]["format"] is None

print("✓ Devices without the capability produce no verification result")


# A capable device that did not answer with a signal this time is a real
# (amber) condition, not a silent one.
unreadable = OutputSignalReadModel.from_observations(
    television={
        "available": True,
        "capabilities": {"signal_resolution": True},
        "signal": None,
    },
    receiver={
        "available": True,
        "capabilities": {"signal_format": True},
        "signal": {"status": "unavailable"},
    },
)

assert unreadable["capable"] is True
assert unreadable["status"] == "unavailable"
assert unreadable["picture"]["capable"] is True
assert unreadable["picture"]["status"] == "unavailable"
assert "could not report" in unreadable["picture"]["summary"]
assert unreadable["audio"]["capable"] is True
assert unreadable["audio"]["status"] == "unavailable"
assert "could not report" in unreadable["audio"]["summary"]

print("✓ A capable device that could not be read is reported as such")


# Only the capable side is considered: an incapable receiver never turns a
# verified television result into a note.
partial = OutputSignalReadModel.from_observations(
    television={
        "available": True,
        "capabilities": {"signal_dynamic_range": True},
        "signal": {
            "status": "verified",
            "independently_observed": True,
            "dynamic_range": "HDR10",
        },
    },
    receiver={
        "available": True,
        "capabilities": {"signal_format": False},
        "signal": None,
    },
)

assert partial["capable"] is True
assert partial["status"] == "verified"
assert partial["picture"]["capable"] is True
assert partial["picture"]["dynamic_range"] == "HDR10"
assert partial["audio"]["capable"] is False

print("✓ Verification counts only the devices that can report it")


class PictureAdapter:
    CAPABILITIES = TelevisionCapabilities(
        signal_resolution=True,
        signal_refresh_rate=True,
        signal_dynamic_range=True,
    )


class AudioAdapter:
    CAPABILITIES = ReceiverCapabilities(signal_format=True)


capabilities = OutputSignalReadModel.configured_capabilities(
    television_adapter=PictureAdapter(),
    receiver_adapter=AudioAdapter(),
)

assert capabilities == {
    "picture": {
        "resolution": True,
        "refresh_rate": True,
        "dynamic_range": True,
    },
    "audio": {
        "format": True,
    },
    "picture_available": True,
    "audio_available": True,
    "any_available": True,
    "all_available": True,
}

unavailable_capabilities = (
    OutputSignalReadModel.configured_capabilities()
)
assert unavailable_capabilities["any_available"] is False
assert unavailable_capabilities["all_available"] is False
assert unavailable_capabilities["picture_available"] is False
assert unavailable_capabilities["audio_available"] is False

partial_capabilities = OutputSignalReadModel.configured_capabilities(
    television_adapter=PictureAdapter(),
)
assert partial_capabilities["any_available"] is True
assert partial_capabilities["all_available"] is False
assert partial_capabilities["picture_available"] is True
assert partial_capabilities["audio_available"] is False

print("✓ Configured capability reporting remains device-name free")
print()
print("✓ Output signal read model test passed")
