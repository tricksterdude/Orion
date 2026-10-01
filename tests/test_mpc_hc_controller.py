from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from app import mpc_hc_controller as mpc_hc_controller_module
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

# toggle_pause() - confirmed live (2026-10-01) that wm_command=889
# (ID_PLAY_PLAYPAUSE) genuinely pauses and keeps playback paused,
# unlike a first guess (902) that only paused for about a second
# before resuming itself. 889 is confirmed directly against MPC-HC's
# real source (clsid2/mpc-hc's resource.h), not assumed from memory.
pause_session = FakeSession(response=FakeResponse(status_code=200))
pausable = MpcHcController(
    configuration=FakeConfiguration(),
    session=pause_session,
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
)

assert pausable.toggle_pause() is True
assert pause_session.calls[0]["url"] == (
    "http://127.0.0.1:24680/command.html?wm_command=889"
)

print(
    "✓ toggle_pause() sends MPC-HC's own real ID_PLAY_PLAYPAUSE "
    "command (889) - a genuine toggle, confirmed live to pause and "
    "stay paused, not the momentary pause-then-resume a wrong first "
    "guess (902) turned out to be"
)

failed_pause = MpcHcController(
    configuration=FakeConfiguration(),
    session=FakeSession(error=OSError("not listening")),
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
).toggle_pause()

assert failed_pause is False

print(
    "✓ toggle_pause() when MPC-HC's web interface isn't reachable is "
    "refused plainly, not a crash"
)

# stop_playback() - ID_PLAY_STOP, confirmed live (2026-10-01) with
# Richard's explicit go and watching the screen: stops playback and
# resets position to 0 while MPC-HC itself stays open, a real soft
# stop distinct from close()'s hard kill.
stop_playback_session = FakeSession(
    response=FakeResponse(status_code=200)
)
stoppable = MpcHcController(
    configuration=FakeConfiguration(),
    session=stop_playback_session,
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
)

stop_playback_result = stoppable.stop_playback()

assert stop_playback_result == {
    "ok": True,
    "message": "Playback was stopped. MPC-HC is still open.",
}
assert stop_playback_session.calls[0]["url"] == (
    "http://127.0.0.1:24680/command.html?wm_command=890"
)

print(
    "✓ stop_playback() sends MPC-HC's own real ID_PLAY_STOP command "
    "(890) and reports it as a real success, not just a 200 response"
)

failed_stop_playback = MpcHcController(
    configuration=FakeConfiguration(),
    session=FakeSession(error=OSError("not listening")),
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
).stop_playback()

assert failed_stop_playback["ok"] is False

print(
    "✓ stop_playback() when MPC-HC's web interface isn't reachable "
    "is refused plainly, not a crash"
)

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


# Confirmed live (2026-09-28): MPC-HC's audio and subtitle submenus
# don't share one consistent layout - audio tracks sat at exactly
# base+1/+2/+3, but the subtitle submenu had extra items (styling/
# forced/no-subtitles entries) before the real language tracks,
# putting them at base+6/+7/+8 instead. Real ids, with that same gap,
# used here rather than a guessed offset.
TRACKS_WITH_GAP = dict(
    PLAYING,
    audio={
        "active": 0,
        "tracks": [
            {"id": 2201, "name": "English Atmos 7.1"},
            {"id": 2202, "name": "English AC3 5.1"},
            {"id": 2203, "name": "English DTS-HD MA 7.1"},
        ],
    },
    subtitle={
        "active": -1,
        "tracks": [
            {"id": 2306, "name": "English (SDH)"},
            {"id": 2307, "name": "Spanish"},
            {"id": 2308, "name": "French"},
        ],
    },
)

audio_track_session = SequencedSession(
    [
        FakeResponse(payload=TRACKS_WITH_GAP),
        FakeResponse(status_code=200),
    ]
)
audio_track_controller = MpcHcController(
    configuration=FakeConfiguration(),
    session=audio_track_session,
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
)
assert audio_track_controller.set_audio_track(2) is True
assert audio_track_session.calls[1]["url"] == (
    "http://127.0.0.1:24680/command.html?wm_command=2202"
)

print(
    "✓ set_audio_track() reads MPC-HC's own live status first, then "
    "sends the real wm_command id it reports for that track's "
    "position - never a guessed offset"
)

subtitle_track_session = SequencedSession(
    [
        FakeResponse(payload=TRACKS_WITH_GAP),
        FakeResponse(status_code=200),
    ]
)
subtitle_track_controller = MpcHcController(
    configuration=FakeConfiguration(),
    session=subtitle_track_session,
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
)
assert subtitle_track_controller.set_subtitle_track(1) is True
assert subtitle_track_session.calls[1]["url"] == (
    "http://127.0.0.1:24680/command.html?wm_command=2306"
)

print(
    "✓ set_subtitle_track() does the same for the subtitle submenu - "
    "id 2306, not a computed base+1, since the real submenu has extra "
    "items before the language tracks"
)

out_of_range_session = SequencedSession(
    [FakeResponse(payload=TRACKS_WITH_GAP)]
)
out_of_range_controller = MpcHcController(
    configuration=FakeConfiguration(),
    session=out_of_range_session,
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
)
assert out_of_range_controller.set_audio_track(9) is False
assert len(out_of_range_session.calls) == 1

print(
    "✓ A track position beyond what the file actually has is refused, "
    "never sent as a guess"
)

zero_session = SequencedSession([FakeResponse(payload=TRACKS_WITH_GAP)])
zero_controller = MpcHcController(
    configuration=FakeConfiguration(),
    session=zero_session,
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
)
assert zero_controller.set_audio_track(0) is False
assert zero_controller.set_subtitle_track(0) is False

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
assert "wm_command=956" in disable_subtitle_session.calls[1]["url"]

print(
    "✓ Disabling subtitles (-1, this codebase's convention) checks "
    "whether they're actually showing first, then sends MPC-HC's real "
    "ID_STREAM_SUB_ONOFF toggle - never blind, since that command "
    "toggles rather than sets"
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

tracks_controller = MpcHcController(
    configuration=FakeConfiguration(),
    session=FakeSession(FakeResponse(payload=TRACKS_WITH_GAP)),
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
)
listed = tracks_controller.tracks()

assert listed["audio"] == [
    {"index": 1, "label": "English Atmos 7.1", "selected": True},
    {"index": 2, "label": "English AC3 5.1", "selected": False},
    {"index": 3, "label": "English DTS-HD MA 7.1", "selected": False},
]
assert listed["subtitle"] == [
    {"index": 1, "label": "English (SDH)", "selected": False},
    {"index": 2, "label": "Spanish", "selected": False},
    {"index": 3, "label": "French", "selected": False},
]

print(
    "✓ tracks() lists every real track with a human label and the same "
    "1-based position set_audio_track()/set_subtitle_track() expect"
)
print(
    "✓ tracks() marks the audio track MPC-HC reports as active, and "
    "marks no subtitle selected when active is -1 (subtitles off)"
)

unreachable_tracks_controller = MpcHcController(
    configuration=FakeConfiguration(),
    session=FakeSession(error=OSError("not listening")),
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
)
assert unreachable_tracks_controller.tracks() is None

print(
    "✓ tracks() while MPC-HC's web interface is unreachable is None, "
    "not a crash"
)

class FakeActivator:

    def __init__(self, foreground_result=True):
        self.calls = []
        self.foreground_result = foreground_result

    def activate(self, **options):
        self.calls.append(options)
        return self.foreground_result


class FakeProcess:

    def __init__(self, pid):
        self.pid = pid
        self._exited = False

    def poll(self):
        return None if not self._exited else 0


with TemporaryDirectory() as directory:
    executable = Path(directory) / "mpc-hc64.exe"
    executable.write_bytes(b"test")

    fake_clock = [1000.0]
    original_monotonic = mpc_hc_controller_module.time.monotonic
    mpc_hc_controller_module.time.monotonic = lambda: fake_clock[0]

    try:
        spawned = []
        activator = FakeActivator(foreground_result=False)
        controller = MpcHcController(
            configuration=FakeConfiguration(),
            session=FakeSession(error=OSError("not listening")),
            # The web-interface probe and the process scan both see
            # nothing, simulating the real gap right after a fresh
            # launch - the settle guard has to catch this on its own.
            process_iter=lambda _fields: [],
            process_launcher=lambda *a, **k: spawned.append(
                FakeProcess(pid=5151)
            ) or spawned[-1],
            executable=executable,
            window_activator=activator,
        )

        first = controller.launch()
        assert first["ok"] is True
        assert len(spawned) == 1

        second = controller.launch()
        assert second["ok"] is True
        assert len(spawned) == 1
        assert "still starting up" in second["message"]
        assert 5151 in activator.calls[-1]["process_ids"]

        print(
            "✓ MPC-HC: a second launch while the first is still "
            "settling activates the process we just spawned instead "
            "of launching a duplicate"
        )

        fake_clock[0] += MpcHcController.LAUNCH_SETTLE_SECONDS + 1

        third = controller.launch()
        assert third["ok"] is True
        assert len(spawned) == 2

        print(
            "✓ MPC-HC: once the settle window passes, a genuinely "
            "stopped instance can be launched again normally"
        )
    finally:
        mpc_hc_controller_module.time.monotonic = original_monotonic

print()
print("✓ MPC-HC controller test passed")
