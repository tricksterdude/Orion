import time

from app.providers.playback.kodi import KodiPlaybackProvider


print("=" * 60)
print("KODI PLAYBACK PROVIDER TEST")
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


def wait_for(predicate, timeout=2):

    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)

    return False


DIRECT_PAYLOAD = {
    "item": {
        "title": "A Movie",
        "file": "C:\\Media\\Movies\\a-movie.mkv",
    },
    "properties": {
        "currentvideostream": {
            "codec": "hevc",
            "width": 3840,
            "height": 2160,
        },
        "currentaudiostream": {
            "codec": "truehd",
            "channels": 8,
            "bitrate": 0,
            "samplerate": 0,
        },
    },
}

controller = FakeController()
requests = []
stops = []

provider = KodiPlaybackProvider(
    object(),
    requests.append,
    lambda: stops.append(True),
    controller=controller,
    poll_seconds=0.01,
)

assert provider.is_available() is True

provider.start()
time.sleep(0.05)
assert requests == []

controller.payload = DIRECT_PAYLOAD

assert wait_for(lambda: len(requests) == 1)
request = requests[0]

assert request.source == "Kodi"
assert request.playback_client == "Kodi"
assert request.title == "A Movie"
assert request.filename == "C:\\Media\\Movies\\a-movie.mkv"
assert request.resolution == "3840x2160"
assert request.video_codec == "hevc"
assert request.audio_codec == "truehd"
assert request.audio_channels == "8"
# Kodi never confirms Atmos/DTS:X presence, and a real REMUX file's
# lossless bitrate/sample rate are routinely unreported as zero - both
# must come through as genuinely unknown, not a guessed value.
assert request.immersive_audio is None
assert request.audio_bitrate is None
assert request.audio_sample_rate is None
# Kodi never exposes frame rate or HDR type at all - never guessed.
assert request.fps is None
assert request.hdr is False

print(
    "✓ A playing item is converted into cinema metadata without "
    "claiming fields Kodi never actually reports"
)

# Same file, unchanged - must not fire a second time.
time.sleep(0.05)
assert len(requests) == 1

print("✓ An unchanged now-playing file does not repeat")

controller.payload = None

assert wait_for(lambda: stops == [True])
assert len(requests) == 1

print("✓ Playback ending restores Orion's cinema session")

DIFFERENT_FILE_PAYLOAD = {
    "item": {
        "title": "Another Movie",
        "file": "C:\\Media\\Movies\\another-movie.mkv",
    },
    "properties": {
        "currentvideostream": {
            "codec": "h264",
            "width": 1920,
            "height": 1080,
        },
        "currentaudiostream": {
            "codec": "ac3",
            "channels": 6,
            "bitrate": 448000,
            "samplerate": 48000,
        },
    },
}

controller.payload = DIFFERENT_FILE_PAYLOAD

assert wait_for(lambda: len(requests) == 2)
second_request = requests[1]

assert second_request.title == "Another Movie"
assert second_request.audio_codec == "ac3"
assert second_request.audio_bitrate == 448000
assert second_request.audio_sample_rate == 48000

print(
    "✓ A real reported bitrate and sample rate are used when Kodi "
    "actually provides them"
)

provider.stop()

print()
print("✓ Kodi playback provider test passed")
