import time

from app.providers.playback.mpc_be import MpcBePlaybackProvider


print("=" * 60)
print("MPC-BE PLAYBACK PROVIDER TEST")
print("=" * 60)
print()


class FakeController:

    def __init__(self):

        self.payload = None

    def is_configured(self):

        return True

    def is_reachable(self):

        return True

    def now_playing(self):

        return self.payload


class FakeProbe:

    def __init__(self, result=None, error=None):

        self.result = result
        self.error = error
        self.calls = []

    def analyse(self, filename, audio_index=None, audio_codec=None):

        self.calls.append((filename, audio_index, audio_codec))

        if self.error is not None:
            raise self.error

        return self.result


def wait_for(predicate, timeout=2):

    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)

    return False


FILE = r"C:\Media\Film.mkv"
TECHNICAL = {
    "filename": FILE,
    "fps": 23.976,
    "width": 3840,
    "height": 2160,
    "codec": "hevc",
    "video_profile": "Main 10",
    "pixel_format": "yuv420p10le",
    "video_bit_depth": 10,
    "chroma_subsampling": "4:2:0",
    "color_range": "tv",
    "color_space": "bt2020nc",
    "color_transfer": "smpte2084",
    "color_primaries": "BT.2020",
    "dynamic_range": "HDR10",
    "video_signal_source": "stream_metadata",
    "hdr": True,
    "dolby_vision": False,
    "hdr10_plus": False,
    "audio_codec": "DTS-HD Master Audio",
    "audio_profile": "DTS-HD MA",
    "audio_channels": "7.1",
    "audio_sample_rate": 48000,
    "audio_bitrate": None,
    "immersive_audio": None,
    "bitrate": 42000000,
}
PLAYING = {
    "file": "Film.mkv",
    "path": FILE,
    "hdr": "HDR",
    "selected_audio_index": None,
    "selected_audio_name": None,
    "display_refresh_managed": True,
    "audio_passthrough": True,
}

controller = FakeController()
probe = FakeProbe(result=TECHNICAL)
requests = []
stops = []
provider = MpcBePlaybackProvider(
    object(),
    requests.append,
    lambda: stops.append(True),
    controller=controller,
    probe=probe,
    poll_seconds=0.01,
)

assert provider.is_available() is True
provider.start()
controller.payload = dict(PLAYING)

assert wait_for(lambda: len(requests) == 1)
request = requests[0]

assert probe.calls == [(FILE, None, None)]
assert request.source == "MPC-BE"
assert request.playback_client == "MPC-BE"
assert request.title == "Film.mkv"
assert request.filename == FILE
assert request.resolution == "3840x2160"
assert request.fps == 23.976
assert request.hdr is True
assert request.dynamic_range == "HDR10"
assert request.audio_codec == "DTS-HD Master Audio"
assert request.audio_channels == "7.1"
assert request.display_refresh_managed is True
assert request.audio_passthrough is True

print(
    "✓ MPC-BE's real file is analysed with FFprobe; with no slave "
    "session connected there is no selected-audio-track hint to pass in"
)

time.sleep(0.05)
assert len(requests) == 1

print("✓ An unchanged file path does not refresh the metadata again")

controller.payload = {
    **PLAYING,
    "selected_audio_index": 1,
    "selected_audio_name": "TrueHD Atmos 7.1",
}
assert wait_for(lambda: len(requests) == 2)
assert probe.calls[-1] == (FILE, 1, "truehd")

print(
    "✓ A slave session reporting a changed selected audio track refreshes "
    "the metadata, the same as MPC-HC already does"
)

controller.payload = None
assert wait_for(lambda: stops == [True])
provider.stop()

print("✓ Stop ends the cinema session while Pause would keep it active")

fallback = MpcBePlaybackProvider(
    object(),
    lambda _request: None,
    lambda: None,
    controller=FakeController(),
    probe=FakeProbe(error=RuntimeError("ffprobe failed")),
)
fallback_request = fallback._request_from_payload(
    {
        **PLAYING,
        "hdr": "HDR(HLG)",
        "display_refresh_managed": False,
        "audio_passthrough": False,
    }
)

assert fallback_request.filename == FILE
assert fallback_request.fps is None
assert fallback_request.hdr is True
assert fallback_request.dynamic_range == "HDR"
assert fallback_request.audio_codec is None
assert fallback_request.display_refresh_managed is False
assert fallback_request.audio_passthrough is False

print(
    "✓ When the file can't be probed, variables.html's own hdr string is "
    "the only real fact used - frame rate and audio stay unknown"
)

sdr_fallback = fallback._request_from_payload(
    {**PLAYING, "hdr": "SDR"}
)
assert sdr_fallback.hdr is False
assert sdr_fallback.dynamic_range == "SDR"

unknown_fallback = fallback._request_from_payload(
    {**PLAYING, "hdr": "n/a"}
)
assert unknown_fallback.hdr is False
assert unknown_fallback.dynamic_range is None

print(
    "✓ SDR and n/a are never reported as HDR, and n/a stays genuinely "
    "unknown rather than being guessed as SDR"
)

print()
print("✓ MPC-BE playback provider test passed")
