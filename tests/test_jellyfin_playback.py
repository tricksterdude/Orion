import time

from app.providers.playback.jellyfin import JellyfinPlaybackProvider


print("=" * 60)
print("JELLYFIN PLAYBACK PROVIDER TEST")
print("=" * 60)
print()


class FakeController:

    def __init__(
        self,
        configured=True,
        reachable=True,
        audio_passthrough=False,
    ):

        self.configured = configured
        self.reachable = reachable
        self.session = None
        self.audio_passthrough = audio_passthrough

    def is_configured(self):

        return self.configured

    def is_reachable(self):

        return self.reachable

    def now_playing(self):

        return self.session

    def audio_passthrough_configured(self):

        return self.audio_passthrough


def wait_for(predicate, timeout=2):

    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)

    return False


DIRECT_SESSION = {
    "Client": "Jellyfin Desktop",
    "NowPlayingItem": {
        "Id": "item-1",
        "Name": "A Movie",
        "Type": "Movie",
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
assert request.playback_client == "Jellyfin Desktop"
assert request.title == "A Movie"
assert request.content_type == "movie"
assert request.audio_passthrough is False
episode_session = {
    **DIRECT_SESSION,
    "NowPlayingItem": {
        **DIRECT_SESSION["NowPlayingItem"],
        "Type": "Episode",
    },
}
assert provider._request_from_session(
    episode_session
).content_type == "episode"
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

# Confirmed live (2026-09-29): switching Jellyfin's audio track over
# the mobile API changed the AVR's real reported format, but the same
# item id meant this was previously invisible here - the watch loop
# must also notice the selected audio stream itself changing,
# mid-file, the same gap already fixed for Plex and Emby.
switched_session = {
    **DIRECT_SESSION,
    "NowPlayingItem": {
        **DIRECT_SESSION["NowPlayingItem"],
        "MediaStreams": [
            DIRECT_SESSION["NowPlayingItem"]["MediaStreams"][0],
            {
                **DIRECT_SESSION["NowPlayingItem"]["MediaStreams"][1],
                "Index": 1,
            },
            {
                "Type": "Audio",
                "Index": 2,
                "Codec": "dts",
                "ChannelLayout": "7.1",
                "SampleRate": 48000,
                "BitRate": 4000000,
            },
        ],
    },
    "PlayState": {"AudioStreamIndex": 2},
}
controller.session = switched_session

assert wait_for(lambda: len(requests) == 2)
assert requests[1].audio_codec == "dts"
assert requests[1].immersive_audio is None

print(
    "✓ A mid-file audio-track switch is detected even though the item "
    "id stayed the same - the same gap already fixed for Plex and Emby"
)

controller.session = None

assert wait_for(lambda: stops == [True])
assert len(requests) == 2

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
        "IsAudioDirect": False,
        "Width": 1920,
        "Height": 1080,
        "VideoCodec": "h264",
        "AudioCodec": "aac",
        "AudioChannels": 6,
    },
}

controller.session = TRANSCODED_SESSION

assert wait_for(lambda: len(requests) == 3)
transcoded_request = requests[2]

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

# Confirmed live tonight: a real session with video passing through
# untouched (h264 source, already client-compatible) while its Dolby
# TrueHD + Atmos audio track was transcoded down to plain AAC for a
# browser that couldn't decode TrueHD. Video and audio direct-play
# status are independent - a session can have one without the other.
MIXED_SESSION = {
    "NowPlayingItem": {
        "Id": "item-3",
        "Name": "A Concert Film",
        "MediaStreams": [
            {
                "Type": "Video",
                "Width": 1920,
                "Height": 1080,
                "Codec": "h264",
                "RealFrameRate": 23.976,
                "VideoRange": "SDR",
            },
            {
                "Type": "Audio",
                "Index": 1,
                "Codec": "truehd",
                "ChannelLayout": "7.1",
                "AudioSpatialFormat": "DolbyAtmos",
            },
        ],
    },
    "PlayState": {"AudioStreamIndex": 1},
    "TranscodingInfo": {
        "IsVideoDirect": True,
        "IsAudioDirect": False,
        "AudioCodec": "aac",
        "AudioChannels": 6,
    },
}

controller.session = MIXED_SESSION

assert wait_for(lambda: len(requests) == 4)
mixed_request = requests[3]

# Video came straight from the source, since IsVideoDirect is true.
assert mixed_request.resolution == "1920x1080"
assert mixed_request.video_codec == "h264"
# Audio did not: the real output is transcoded AAC, not TrueHD+Atmos,
# even though the source track (and its AudioSpatialFormat) says so.
assert mixed_request.audio_codec == "aac"
assert mixed_request.audio_channels == "6"
assert mixed_request.immersive_audio is None

print(
    "✓ Video and audio direct-play are judged independently - a "
    "transcoded audio track is never reported as Atmos just because "
    "the untouched video track's session says video is direct"
)

provider.stop()

multi_track_streams = [
    {
        "Type": "Audio",
        "Index": 1,
        "Codec": "truehd",
        "AudioSpatialFormat": "DolbyAtmos",
    },
    {
        "Type": "Audio",
        "Index": 2,
        "Codec": "dts",
        "AudioSpatialFormat": "DTSX",
    },
]

selected_second = JellyfinPlaybackProvider._selected_audio_stream(
    multi_track_streams,
    2,
)
assert selected_second["Codec"] == "dts"

selected_first = JellyfinPlaybackProvider._selected_audio_stream(
    multi_track_streams,
    1,
)
assert selected_first["Codec"] == "truehd"

# No PlayState.AudioStreamIndex at all - fall back to the first
# audio track rather than finding nothing.
selected_fallback = JellyfinPlaybackProvider._selected_audio_stream(
    multi_track_streams,
    None,
)
assert selected_fallback["Codec"] == "truehd"

print(
    "✓ The actually-selected audio track is used, not whichever "
    "track happens to be listed first"
)

# Jellyfin Media Player (the stable 1.12.0 client) replaces the
# retired Jellyfin Desktop prerelease for HDMI passthrough playback.
# A transition to a different client afterwards must be reported
# accurately too, not left stuck on the previous session's value.
client_controller = FakeController()
client_requests = []

client_provider = JellyfinPlaybackProvider(
    object(),
    client_requests.append,
    lambda: None,
    controller=client_controller,
    poll_seconds=0.01,
)
client_provider.start()

MEDIA_PLAYER_SESSION = {
    "Client": "Jellyfin Media Player",
    "NowPlayingItem": {
        "Id": "item-4",
        "Name": "A Movie",
        "MediaStreams": [
            {
                "Type": "Video",
                "Width": 1920,
                "Height": 1080,
                "Codec": "h264",
                "RealFrameRate": 23.976,
                "VideoRange": "SDR",
            },
            {
                "Type": "Audio",
                "Codec": "truehd",
                "ChannelLayout": "7.1",
                "AudioSpatialFormat": "DolbyAtmos",
            },
        ],
    },
}

client_controller.session = MEDIA_PLAYER_SESSION

assert wait_for(lambda: len(client_requests) == 1)
assert (
    client_requests[0].playback_client
    == "Jellyfin Media Player"
)

WEB_SESSION = {
    "Client": "Jellyfin Web",
    "NowPlayingItem": {
        "Id": "item-5",
        "Name": "Another Movie",
        "MediaStreams": [
            {
                "Type": "Video",
                "Width": 1920,
                "Height": 1080,
                "Codec": "h264",
                "RealFrameRate": 23.976,
                "VideoRange": "SDR",
            },
            {
                "Type": "Audio",
                "Codec": "aac",
                "ChannelLayout": "2.0",
            },
        ],
    },
}

client_controller.session = WEB_SESSION

assert wait_for(lambda: len(client_requests) == 2)
assert client_requests[1].playback_client == "Jellyfin Web"

print(
    "✓ Jellyfin Media Player is reported accurately, and a "
    "transition to a different client updates it correctly"
)

# Real tester finding (2026-09-20): a Jellyfin Media Player on default
# settings sent plain stereo while StreamGaffer assumed it was managing
# immersive audio, purely from the client name. audio_passthrough is
# now sourced from the controller's own Setup-confirmed toggle
# (JellyfinController.audio_passthrough_configured()), never guessed.
passthrough_controller = FakeController(audio_passthrough=True)
passthrough_provider = JellyfinPlaybackProvider(
    object(),
    lambda request: None,
    lambda: None,
    controller=passthrough_controller,
    poll_seconds=0.01,
)
passthrough_request = passthrough_provider._request_from_session(
    MEDIA_PLAYER_SESSION
)

assert passthrough_request.audio_passthrough is True

print(
    "✓ audio_passthrough reflects the controller's own Setup-confirmed "
    "toggle, not a guess from the client name"
)

print()
print("✓ Jellyfin playback provider test passed")
