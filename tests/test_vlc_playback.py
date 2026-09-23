import time

from app.providers.playback.vlc import VlcPlaybackProvider


print("=" * 60)
print("VLC PLAYBACK PROVIDER TEST")
print("=" * 60)
print()


class FakeController:

    def __init__(self, configured=True, reachable=True):

        self.configured = configured
        self.reachable = reachable
        self.payload = None

    def is_configured(self):

        return self.configured

    def is_reachable(self):

        return self.reachable

    def now_playing(self):

        return self.payload


class FakeProbe:

    def __init__(self, results=None, error=None):

        self.results = results or {}
        self.error = error
        self.calls = []

    def analyse(self, filename):

        self.calls.append(filename)

        if self.error is not None:
            raise self.error

        return self.results.get(filename)


def wait_for(predicate, timeout=2):

    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)

    return False


ATMOS_FILE = "C:\\Media\\Movies\\a-movie.mkv"
DIRECT_PAYLOAD = {
    "file": ATMOS_FILE,
    "title": "A Movie",
    "video_stream": {
        "Type": "Video",
        "Codec": "hevc",
        "Resolution": "3840x2160",
    },
    "audio_stream": {
        "Type": "Audio",
        "Codec": "truehd",
        "Channels": "8",
    },
}

# Confirmed live against a real Atmos REMUX (same evidence as Kodi's test):
# ffprobe's own audio stream profile reports "Dolby TrueHD + Dolby Atmos"
# directly - this is what a genuine direct-play file's probe result looks
# like.
ATMOS_TECHNICAL = {
    "filename": ATMOS_FILE,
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
    "dynamic_range": "Dolby Vision",
    "video_signal_source": "stream_metadata",
    "hdr": True,
    "dolby_vision": True,
    "hdr10_plus": False,
    "audio_codec": "Dolby TrueHD",
    "audio_profile": "Dolby TrueHD + Dolby Atmos",
    "audio_channels": "7.1",
    "audio_sample_rate": 48000,
    "audio_bitrate": None,
    "immersive_audio": "Dolby Atmos",
    "bitrate": 44278403,
}

controller = FakeController()
probe = FakeProbe(results={ATMOS_FILE: ATMOS_TECHNICAL})
requests = []
stops = []

provider = VlcPlaybackProvider(
    object(),
    requests.append,
    lambda: stops.append(True),
    controller=controller,
    probe=probe,
    poll_seconds=0.01,
)

assert provider.is_available() is True

provider.start()
time.sleep(0.05)
assert requests == []

controller.payload = DIRECT_PAYLOAD

assert wait_for(lambda: len(requests) == 1)
request = requests[0]

assert probe.calls == [ATMOS_FILE]
assert request.source == "VLC"
assert request.playback_client == "VLC"
assert request.title == "A Movie"
assert request.filename == ATMOS_FILE
assert request.resolution == "3840x2160"
assert request.fps == 23.976
assert request.hdr is True
assert request.dolby_vision is True
assert request.dynamic_range == "Dolby Vision"
assert request.video_codec == "hevc"
assert request.audio_codec == "Dolby TrueHD"
assert request.audio_channels == "7.1"
assert request.immersive_audio == "Dolby Atmos"

print(
    "✓ A probed file reports real frame rate, HDR and Atmos - "
    "confirmed data, not values VLC's own API can provide"
)

# Same file, unchanged - must not fire a second time.
time.sleep(0.05)
assert len(requests) == 1

print("✓ An unchanged now-playing file does not repeat")

controller.payload = None

assert wait_for(lambda: stops == [True])
assert len(requests) == 1

print("✓ Playback ending restores Orion's cinema session")

provider.stop()

# A second provider covers the fallback path: the file can't be probed
# (a network share Orion can't reach), so VLC's own reported stream
# properties are used instead - and the fields VLC never actually
# provides must stay genuinely unknown.
UNPROBEABLE_FILE = "C:\\Media\\Movies\\another-movie.mkv"
FALLBACK_PAYLOAD = {
    "file": UNPROBEABLE_FILE,
    "title": "Another Movie",
    "video_stream": {
        "Type": "Video",
        "Codec": "h264",
        "Resolution": "1920x1080",
    },
    "audio_stream": {
        "Type": "Audio",
        "Codec": "ac3",
        "Channels": "6",
    },
}

fallback_controller = FakeController()
fallback_probe = FakeProbe(error=RuntimeError("FFprobe failed"))
fallback_requests = []

fallback_provider = VlcPlaybackProvider(
    object(),
    fallback_requests.append,
    lambda: None,
    controller=fallback_controller,
    probe=fallback_probe,
    poll_seconds=0.01,
)
fallback_provider.start()

fallback_controller.payload = FALLBACK_PAYLOAD

assert wait_for(lambda: len(fallback_requests) == 1)
fallback_request = fallback_requests[0]

assert fallback_request.title == "Another Movie"
assert fallback_request.video_codec == "h264"
assert fallback_request.resolution == "1920x1080"
assert fallback_request.audio_codec == "ac3"
assert fallback_request.audio_channels == "6"
# Never guessed when the probe fails and only VLC's own API is left.
assert fallback_request.fps is None
assert fallback_request.hdr is False
assert fallback_request.immersive_audio is None

print(
    "✓ When the real file can't be probed, VLC's own reported "
    "stream properties are used, and unavailable fields stay unknown"
)

fallback_provider.stop()

print()
print("✓ VLC playback provider test passed")
