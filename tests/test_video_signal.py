from types import SimpleNamespace

from app.technical.video_signal import VideoSignalVerifier


print("=" * 60)
print("VIDEO SIGNAL VERIFICATION TEST")
print("=" * 60)
print()


class FakeMediaManager:

    def __init__(self, hdr=True):

        self.hdr = hdr

    def hdr_enabled(self):

        return self.hdr


verifier = VideoSignalVerifier(
    media_manager=FakeMediaManager(hdr=True)
)

dolby_vision = verifier.assess(
    SimpleNamespace(
        dynamic_range="Dolby Vision",
        video_signal_source="stream_metadata",
        video_bit_depth=10,
        chroma_subsampling="4:2:0",
        color_primaries="BT.2020",
    )
)

assert dolby_vision["status"] == "healthy"
assert dolby_vision["compatibility"] == "configured"
assert dolby_vision["output_verified"] is False
assert dolby_vision["detail"] == "10-bit · 4:2:0 · BT.2020"
assert "not measured" in dolby_vision["scope"]

print("✓ Stream metadata is compared with configured HDR capability")
print("✓ Source compatibility is never presented as measured TV output")

unsupported = verifier.assess(
    {
        "dynamic_range": "HDR10+",
        "video_signal_source": "stream_metadata",
        "video_bit_depth": 10,
    },
    display_hdr_capable=False,
)

assert unsupported["status"] == "action_required"
assert unsupported["compatibility"] == "not_supported"

print("✓ HDR against a non-HDR profile requires attention")

hint = verifier.assess(
    {
        "dynamic_range": "Dolby Vision",
        "video_signal_source": "filename_hint",
    }
)

assert hint["status"] == "warning"
assert hint["compatibility"] == "hint_only"

print("✓ Filename-only format hints are labelled as unconfirmed")

sdr = verifier.assess(
    {
        "dynamic_range": "SDR",
        "video_signal_source": "stream_metadata",
    },
    display_hdr_capable=False,
)

assert sdr["status"] == "healthy"
assert sdr["compatibility"] == "not_required"

unknown = verifier.assess({})

assert unknown["status"] == "warning"
assert unknown["compatibility"] == "unknown"

print("✓ SDR and unknown sources remain distinct")
print()
print("✓ Video signal verification test passed")
