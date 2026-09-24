from app.providers.playback.potplayer import PotPlayerPlaybackProvider


print("POTPLAYER PLAYBACK PROVIDER TEST")
print("===============================")


class Controller:
    def is_configured(self):
        return True

    def is_reachable(self):
        return True


class Probe:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def analyse(self, path):
        self.calls.append(path)
        if self.error:
            raise self.error
        return self.result


payload = {
    "file": "Film.mkv",
    "path": r"C:\Media\Film.mkv",
    "display_refresh_managed": True,
    "audio_passthrough": True,
}
technical = {
    "width": 3840,
    "height": 2160,
    "fps": 23.976,
    "hdr": True,
    "codec": "hevc",
    "audio_codec": "DTS-HD Master Audio",
    "audio_channels": "7.1",
}
probe = Probe(technical)
provider = PotPlayerPlaybackProvider(
    object(),
    controller=Controller(),
    probe=probe,
)
request = provider._request_from_payload(payload)

assert provider.is_available() is True
assert probe.calls == [payload["path"]]
assert request.source == "PotPlayer"
assert request.playback_client == "PotPlayer"
assert request.resolution == "3840x2160"
assert request.audio_codec == "DTS-HD Master Audio"
assert request.display_refresh_managed is True
assert request.audio_passthrough is True
print("✓ PotPlayer local files use the existing technical probe")

fallback = PotPlayerPlaybackProvider(
    object(),
    controller=Controller(),
    probe=Probe(error=RuntimeError("ffprobe failed")),
)
request = fallback._request_from_payload(payload)
assert request.filename == payload["path"]
assert request.fps is None
assert request.audio_codec is None
print("✓ Probe failures stay unknown instead of guessing")

assert "selected_audio" not in payload
print("✓ No selected audio track is invented from the unofficial protocol")

events = []
provider = PotPlayerPlaybackProvider(
    object(),
    on_playback=lambda request: events.append(("play", request.filename)),
    on_stopped=lambda: events.append(("stop", None)),
    controller=Controller(),
    probe=Probe(technical),
)
provider._handle_payload(payload)
provider._handle_payload(None)
provider._handle_payload(payload)
assert events == [("play", payload["path"])]
assert provider._playing_key == payload["path"]
print("✓ A transient stopped pulse during an audio-track rebuild is ignored")

for _ in range(provider.STOP_CONFIRM_POLLS):
    provider._handle_payload(None)
assert events == [("play", payload["path"]), ("stop", None)]
assert provider._playing_key is None
print("✓ A sustained inactive state still emits exactly one stop")
