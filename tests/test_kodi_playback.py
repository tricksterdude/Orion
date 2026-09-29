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


class FakeProbe:

    def __init__(self, results=None, error=None):

        self.results = results or {}
        self.error = error
        self.calls = []
        self.audio_requests = []

    def analyse(self, filename, audio_index=None, audio_codec=None):

        self.calls.append(filename)
        self.audio_requests.append((audio_index, audio_codec))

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
    "item": {
        "title": "A Movie",
        "type": "movie",
        "file": ATMOS_FILE,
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
    "audio_passthrough": True,
    "display_refresh_managed": True,
}

# Confirmed live against a real Atmos REMUX: ffprobe's own audio
# stream profile reports "Dolby TrueHD + Dolby Atmos" directly - this
# is what a genuine direct-play file's probe result looks like.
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

provider = KodiPlaybackProvider(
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
assert request.source == "Kodi"
assert request.playback_client == "Kodi"
assert request.title == "A Movie"
assert request.content_type == "movie"
assert KodiPlaybackProvider._request_from_technical(
    "Episode", ATMOS_TECHNICAL, content_type="episode"
).content_type == "episode"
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
assert request.audio_passthrough is True
assert request.display_refresh_managed is True

print(
    "✓ A probed file reports real frame rate, HDR and Atmos - "
    "confirmed data, not values Kodi's own API can provide"
)

# Same file, unchanged - must not fire a second time.
time.sleep(0.05)
assert len(requests) == 1

print("✓ An unchanged now-playing file does not repeat")

# Confirmed live (2026-09-29): switching Kodi's audio track over the
# mobile API changed the AVR's real reported format, but the same file
# path meant this was previously invisible here - the watch loop must
# also notice the selected audio stream itself changing, mid-file, the
# same gap already fixed for Plex, Emby and Jellyfin.
switched_payload = {
    **DIRECT_PAYLOAD,
    "properties": {
        **DIRECT_PAYLOAD["properties"],
        "currentaudiostream": {
            "index": 2,
            "codec": "dts",
            "channels": 6,
            "bitrate": 0,
            "samplerate": 0,
        },
    },
}
controller.payload = switched_payload

assert wait_for(lambda: len(requests) == 2)
assert probe.audio_requests[-1] == (2, "dts")

print(
    "✓ A mid-file audio-track switch is detected even though the file "
    "path stayed the same - the same gap already fixed for Plex, Emby "
    "and Jellyfin"
)

controller.payload = None

assert wait_for(lambda: stops == [True])
assert len(requests) == 2

print("✓ Playback ending restores Orion's cinema session")

provider.stop()

# A second provider covers the fallback path: the file can't be
# probed (a network share Orion can't reach, or a non-file source),
# so Kodi's own reported stream properties are used instead - and the
# fields Kodi never actually provides must stay genuinely unknown.
UNPROBEABLE_FILE = "C:\\Media\\Movies\\another-movie.mkv"
FALLBACK_PAYLOAD = {
    "item": {
        "title": "Another Movie",
        "file": UNPROBEABLE_FILE,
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
    "audio_passthrough": False,
    "display_refresh_managed": False,
}

fallback_controller = FakeController()
fallback_probe = FakeProbe(error=RuntimeError("FFprobe failed"))
fallback_requests = []

fallback_provider = KodiPlaybackProvider(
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
assert fallback_request.audio_codec == "ac3"
assert fallback_request.audio_channels == "6"
assert fallback_request.audio_bitrate == 448000
assert fallback_request.audio_sample_rate == 48000
assert fallback_request.audio_passthrough is False
assert fallback_request.display_refresh_managed is False
# Never guessed when the probe fails and only Kodi's own API is left.
assert fallback_request.fps is None
assert fallback_request.hdr is False
assert fallback_request.immersive_audio is None

print(
    "✓ When the real file can't be probed, Kodi's own reported "
    "stream properties are used, and unavailable fields stay unknown"
)

fallback_provider.stop()

# A file can hold several audio tracks. The probe must be told which one
# Kodi is really playing, but only when Kodi says so; otherwise the call is
# exactly the plain one it always was.
audio_probe = FakeProbe(results={ATMOS_FILE: ATMOS_TECHNICAL})
audio_provider = KodiPlaybackProvider(
    object(),
    lambda _request: None,
    lambda: None,
    controller=FakeController(),
    probe=audio_probe,
    poll_seconds=0.01,
)

audio_provider._request_from_payload(
    {
        "item": {"title": "A Movie", "file": ATMOS_FILE},
        "properties": {
            "currentaudiostream": {"index": 2, "codec": "dtshd_ma"},
        },
    }
)
audio_provider._request_from_payload(
    {
        "item": {"title": "A Movie", "file": ATMOS_FILE},
        "properties": {},
    }
)
audio_provider._request_from_payload(
    {
        "item": {"title": "A Movie", "file": ATMOS_FILE},
        "properties": {"currentaudiostream": {"index": True}},
    }
)

assert audio_probe.audio_requests == [
    (2, "dtshd_ma"),
    (None, None),
    (None, None),
]

print(
    "✓ The probe is told which audio track Kodi is playing, and is called "
    "exactly as before when Kodi does not say"
)

print()
print("✓ Kodi playback provider test passed")
