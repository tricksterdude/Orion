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
assert legacy["picture"]["status"] == "unavailable"
assert legacy["audio"]["status"] == "unavailable"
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
assert verified["picture"] == {
    "status": "verified",
    "status_label": "Verified",
    "summary": (
        "Independent picture signal: 3840x2160 · 23.976 Hz · "
        "Dolby Vision."
    ),
    "resolution": "3840x2160",
    "refresh_hz": 23.976,
    "dynamic_range": "Dolby Vision",
}
assert verified["audio"]["format"] == "Dolby Atmos"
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
    "any_available": True,
    "all_available": True,
}

unavailable_capabilities = (
    OutputSignalReadModel.configured_capabilities()
)
assert unavailable_capabilities["any_available"] is False
assert unavailable_capabilities["all_available"] is False

partial_capabilities = OutputSignalReadModel.configured_capabilities(
    television_adapter=PictureAdapter(),
)
assert partial_capabilities["any_available"] is True
assert partial_capabilities["all_available"] is False

print("✓ Configured capability reporting remains device-name free")
print()
print("✓ Output signal read model test passed")
