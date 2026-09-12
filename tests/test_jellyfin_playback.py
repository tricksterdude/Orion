import time

from app.providers.playback.jellyfin import JellyfinPlaybackProvider


print("=" * 60)
print("JELLYFIN PLAYBACK PROVIDER TEST")
print("=" * 60)
print()


class FakeController:

    def __init__(self, configured=True, reachable=True):

        self.configured = configured
        self.reachable = reachable
        self.session = None

    def is_configured(self):

        return self.configured

    def is_reachable(self):

        return self.reachable

    def now_playing(self):

        return self.session


def wait_for(predicate, timeout=2):

    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)

    return False


DIRECT_SESSION = {
    "NowPlayingItem": {
        "Id": "item-1",
        "Name": "A Movie",
        "Path": "/media/movies/a-movie.mkv",
        # Confirmed live against a real Jellyfin server: the Sessions
        # API reports MediaStreams directly on the item, unlike Items,
        # which nests them under MediaSources. No MediaSources field
        # is present here at all.
        "MediaStreams": [
            {
                "Type": "Video",
                "Width": 3840,
                "Height": 2160,
                "Codec": "hevc",
                "RealFrameRate": 23.976,
                "VideoRange": "HDR",
                "VideoRangeType": "DOVIWithHDR10",
                "PixelFormat": "yuv420p10le",
                "BitDepth": 10,
                "ChromaSubsampling": "4:2:0",
                "ColorSpace": "bt2020nc",
                "ColorTransfer": "smpte2084",
                "ColorPrimaries": "bt2020",
                "BitRate": 25000000,
            },
            {
                "Type": "Audio",
                "Codec": "eac3",
                "ChannelLayout": "5.1",
                "SampleRate": 48000,
                "BitRate": 192000,
                "AudioSpatialFormat": "DolbyAtmos",
            },
        ],
    }
}

controller = FakeController()
requests = []
stops = []

provider = JellyfinPlaybackProvider(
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

controller.session = DIRECT_SESSION

assert wait_for(lambda: len(requests) == 1)
request = requests[0]

assert request.source == "Jellyfin"
assert request.title == "A Movie"
assert request.resolution == "3840x2160"
assert request.fps == 23.976
assert request.hdr is True
assert request.dolby_vision is True
assert request.dynamic_range == "Dolby Vision"
assert request.video_codec == "hevc"
assert request.audio_codec == "eac3"
assert request.audio_channels == "5.1"
assert request.immersive_audio == "Dolby Atmos"

print("✓ A direct-play session is converted into cinema metadata")

# Same item, unchanged - must not fire a second time.
time.sleep(0.05)
assert len(requests) == 1

print("✓ An unchanged now-playing item does not repeat")

controller.session = None

assert wait_for(lambda: stops == [True])
assert len(requests) == 1

print("✓ Playback ending restores Orion's cinema session")

TRANSCODED_SESSION = {
    "NowPlayingItem": {
        "Id": "item-2",
        "Name": "Another Movie",
        "MediaStreams": [
            {
                "Type": "Video",
                "Width": 3840,
                "Height": 2160,
                "Codec": "vc1",
                "RealFrameRate": 23.976,
                "VideoRange": "SDR",
            },
            {
                "Type": "Audio",
                "Codec": "truehd",
                "Channels": 6,
            },
        ],
    },
    "TranscodingInfo": {
        "IsVideoDirect": False,
        "Width": 1920,
        "Height": 1080,
        "VideoCodec": "h264",
        "AudioCodec": "aac",
    },
}

controller.session = TRANSCODED_SESSION

assert wait_for(lambda: len(requests) == 2)
transcoded_request = requests[1]

assert transcoded_request.resolution == "1920x1080"
assert transcoded_request.video_codec == "h264"
assert transcoded_request.audio_codec == "aac"
# Frame rate is never trusted from TranscodingInfo - only the source.
assert transcoded_request.fps == 23.976
assert transcoded_request.audio_channels == "6"
# No AudioSpatialFormat at all (as with Jellyfin's real "None" case)
# must never be mistaken for an immersive format.
assert transcoded_request.immersive_audio is None

print(
    "✓ A transcoded session reports what's actually reaching the "
    "screen, except frame rate, taken from the source"
)
print(
    "✓ A plain track is never mistaken for an immersive audio format"
)

provider.stop()

print()
print("✓ Jellyfin playback provider test passed")
