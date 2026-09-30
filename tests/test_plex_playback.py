import time

from app.providers.playback.plex import PlexPlaybackProvider


print("=" * 60)
print("PLEX PLAYBACK PROVIDER TEST")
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
    "title": "A Movie",
    "type": "movie",
    "sessionKey": "1",
    "Player": {"product": "Plex Web", "device": "Chrome"},
    "Media": [
        {
            "width": 3840,
            "height": 2160,
            # Confirmed live: this coarse text label ("24p", "PAL")
            # must never be read for fps - only the stream's own
            # numeric "frameRate" is real.
            "videoFrameRate": "24p",
            "bitrate": 25000,
            "videoResolution": "4k",
            "Part": [
                {
                    "file": "/media/movies/a-movie.mkv",
                    "Stream": [
                        {
                            "streamType": 1,
                            "codec": "hevc",
                            "frameRate": 23.976,
                            "colorTrc": "smpte2084",
                            "chromaSubsampling": "4:2:0",
                            "bitDepth": 10,
                            "colorSpace": "bt2020nc",
                            "colorPrimaries": "bt2020",
                            "DOVIPresent": True,
                        },
                        {
                            "streamType": 2,
                            "codec": "eac3",
                            "channels": 6,
                            "samplingRate": 48000,
                            "bitrate": 192,
                            # Confirmed live: Plex's audioProfile is
                            # free text combining codec and immersive
                            # format together, not a clean enum.
                            "audioProfile": "dolby truehd + dolby atmos",
                        },
                    ],
                }
            ],
        }
    ],
}

controller = FakeController()
requests = []
stops = []

provider = PlexPlaybackProvider(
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

assert request.source == "Plex"
assert request.playback_client == "Plex Web"
assert request.title == "A Movie"
assert request.content_type == "movie"
assert PlexPlaybackProvider._request_from_session({
    **DIRECT_SESSION, "type": "episode"
}).content_type == "episode"
assert request.resolution == "3840x2160"
assert request.fps == 23.976
assert request.hdr is True
assert request.dolby_vision is True
assert request.dynamic_range == "Dolby Vision"
assert request.video_codec == "hevc"
assert request.audio_codec == "eac3"
assert request.audio_channels == "6"
assert request.immersive_audio == "Dolby Atmos"

print("✓ A direct-play session is converted into cinema metadata")

# Same session key, unchanged - must not fire a second time.
time.sleep(0.05)
assert len(requests) == 1

print("✓ An unchanged now-playing session does not repeat")

controller.session = None

assert wait_for(lambda: stops == [True])
assert len(requests) == 1

print("✓ Playback ending restores Orion's cinema session")

TRANSCODED_SESSION = {
    "title": "Another Movie",
    "sessionKey": "2",
    "Player": {"product": "Plex for Windows", "device": "HTPC"},
    "Media": [
        {
            "width": 3840,
            "height": 2160,
            "videoFrameRate": 23.976,
            "Part": [
                {
                    "file": "/media/movies/another-movie.mkv",
                    "Stream": [
                        {
                            "streamType": 1,
                            "codec": "vc1",
                            "colorTrc": "bt709",
                        },
                        {
                            "streamType": 2,
                            "codec": "truehd",
                            "channels": 6,
                        },
                    ],
                }
            ],
        }
    ],
    "TranscodeSession": {
        "videoDecision": "transcode",
        "audioDecision": "transcode",
        "videoCodec": "h264",
        "audioCodec": "aac",
        "audioChannels": 6,
    },
}

controller.session = TRANSCODED_SESSION

assert wait_for(lambda: len(requests) == 2)
transcoded_request = requests[1]

assert transcoded_request.video_codec == "h264"
assert transcoded_request.audio_codec == "aac"
assert transcoded_request.audio_channels == "6"
# No audioProfile at all on the transcode target must never be
# mistaken for an immersive format.
assert transcoded_request.immersive_audio is None

print(
    "✓ A transcoded session reports what's actually reaching the "
    "screen"
)
print(
    "✓ A plain track is never mistaken for an immersive audio format"
)

# Confirmed live: for a genuine direct-play session, Plex only puts
# "audioProfile" on the outer Media object - the per-stream field
# stays empty even though the track really does carry Atmos. Without
# checking Media as a fallback (only when audio is confirmed direct),
# this would silently miss every real direct-play Atmos session.
DIRECT_PLAY_NO_STREAM_PROFILE_SESSION = {
    "title": "A Third Movie",
    "sessionKey": "3",
    "Player": {"product": "Plex for Windows", "device": "HTPC"},
    "Media": [
        {
            "width": 3840,
            "height": 2160,
            "videoFrameRate": 23.976,
            "audioProfile": "dolby truehd + dolby atmos",
            "Part": [
                {
                    "file": "/media/movies/a-third-movie.mkv",
                    "decision": "directplay",
                    "Stream": [
                        {
                            "streamType": 1,
                            "codec": "hevc",
                        },
                        {
                            "streamType": 2,
                            "codec": "truehd",
                            "channels": 8,
                            # No audioProfile here - confirmed real
                            # Plex behaviour for direct play.
                        },
                    ],
                }
            ],
        }
    ],
}

controller.session = DIRECT_PLAY_NO_STREAM_PROFILE_SESSION

assert wait_for(lambda: len(requests) == 3)
direct_play_request = requests[2]

assert direct_play_request.audio_codec == "truehd"
assert direct_play_request.immersive_audio == "Dolby Atmos"

print(
    "✓ A direct-play session's Atmos is detected from Media even when "
    "Plex leaves the per-stream audioProfile empty"
)

provider.stop()

# Plex's own Stream.selected flag (documented in its real API, "1" for
# the active stream), not list order, is what actually says which audio
# track is playing - a file's stream order has no guaranteed relationship
# to which one is selected.
MULTI_TRACK_SESSION = {
    "title": "A Fourth Movie",
    "sessionKey": "4",
    "Player": {"product": "Plex for Windows", "device": "HTPC"},
    "Media": [
        {
            "width": 3840,
            "height": 2160,
            "videoFrameRate": 23.976,
            "Part": [
                {
                    "file": "/media/movies/a-fourth-movie.mkv",
                    "Stream": [
                        {"streamType": 1, "codec": "hevc"},
                        {
                            "id": "101",
                            "streamType": 2,
                            "codec": "eac3",
                            "channels": 6,
                        },
                        {
                            "id": "102",
                            "streamType": 2,
                            "codec": "truehd",
                            "channels": 8,
                            "audioProfile": "dolby truehd + dolby atmos",
                            "selected": 1,
                        },
                    ],
                }
            ],
        }
    ],
}

second_controller = FakeController()
second_requests = []
second_provider = PlexPlaybackProvider(
    object(),
    second_requests.append,
    lambda: None,
    controller=second_controller,
    poll_seconds=0.01,
)
second_provider.start()
second_controller.session = MULTI_TRACK_SESSION

assert wait_for(lambda: len(second_requests) == 1)
selected_request = second_requests[0]

assert selected_request.audio_codec == "truehd"
assert selected_request.immersive_audio == "Dolby Atmos"

print(
    "✓ The Stream marked selected is used, not just the first audio "
    "stream in the file's list"
)

# Confirmed live: switching audio tracks mid-file leaves Plex's own
# sessionKey unchanged, so a fix that only keys on sessionKey would never
# see this - it must also key on which stream is now selected.
TRACK_SWITCHED_SESSION = {
    **MULTI_TRACK_SESSION,
    "Media": [
        {
            **MULTI_TRACK_SESSION["Media"][0],
            "Part": [
                {
                    "file": "/media/movies/a-fourth-movie.mkv",
                    "Stream": [
                        {"streamType": 1, "codec": "hevc"},
                        {
                            "id": "101",
                            "streamType": 2,
                            "codec": "eac3",
                            "channels": 6,
                            "selected": 1,
                        },
                        {
                            "id": "102",
                            "streamType": 2,
                            "codec": "truehd",
                            "channels": 8,
                            "audioProfile": "dolby truehd + dolby atmos",
                        },
                    ],
                }
            ],
        }
    ],
}

second_controller.session = TRACK_SWITCHED_SESSION

assert wait_for(lambda: len(second_requests) == 2)
switched_request = second_requests[1]

assert switched_request.audio_codec == "eac3"
assert switched_request.immersive_audio is None

print(
    "✓ Switching the selected audio track mid-file (same sessionKey) "
    "is detected and refreshes the metadata"
)

second_provider.stop()

# --- Multi-version library item: the session's Media array can list
# every version, not just the one actually playing - Plex marks the
# real one with "selected", same as it already does for streams. ---

MULTI_VERSION_SESSION = {
    "title": "A Movie",
    "type": "movie",
    "sessionKey": "9",
    "Player": {"product": "Plex Web", "device": "Chrome"},
    "Media": [
        {
            "width": 1920,
            "height": 1080,
            "videoResolution": "1080p",
            "Part": [{"file": "/media/movies/a-movie-1080p.mkv"}],
        },
        {
            "width": 3840,
            "height": 2160,
            "videoResolution": "4k",
            "selected": "1",
            "Part": [{"file": "/media/movies/a-movie-4k.mkv"}],
        },
    ],
}

multi_version_request = PlexPlaybackProvider._request_from_session(
    MULTI_VERSION_SESSION
)

assert multi_version_request.resolution == "3840x2160"
assert multi_version_request.filename == "/media/movies/a-movie-4k.mkv"

print(
    "✓ A merged multi-version item reports the version Plex marked "
    "selected, not just whichever one happens to be listed first"
)

# The safe fallback when nothing is marked selected (e.g. an older
# Plex Media Server that doesn't send the flag) is still the first
# entry, matching the existing behaviour for a single-version item.
UNMARKED_SESSION = {
    **MULTI_VERSION_SESSION,
    "Media": [
        {**media, "selected": None}
        for media in MULTI_VERSION_SESSION["Media"]
    ],
}

unmarked_request = PlexPlaybackProvider._request_from_session(
    UNMARKED_SESSION
)

assert unmarked_request.resolution == "1920x1080"

print(
    "✓ With nothing marked selected, the first Media entry is still "
    "used as a safe fallback"
)

print()
print("✓ Plex playback provider test passed")
