from app.mpv_controller import (
    MpvAccessDeniedError,
    MpvConfigurationError,
    MpvController,
    MpvIpcError,
)


print("=" * 60)
print("MPV CONTROLLER TEST")
print("=" * 60)
print()


class MemoryConfiguration:

    def __init__(self, pipe):

        self.pipe = pipe

    def read(self, kind):

        assert kind == "media"
        return {"playback": {"mpv_ipc": self.pipe}}


class FakeClient:

    def __init__(self, responses):

        self.responses = responses

    def __enter__(self):

        return self

    def __exit__(self, exc_type, exc, traceback):

        return False

    def request(self, command):

        name = command[1]
        if name not in self.responses:
            raise KeyError(name)
        return self.responses[name]


def opener_for(responses):

    def opener(_name):

        return FakeClient(responses)

    return opener


assert MpvController.validate_pipe("") == ""
assert MpvController.validate_pipe(r"\\.\pipe\mpv") == r"\\.\pipe\mpv"

try:
    MpvController.validate_pipe(r"C:\mpv.exe")
    raise AssertionError("a file path was accepted")
except MpvConfigurationError:
    pass

empty = MpvController(configuration=MemoryConfiguration(""))
assert empty.is_configured() is False
assert empty.now_playing() is None

playing = {
    "idle-active": False,
    "path": r"C:\Media\Movies\a-movie.mkv",
    "media-title": "A Movie",
    "filename": "a-movie.mkv",
    "container-fps": 23.976,
    "video-params": {"w": 3840, "h": 2160, "gamma": "pq"},
    "current-tracks": {
        "video": {"codec": "hevc", "dolby-vision-profile": None},
        "audio": {"codec": "truehd", "demux-channel-count": 8},
    },
    "track-list": [
        {
            "id": 1,
            "type": "audio",
            "codec": "truehd",
            "selected": True,
            "ff-index": 1,
        }
    ],
}
configured = MpvController(
    configuration=MemoryConfiguration(r"\\.\pipe\mpv"),
    opener=opener_for(playing),
)
snapshot = configured.now_playing()
assert snapshot["path"].endswith("a-movie.mkv")
assert snapshot["title"] == "A Movie"
assert snapshot["fps"] == 23.976
assert snapshot["video"]["gamma"] == "pq"
assert snapshot["track_list"][0]["codec"] == "truehd"

class MissingTracks(FakeClient):

    def request(self, command):

        if command[1] == "current-tracks":
            raise MpvIpcError("property unavailable")

        return super().request(command)

def opener_missing(responses):

    def opener(_name):

        return MissingTracks(responses)

    return opener

missing = MpvController(
    configuration=MemoryConfiguration(r"\\.\pipe\mpv"),
    opener=opener_missing(playing),
)
assert missing.now_playing()["title"] == "A Movie"

idle = MpvController(
    configuration=MemoryConfiguration(r"\\.\pipe\mpv"),
    opener=opener_for({"idle-active": True}),
)
assert idle.now_playing() is None

print("mpv pipe names are checked and playback is read from the pipe")


class DeniedClient:

    def __enter__(self):
        raise MpvAccessDeniedError("integrity mismatch")

    def __exit__(self, exc_type, exc, traceback):
        return False


def denied_opener(_name):
    return DeniedClient()


class FakeBridge:

    def __init__(self, responses):
        self.responses = responses
        self.requested = []

    def request(self, op):
        self.requested.append(op)
        return self.responses[op]


bridge = FakeBridge({"is_reachable": True, "now_playing": {"path": "a.mkv"}})
elevated = MpvController(
    configuration=MemoryConfiguration(r"\\.\pipe\mpv"),
    opener=denied_opener,
    elevated_bridge=bridge,
)
assert elevated.is_reachable() is True
assert elevated.now_playing() == {"path": "a.mkv"}
assert bridge.requested == ["is_reachable", "now_playing"]

print(
    "✓ A Mandatory Integrity Control mismatch falls back to the "
    "elevated detection helper"
)


class MissingPipeClient(FakeClient):

    def __enter__(self):
        raise MpvIpcError("mpv is not listening on that pipe.")


def missing_opener(_name):
    return MissingPipeClient({})


class UnusedBridge:

    def request(self, op):
        raise AssertionError(
            "the elevated bridge must not be used when mpv simply "
            "isn't running"
        )


not_running = MpvController(
    configuration=MemoryConfiguration(r"\\.\pipe\mpv"),
    opener=missing_opener,
    elevated_bridge=UnusedBridge(),
)
assert not_running.is_reachable() is False
assert not_running.now_playing() is None

print(
    "✓ Any other failure (mpv simply isn't running) is reported as "
    "before, without ever invoking the elevated helper"
)

print()
print("mpv controller test passed")
