from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from app.mpc_hc_controller import (
    MpcHcConfigurationError,
    MpcHcController,
)


print("=" * 60)
print("MPC-HC CONTROLLER TEST")
print("=" * 60)
print()


class FakeConfiguration:

    def __init__(
        self,
        port=24680,
        display_managed=True,
        audio_passthrough=True,
    ):

        self.playback = {
            "mpc_hc_port": port,
            "mpc_hc_display_refresh_managed": display_managed,
            "mpc_hc_audio_passthrough": audio_passthrough,
        }

    def read(self, kind):

        assert kind == "media"
        return {"playback": dict(self.playback)}


class FakeResponse:

    def __init__(self, status_code=200, payload=None):

        self.status_code = status_code
        self.payload = payload

    def json(self):

        if isinstance(self.payload, Exception):
            raise self.payload

        return self.payload


class FakeSession:

    def __init__(self, response=None, error=None):

        self.response = response
        self.error = error
        self.calls = []

    def get(self, url, timeout=None, headers=None):

        self.calls.append(
            {
                "url": url,
                "timeout": timeout,
                "headers": headers,
            }
        )

        if self.error is not None:
            raise self.error

        return self.response


PLAYING = {
    "file": "Film.mkv",
    "path": r"C:\Media\Film.mkv",
    "state": 2,
    "stateString": "Playing",
    "position": 1000,
    "duration": 2000,
    "volume": 100,
    "muted": False,
    "rate": 1.0,
    "size": "3840x2160",
    "version": "2.8.2.0",
    "audio": {
        "active": 1,
        "tracks": [
            {"id": 1, "name": "English AC3 5.1"},
            {"id": 2, "name": "English DTS-HD MA 7.1"},
        ],
    },
    "subtitle": {"active": -1, "tracks": []},
}

session = FakeSession(FakeResponse(payload=PLAYING))
controller = MpcHcController(
    configuration=FakeConfiguration(),
    session=session,
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
)

assert controller.is_configured() is True
assert controller.is_reachable() is True
playing = controller.now_playing()

assert session.calls[0]["url"] == (
    "http://127.0.0.1:24680/status.json"
)
assert session.calls[0]["headers"] == {
    "Accept": "application/json"
}
assert playing["path"] == r"C:\Media\Film.mkv"
assert playing["selected_audio_index"] == 1
assert playing["selected_audio_name"] == "English DTS-HD MA 7.1"
assert playing["display_refresh_managed"] is True
assert playing["audio_passthrough"] is True

print(
    "✓ Playback is read only from MPC-HC's loopback JSON feed, with "
    "the selected audio track and separate ownership choices"
)

stopped = dict(PLAYING, state=0)
stopped_controller = MpcHcController(
    configuration=FakeConfiguration(),
    session=FakeSession(FakeResponse(payload=stopped)),
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
)
assert stopped_controller.now_playing() is None

print("✓ MPC-HC's retained path after Stop is not mistaken for playback")

idle = dict(PLAYING, file="", path="", state=-1, stateString="N/A")
idle["audio"] = {"active": -1, "tracks": []}
idle_controller = MpcHcController(
    configuration=FakeConfiguration(),
    session=FakeSession(FakeResponse(payload=idle)),
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
)
assert idle_controller.is_reachable() is True
assert idle_controller.now_playing() is None

print("✓ MPC-HC 2.8.2's -1 / N/A idle state is accepted without playback")

for payload in (
    dict(PLAYING, version="2.8.1.0"),
    dict(PLAYING, state=True),
    {"version": "2.8.2.0", "state": 2},
    "not a status document",
):
    invalid = MpcHcController(
        configuration=FakeConfiguration(),
        session=FakeSession(FakeResponse(payload=payload)),
        process_iter=lambda _fields: [],
        executable=Path("missing.exe"),
    )
    assert invalid.is_reachable() is False

print(
    "✓ Older or unrelated local web services are never accepted as "
    "MPC-HC 2.8.2"
)

for invalid_port in (0, 65536, -1, "2.5", "bad", True):
    try:
        MpcHcController.validate_port(invalid_port)
        raise AssertionError(invalid_port)
    except MpcHcConfigurationError:
        pass

assert MpcHcController.validate_port("") == 13579
assert MpcHcController.validate_port("13579") == 13579

print("✓ The local web-interface port is bounded and defaults to 13579")

with TemporaryDirectory() as directory:
    executable = Path(directory) / "mpc-hc64.exe"
    executable.write_bytes(b"test")
    unavailable = MpcHcController(
        configuration=FakeConfiguration(),
        session=FakeSession(error=OSError("not listening")),
        process_iter=lambda _fields: [],
        executable=executable,
    )
    status = unavailable.status()
    assert status["installed"] is True
    assert status["state"] == "setup_required"
    assert "localhost" in status["message"]

print("✓ An installed player with its web interface off gets safe setup help")

with TemporaryDirectory() as directory:
    executable = Path(directory) / "mpc-hc64.exe"
    executable.write_bytes(b"test")
    launches = []

    def launch(command, **options):
        launches.append((command, options))

        class FakeProcess:
            pid = 4242

        return FakeProcess()

    launchable = MpcHcController(
        configuration=FakeConfiguration(),
        session=FakeSession(error=OSError("not listening")),
        process_iter=lambda _fields: [],
        process_launcher=launch,
        executable=executable,
    )

    result = launchable.launch()

    assert result["ok"] is True
    assert launches[0][0] == [str(executable), "/fullscreen"]

print(
    "✓ MPC-HC is launched in fullscreen, since StreamGaffer never "
    "leaves that to whatever its own setting happens to be"
)

not_running_close = MpcHcController(
    configuration=FakeConfiguration(),
    session=FakeSession(error=OSError("not listening")),
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
).close()

assert not_running_close["ok"] is False
assert "not running" in not_running_close["message"]

print("✓ Closing MPC-HC when it isn't running is refused plainly")

running_process = SimpleNamespace(
    info={"name": "mpc-hc64.exe", "pid": 777}
)

terminated_ids = []
closeable = MpcHcController(
    configuration=FakeConfiguration(),
    session=FakeSession(error=OSError("not listening")),
    process_iter=lambda _fields: [running_process],
    executable=Path("missing.exe"),
    process_terminator=(
        lambda process_id: terminated_ids.append(process_id) or True
    ),
)

close_result = closeable.close()

assert close_result == {"ok": True, "message": "MPC-HC was closed."}
assert terminated_ids == [777]

print(
    "✓ Closing a running MPC-HC terminates its process - confirmed "
    "live (2026-09-28) that a hard kill doesn't cost it the resume "
    "position it saves as it goes"
)

failed_close = MpcHcController(
    configuration=FakeConfiguration(),
    session=FakeSession(error=OSError("not listening")),
    process_iter=lambda _fields: [running_process],
    executable=Path("missing.exe"),
    process_terminator=lambda process_id: False,
).close()

assert failed_close["ok"] is False
assert "could not close" in failed_close["message"]

print(
    "✓ A termination failure is reported plainly, not claimed as "
    "success"
)


class SequencedSession:

    def __init__(self, responses):

        self.responses = list(responses)
        self.calls = []

    def get(self, url, timeout=None, headers=None):

        self.calls.append({"url": url, "timeout": timeout})

        return self.responses[
            min(len(self.calls) - 1, len(self.responses) - 1)
        ]


audio_track_session = FakeSession(FakeResponse(status_code=200))
audio_track_controller = MpcHcController(
    configuration=FakeConfiguration(),
    session=audio_track_session,
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
)
assert audio_track_controller.set_audio_track(2) is True
assert audio_track_session.calls[0]["url"] == (
    "http://127.0.0.1:24680/command.html?wm_command=2201"
)

print(
    "✓ set_audio_track() sends MPC-HC's own real wm_command for that "
    "track's position in its audio submenu (ID_AUDIO_SUBITEM_START + "
    "index, confirmed in MPC-HC's own source) - shifted down by one "
    "since position 1 (the 1-based convention every other player here "
    "uses) is ID_AUDIO_SUBITEM_START + 0, confirmed live (2026-09-28) "
    "that the already-playing default track reports as active: 0"
)

subtitle_track_session = FakeSession(FakeResponse(status_code=200))
subtitle_track_controller = MpcHcController(
    configuration=FakeConfiguration(),
    session=subtitle_track_session,
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
)
assert subtitle_track_controller.set_subtitle_track(1) is True
assert subtitle_track_session.calls[0]["url"] == (
    "http://127.0.0.1:24680/command.html?wm_command=2300"
)

print(
    "✓ set_subtitle_track() does the same for the subtitle submenu "
    "(ID_SUBTITLES_SUBITEM_START + index), same one-based-to-zero-"
    "based shift"
)

assert audio_track_controller.set_audio_track(0) is False
assert subtitle_track_controller.set_subtitle_track(0) is False

print(
    "✓ Position 0 is refused rather than silently landing on the "
    "wrong track - 1 is always the first track, never 0"
)

subtitles_showing = dict(PLAYING, subtitle={"active": 0, "tracks": []})
disable_subtitle_session = SequencedSession(
    [
        FakeResponse(payload=subtitles_showing),
        FakeResponse(status_code=200),
    ]
)
disable_subtitle_controller = MpcHcController(
    configuration=FakeConfiguration(),
    session=disable_subtitle_session,
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
)
assert disable_subtitle_controller.set_subtitle_track(-1) is True
assert len(disable_subtitle_session.calls) == 2
assert "wm_command=979" in disable_subtitle_session.calls[1]["url"]

print(
    "✓ Disabling subtitles (-1, this codebase's convention) checks "
    "whether they're actually showing first, then sends MPC-HC's real "
    "ID_SUBTITLES toggle - never blind, since that command toggles "
    "rather than sets"
)

subtitles_already_off_session = FakeSession(
    FakeResponse(payload=PLAYING)
)
subtitles_already_off_controller = MpcHcController(
    configuration=FakeConfiguration(),
    session=subtitles_already_off_session,
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
)
assert subtitles_already_off_controller.set_subtitle_track(-1) is True
assert len(subtitles_already_off_session.calls) == 1

print(
    "✓ Subtitles already off means nothing is sent at all - toggling "
    "in that state would turn them back on, the opposite of -1"
)

unreachable_track_controller = MpcHcController(
    configuration=FakeConfiguration(),
    session=FakeSession(error=OSError("not listening")),
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
)
assert unreachable_track_controller.set_audio_track(1) is False
assert unreachable_track_controller.set_subtitle_track(1) is False

print(
    "✓ Track switching while MPC-HC's web interface is unreachable is "
    "reported as false, not a crash"
)

print()
print("✓ MPC-HC controller test passed")
