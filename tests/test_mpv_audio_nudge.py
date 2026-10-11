"""After an audio-track change in a film mpv reads over the network, the
sound can take 10 to 20 seconds to start; a one-second jump forward and
back makes mpv fetch at once. Local files are left alone."""

import time
from types import SimpleNamespace

from app.mpv_controller import MpvAccessDeniedError, MpvController
from app.mpv_privilege_bridge import WHITELISTED_OPS, _handle_request, _json_line
from app.runtime import OrionRuntime


class MemoryConfiguration:

    def __init__(self, pipe):
        self.pipe = pipe

    def read(self, kind):
        return {"playback": {"mpv_ipc": self.pipe}}


class RecordingClient:

    def __init__(self, path, commands):
        self.path = path
        self.commands = commands

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def request(self, command):
        self.commands.append(command)
        if command == ["get_property", "path"]:
            return self.path
        return None


def controller_for(path, commands):
    return MpvController(
        configuration=MemoryConfiguration(r"\\.\pipe\mpv"),
        opener=lambda _name: RecordingClient(path, commands),
    )


naps = []

commands = []
assert controller_for("https://proxy.example/stream.mkv", commands).nudge_audio(
    sleep=naps.append
) is True
assert commands == [
    ["get_property", "path"],
    ["seek", 1, "relative+exact"],
    ["seek", -1, "relative+exact"],
]
assert naps == [0.5]

print("✓ A network stream gets a one-second jump forward and straight back")

commands = []
assert controller_for(r"D:\Media\Movies\film.mkv", commands).nudge_audio(
    sleep=naps.append
) is False
assert commands == [["get_property", "path"]]

commands = []
assert controller_for(None, commands).nudge_audio(sleep=naps.append) is False
assert commands == [["get_property", "path"]]

print("✓ A local file, or nothing playing, is never touched")

unconfigured = MpvController(
    configuration=MemoryConfiguration(""),
    opener=lambda _name: (_ for _ in ()).throw(AssertionError("opened")),
)
assert unconfigured.nudge_audio() is False

print("✓ Without a configured pipe nothing is attempted")


class DeniedClient:

    def __enter__(self):
        raise MpvAccessDeniedError("denied")

    def __exit__(self, *_):
        return False


class FakeBridge:

    def __init__(self):
        self.requested = []

    def request(self, op, *args):
        self.requested.append(op)
        return True


bridge = FakeBridge()
elevated = MpvController(
    configuration=MemoryConfiguration(r"\\.\pipe\mpv"),
    opener=lambda _name: DeniedClient(),
    elevated_bridge=bridge,
)
assert elevated.nudge_audio() is True
assert bridge.requested == ["nudge_audio"]

print("✓ An elevated mpv is nudged through the helper")

assert "nudge_audio" in WHITELISTED_OPS


class StubController:

    def __init__(self):
        self.nudges = 0

    def nudge_audio(self):
        self.nudges += 1
        return True


stub = StubController()
assert _handle_request(
    _json_line({"op": "nudge_audio", "param": "ignored"}),
    lambda: stub,
) == _json_line({"data": True})
assert stub.nudges == 1

print("✓ The helper answers nudge_audio with its fixed two commands and "
      "ignores any parameter")


class FakeMpv:

    def __init__(self):
        self.calls = 0

    def nudge_audio(self):
        self.calls += 1
        return True


def runtime():
    instance = OrionRuntime.__new__(OrionRuntime)
    instance.mpv_controller = FakeMpv()
    instance.AUDIO_NUDGE_SETTLE_SECONDS = 0
    return instance


def wait_for(check):
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.01)
    return False


mine = runtime()
assert mine._nudge_mpv_audio(SimpleNamespace(source="mpv")) is True
assert wait_for(lambda: mine.mpv_controller.calls == 1)

for source in ("MPC-BE", "Plex", "Nuvio via AIOStreams", None):
    other = runtime()
    assert other._nudge_mpv_audio(SimpleNamespace(source=source)) is False
    time.sleep(0.05)
    assert other.mpv_controller.calls == 0, source

print("✓ The runtime nudges mpv after an HDMI link refresh, and only for mpv")

print()
print("✓ mpv audio nudge test passed")
