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


class QuitTrackingClient:

    def __init__(self, succeed=True):
        self.succeed = succeed
        self.sent = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def request(self, command):
        self.sent.append(command)
        if not self.succeed:
            raise MpvIpcError("mpv did not answer.")
        return "success"


quit_client = QuitTrackingClient()
closeable = MpvController(
    configuration=MemoryConfiguration(r"\\.\pipe\mpv"),
    opener=lambda _name: quit_client,
)
assert closeable.close() is True
assert quit_client.sent == [["quit"]]

print(
    "✓ close() sends mpv's own real IPC quit command, the same "
    "channel already used to read status - not a process kill, so "
    "the save-position-on-quit resume this session confirmed "
    "actually working stays intact"
)

not_configured_close = MpvController(
    configuration=MemoryConfiguration("")
)
assert not_configured_close.close() is False

print("✓ close() on an unconfigured mpv pipe is refused plainly, not a crash")

failing_quit_client = QuitTrackingClient(succeed=False)
failing_close = MpvController(
    configuration=MemoryConfiguration(r"\\.\pipe\mpv"),
    opener=lambda _name: failing_quit_client,
)
assert failing_close.close() is False

print(
    "✓ A quit command mpv doesn't answer is reported as a plain "
    "failure, not a crash"
)

close_bridge = FakeBridge({"close": True})
elevated_close = MpvController(
    configuration=MemoryConfiguration(r"\\.\pipe\mpv"),
    opener=denied_opener,
    elevated_bridge=close_bridge,
)
assert elevated_close.close() is True
assert close_bridge.requested == ["close"]

pause_client = QuitTrackingClient()
pausable = MpvController(
    configuration=MemoryConfiguration(r"\\.\pipe\mpv"),
    opener=lambda _name: pause_client,
)
assert pausable.toggle_pause() is True
assert pause_client.sent == [["cycle", "pause"]]

print(
    "✓ toggle_pause() sends mpv's own real cycle-pause command, which "
    "flips whichever state it's actually in - no need to ask what "
    "that state is first"
)

not_configured_pause = MpvController(
    configuration=MemoryConfiguration("")
)
assert not_configured_pause.toggle_pause() is False

print(
    "✓ toggle_pause() on an unconfigured mpv pipe is refused plainly, "
    "not a crash"
)

pause_bridge = FakeBridge({"toggle_pause": True})
elevated_pause = MpvController(
    configuration=MemoryConfiguration(r"\\.\pipe\mpv"),
    opener=denied_opener,
    elevated_bridge=pause_bridge,
)
assert elevated_pause.toggle_pause() is True
assert pause_bridge.requested == ["toggle_pause"]

print(
    "✓ toggle_pause() also falls back to the elevated detection "
    "helper on a Mandatory Integrity Control mismatch, same as close()"
)

print(
    "✓ close() falls back to the elevated helper on the same "
    "Mandatory Integrity Control mismatch is_reachable()/now_playing() "
    "already handle - mpv launched by Stremio commonly runs elevated "
    "relative to StreamGaffer"
)

stop_client = QuitTrackingClient()
stoppable = MpvController(
    configuration=MemoryConfiguration(r"\\.\pipe\mpv"),
    opener=lambda _name: stop_client,
)
assert stoppable.stop_playback() is True
assert stop_client.sent == [["stop"]]

print(
    "✓ stop_playback() sends mpv's own real stop command - unloads "
    "the current file but leaves mpv running, unlike close()'s quit"
)

not_configured_stop_playback = MpvController(
    configuration=MemoryConfiguration("")
)
assert not_configured_stop_playback.stop_playback() is False

print(
    "✓ stop_playback() on an unconfigured mpv pipe is refused "
    "plainly, not a crash"
)

stop_playback_bridge = FakeBridge({"stop_playback": True})
elevated_stop_playback = MpvController(
    configuration=MemoryConfiguration(r"\\.\pipe\mpv"),
    opener=denied_opener,
    elevated_bridge=stop_playback_bridge,
)
assert elevated_stop_playback.stop_playback() is True
assert stop_playback_bridge.requested == ["stop_playback"]

print(
    "✓ stop_playback() also falls back to the elevated detection "
    "helper on the same Mandatory Integrity Control mismatch, same "
    "as close()/toggle_pause()"
)


class TrackClient:

    def __init__(self):
        self.sent = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def request(self, command):
        self.sent.append(command)
        return "success"


track_client = TrackClient()
track_controller = MpvController(
    configuration=MemoryConfiguration(r"\\.\pipe\mpv"),
    opener=lambda _name: track_client,
)
assert track_controller.set_audio_track(2) is True
assert track_controller.set_subtitle_track(3) is True
assert track_client.sent == [
    ["set_property", "aid", 2],
    ["set_property", "sid", 3],
]

print(
    "✓ set_audio_track()/set_subtitle_track() send mpv's own real "
    "set_property aid/sid commands over the same IPC channel"
)

track_client.sent = []

assert track_controller.set_subtitle_track(-1) is True
assert track_client.sent == [["set_property", "sid", "no"]]

print(
    "✓ set_subtitle_track(-1) sends mpv's own literal \"no\" value, "
    "not the raw int - mpv's sid property doesn't accept -1 as a "
    "value (only positive track ids or the strings no/auto), so "
    "sending -1 straight through got rejected by mpv's IPC and "
    "surfaced to the app as a failed track switch - confirmed live "
    "2026-09-29"
)

assert track_controller.set_audio_track("not-a-number") is False

print(
    "✓ A non-integer track index is refused before it's sent to mpv "
    "at all"
)


class FakeBridgeWithParam:

    def __init__(self):
        self.requested = []

    def request(self, op, param=None):
        self.requested.append((op, param))
        return True


elevated_track_bridge = FakeBridgeWithParam()
elevated_track_controller = MpvController(
    configuration=MemoryConfiguration(r"\\.\pipe\mpv"),
    opener=denied_opener,
    elevated_bridge=elevated_track_bridge,
)
assert elevated_track_controller.set_audio_track(3) is True
assert elevated_track_controller.set_subtitle_track(-1) is True
assert elevated_track_bridge.requested == [
    ("set_audio_track", 3),
    ("set_subtitle_track", -1),
]

print(
    "✓ Track switching also falls back to the elevated helper on the "
    "same Mandatory Integrity Control mismatch, carrying the track "
    "index through as the bridge's one caller-supplied parameter"
)

tracks_playing = dict(
    playing,
    **{
        "track-list": [
            {
                "id": 1,
                "type": "audio",
                "title": "",
                "lang": "eng",
                "codec": "truehd",
                "selected": True,
            },
            {
                "id": 2,
                "type": "audio",
                "title": "",
                "lang": "eng",
                "codec": "ac3",
                "selected": False,
            },
            {
                "id": 1,
                "type": "sub",
                "title": "English (SDH)",
                "lang": "eng",
                "selected": False,
            },
            {
                "id": 2,
                "type": "sub",
                "title": "",
                "lang": "spa",
                "codec": "",
                "selected": False,
            },
        ],
    },
)
tracks_controller = MpvController(
    configuration=MemoryConfiguration(r"\\.\pipe\mpv"),
    opener=opener_for(tracks_playing),
)
listed = tracks_controller.tracks()

assert listed["audio"] == [
    {"index": 1, "label": "eng truehd", "selected": True},
    {"index": 2, "label": "eng ac3", "selected": False},
]
assert listed["subtitle"] == [
    {"index": 1, "label": "English (SDH)", "selected": False},
    {"index": 2, "label": "spa", "selected": False},
]

print(
    "✓ tracks() lists every real track by position within its own "
    "type - a real embedded title is used when mpv reports one, "
    "otherwise language/codec, the same 1-based position "
    "set_audio_track()/set_subtitle_track() expect"
)
print(
    "✓ tracks() marks whichever track mpv itself reports as "
    "selected, straight from its own track-list"
)

assert empty.tracks() is None

print(
    "✓ tracks() when mpv isn't configured is None, not a crash"
)

import app.mpv_privilege_bridge as bridge_module
from app.mpv_privilege_bridge import ElevatedMpvBridge, HelperLaunch

prompts = []


def declining_launcher():
    prompts.append(1)
    return HelperLaunch("declined", None)


original_shared = bridge_module._shared_bridge
bridge_module._shared_bridge = ElevatedMpvBridge(
    launcher=declining_launcher,
    sleep=lambda _seconds: None,
)

try:
    # Two independent controllers, created the way the diagnostics page
    # and the mpv playback watcher create theirs (no bridge passed in).
    diagnostics_controller = MpvController(
        configuration=MemoryConfiguration(r"\\.\pipe\mpv"),
        opener=denied_opener,
    )
    watcher_controller = MpvController(
        configuration=MemoryConfiguration(r"\\.\pipe\mpv"),
        opener=denied_opener,
    )

    assert (
        diagnostics_controller._bridge()
        is watcher_controller._bridge()
        is bridge_module.shared_elevated_bridge()
    )

    assert diagnostics_controller.is_reachable() is False
    assert watcher_controller.is_reachable() is False
    assert watcher_controller.now_playing() is None
    assert diagnostics_controller.now_playing() is None
    assert prompts == [1]
finally:
    bridge_module._shared_bridge = original_shared

print(
    "✓ Every controller shares one elevated bridge: one UAC prompt, and "
    "one decline silences all of them"
)

print()
print("mpv controller test passed")
