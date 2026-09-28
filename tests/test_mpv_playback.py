import time

from app.providers.playback.mpv import MpvPlaybackProvider


print("=" * 60)
print("MPV PLAYBACK PROVIDER TEST")
print("=" * 60)
print()


class FakeController:

    def __init__(self):

        self.payload = None
        self.configured = True
        self.reachable = True

    def is_configured(self):

        return self.configured

    def is_reachable(self):

        return self.reachable

    def now_playing(self):

        return self.payload


class FakeProbe:

    def __init__(self, result):

        self.result = result
        self.calls = []

    def analyse(self, filename, audio_index=None, audio_codec=None):

        self.calls.append((filename, audio_index, audio_codec))
        return self.result


def wait_for(predicate, timeout=2):

    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)

    return False


MOVIE = r"C:\Media\Movies\a-movie.mkv"
controller = FakeController()
probe = FakeProbe(
    {
        "filename": MOVIE,
        "width": 3840,
        "height": 2160,
        "fps": 23.976,
        "hdr": True,
        "dolby_vision": False,
        "codec": "hevc",
        "audio_codec": "truehd",
        "immersive_audio": "Dolby Atmos",
    }
)
started = []
stopped = []
provider = MpvPlaybackProvider(
    session=None,
    on_playback=started.append,
    on_stopped=lambda: stopped.append(True),
    controller=controller,
    probe=probe,
    poll_seconds=0.05,
)

assert provider.is_available() is True
provider.start()
controller.payload = {
    "path": MOVIE,
    "title": "A Movie",
    "filename": "a-movie.mkv",
    "fps": 23.976,
    "video": {},
    "tracks": {"audio": {"id": 2, "codec": "truehd"}},
    "track_list": [
        {
            "id": 1,
            "type": "audio",
            "codec": "ac3",
            "selected": False,
            "ff-index": 1,
        },
        {
            "id": 2,
            "type": "audio",
            "codec": "truehd",
            "selected": True,
            "ff-index": 2,
        },
    ],
}
assert wait_for(lambda: started)
request = started[0]
assert request.source == "mpv"
assert request.playback_client == "mpv"
assert request.title == "A Movie"
assert request.fps == 23.976
assert request.hdr is True
assert request.immersive_audio == "Dolby Atmos"
assert probe.calls == [(MOVIE, 1, "truehd")]

controller.payload["track_list"][0]["selected"] = True
controller.payload["track_list"][1]["selected"] = False
controller.payload["tracks"] = {"audio": {"id": 1, "codec": "ac3"}}
assert wait_for(lambda: len(started) == 2)
assert probe.calls[1] == (MOVIE, 0, "ac3")
assert stopped == []

controller.payload = None
assert wait_for(lambda: stopped)
provider.stop()

print(
    "✓ A playback loss that stays empty across multiple polls is "
    "treated as a real stop"
)


class BlipController:
    # mpv genuinely reports no selected audio track for a moment during
    # an in-file track switch, not just when playback actually stops -
    # this simulates that one-poll blip: the third poll returns nothing,
    # every other poll returns the same steady payload.

    def __init__(self, steady_payload):

        self.steady_payload = steady_payload
        self.calls = 0
        self.configured = True
        self.reachable = True

    def is_configured(self):

        return self.configured

    def is_reachable(self):

        return self.reachable

    def now_playing(self):

        self.calls += 1
        return None if self.calls == 3 else self.steady_payload


blip_payload = {
    "path": MOVIE,
    "title": "A Movie",
    "filename": "a-movie.mkv",
    "fps": 23.976,
    "video": {},
    "tracks": {"audio": {"id": 1, "codec": "truehd"}},
    "track_list": [
        {
            "id": 1,
            "type": "audio",
            "codec": "truehd",
            "selected": True,
            "ff-index": 1,
        },
    ],
}
blip_controller = BlipController(blip_payload)
blip_started = []
blip_stopped = []
blip_provider = MpvPlaybackProvider(
    session=None,
    on_playback=blip_started.append,
    on_stopped=lambda: blip_stopped.append(True),
    controller=blip_controller,
    probe=FakeProbe(probe.result),
    poll_seconds=0.05,
)
blip_provider.start()

assert wait_for(lambda: blip_controller.calls >= 8)
assert blip_stopped == []

blip_provider.stop()

print(
    "✓ A single momentary empty poll mid-switch is not mistaken for a "
    "real stop, so it can't trigger the runtime's stop-grace delay"
)

fallback = []
blind = MpvPlaybackProvider(
    session=None,
    on_playback=fallback.append,
    controller=FakeController(),
    probe=FakeProbe(None),
    poll_seconds=0.05,
)
blind.controller.payload = {
    "path": "https://example.invalid/stream",
    "title": "Stream",
    "filename": "stream",
    "fps": 24,
    "video": {
        "w": 1920,
        "h": 1080,
        "gamma": "pq",
        "pixelformat": "yuv420p10",
    },
    "tracks": {
        "video": {"codec": "hevc", "dolby-vision-profile": 8},
        "audio": {"codec": "eac3", "demux-channel-count": 6},
    },
}
blind.start()
assert wait_for(lambda: fallback)
stream = fallback[0]
assert stream.resolution == "1920x1080"
assert stream.fps == 24
assert stream.hdr is True
assert stream.dolby_vision is True
assert stream.audio_codec == "eac3"
blind.stop()

print("A local mpv file is inspected, and a stream uses mpv's own details")
print()
print("mpv playback provider test passed")
