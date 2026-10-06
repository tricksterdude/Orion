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


class FakeActivator:

    def __init__(self, foreground_result=True, close_result=True):
        self.calls = []
        self.close_calls = []
        self.foreground_result = foreground_result
        self.close_result = close_result

    def activate(self, **options):
        self.calls.append(options)
        return self.foreground_result

    def close(self, **options):
        self.close_calls.append(options)
        return self.close_result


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


class UrlSession:
    """Answers each page differently, like a real MPC-HC."""

    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def get(self, url, timeout=None, headers=None):
        self.calls.append(url)
        page = url.rsplit("/", 1)[1]
        response = self.pages.get(page)

        if response is None:
            return FakeResponse(status_code=404, payload=ValueError("no"))

        return response


class HtmlResponse(FakeResponse):
    def __init__(self, text):
        super().__init__(200, ValueError("not json"))
        self.text = text


running_hc = SimpleNamespace(info={"name": "mpc-hc64.exe", "pid": 9})
OLD_STATUS = dict(PLAYING, version="2.8.1.0")

# MPC-HC 2.8.1 running with the web interface on: found live on the test PC.
# Its status page is too old to read, and the message now says so instead of
# the old "isn't running".
for label, pages in (
    ("an older status page", {"status.json": FakeResponse(payload=OLD_STATUS)}),
    (
        "only the older variables page",
        {
            "variables.html": HtmlResponse(
                '<html><p id="version">2.8.1.0</p><p id="state">2</p></html>'
            )
        },
    ),
):
    outdated = MpcHcController(
        configuration=FakeConfiguration(),
        session=UrlSession(pages),
        process_iter=lambda _fields: [running_hc],
        executable=Path("missing.exe"),
    )
    assert outdated.is_reachable() is False
    assert outdated.outdated_version() == "2.8.1.0", label
    status = outdated.status()
    assert status["state"] == "update_required", label
    assert status["running"] is True and status["can_launch"] is True
    assert "2.8.1.0" in status["message"] and "2.8.2" in status["message"]
    assert status["outdated_version"] == "2.8.1.0"

print(
    "✓ A running MPC-HC older than 2.8.2 is reported as too old, with the "
    "version and what to do, not as 'not running'"
)

current = MpcHcController(
    configuration=FakeConfiguration(),
    session=UrlSession({"status.json": FakeResponse(payload=PLAYING)}),
    process_iter=lambda _fields: [running_hc],
    executable=Path("missing.exe"),
)
assert current.status()["state"] == "ready"
assert current.outdated_version() is None

closed_web = MpcHcController(
    configuration=FakeConfiguration(),
    session=FakeSession(error=OSError("not listening")),
    process_iter=lambda _fields: [running_hc],
    executable=Path("missing.exe"),
)
assert closed_web.outdated_version() is None
assert closed_web.status()["state"] == "setup_required"

# MPC-HC installed but closed: the program file's own version is enough to say
# it is too old, instead of a misleading "enable the web interface" (test PC,
# 6 October 2026).
with TemporaryDirectory() as directory:
    closed_exe = Path(directory) / "mpc-hc64.exe"
    closed_exe.write_bytes(b"test")

    for version, expected in (("2.8.1.0", "update_required"),
                              ("2.8.2.0", "setup_required"),
                              (None, "setup_required")):
        closed = MpcHcController(
            configuration=FakeConfiguration(),
            session=FakeSession(error=OSError("not listening")),
            process_iter=lambda _fields: [],
            executable=closed_exe,
            version_reader=lambda _path, version=version: version,
        )
        status = closed.status()
        assert status["state"] == expected, (version, status)

        if expected == "update_required":
            assert status["running"] is False and status["installed"] is True
            assert "2.8.1.0 is installed" in status["message"]
            assert "2.8.2" in status["message"]

print(
    "? A closed MPC-HC that is too old says so from its own file; a current "
    "or unreadable one gets the ordinary setup help"
)

not_running = MpcHcController(
    configuration=FakeConfiguration(),
    session=UrlSession({"status.json": FakeResponse(payload=OLD_STATUS)}),
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
)
# Not running: no probing for a version, and nothing is claimed about it.
assert not_running.status()["state"] != "update_required"

print(
    "✓ A current MPC-HC, one with its web interface off, and one that is "
    "not running are all unaffected"
)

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

close_activator = FakeActivator(close_result=True)
closeable = MpcHcController(
    configuration=FakeConfiguration(),
    session=FakeSession(error=OSError("not listening")),
    process_iter=lambda _fields: [running_process],
    executable=Path("missing.exe"),
    window_activator=close_activator,
)

close_result = closeable.close()

assert close_result == {"ok": True, "message": "MPC-HC was closed."}
assert close_activator.close_calls == [
    {
        "process_ids": {777},
        "title_hint": "MPC-HC",
        "timeout": 10.0,
    }
]

print(
    "✓ Closing a running MPC-HC sends it the same WM_CLOSE message "
    "its own titlebar X button does - corrected 2026-10-01, since a "
    "hard kill (what this used to do) turned out to lose the resume "
    "position a graceful exit actually saves"
)

failed_close = MpcHcController(
    configuration=FakeConfiguration(),
    session=FakeSession(error=OSError("not listening")),
    process_iter=lambda _fields: [running_process],
    executable=Path("missing.exe"),
    window_activator=FakeActivator(close_result=False),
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

import requests


class MixedSession:
    """Replies in order; an Exception in the list is raised instead."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, timeout=None, headers=None):
        self.calls.append({"url": url, "timeout": timeout})
        item = self.responses[min(len(self.calls) - 1, len(self.responses) - 1)]
        if isinstance(item, Exception):
            raise item
        return item


def with_active(active):
    audio = dict(TRACKS_WITH_GAP["audio"], active=active)
    return FakeResponse(payload=dict(TRACKS_WITH_GAP, audio=audio))


def switcher(*responses):
    session = MixedSession(responses)
    return session, MpcHcController(
        configuration=FakeConfiguration(),
        session=session,
        process_iter=lambda _fields: [],
        executable=Path("missing.exe"),
    )


# Found on the test PC (6 October 2026): with bitstreaming on, MPC-HC
# answers a track change late, the old half-second wait gave up, and the
# phone app was told the switch failed although the track had changed.
slow, slow_controller = switcher(
    with_active(0), requests.exceptions.ReadTimeout("slow"), with_active(1)
)
assert slow_controller.set_audio_track(2) is True
assert slow.calls[1]["timeout"] >= 3
assert slow.calls[1]["url"].endswith("wm_command=2202")

# No reply in time and the track really did not change: still a failure.
never, never_controller = switcher(
    with_active(0), requests.exceptions.ReadTimeout("slow"), with_active(0)
)
assert never_controller.set_audio_track(2) is False

# The command could not be sent at all: a failure, with no waiting around.
refused, refused_controller = switcher(
    with_active(0), requests.exceptions.ConnectionError("refused")
)
assert refused_controller.set_audio_track(2) is False
assert len(refused.calls) == 2

print(
    "✓ A track change MPC-HC answers late is judged by whether the track "
    "really changed, not by the reply arriving in half a second"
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

class FakeReservations:
    """Stands in for Windows' own port reservations, so these tests
    never depend on what the PC running them happens to have reserved."""

    def __init__(self, reserved=(), free=(24680, 24681, 24682)):
        self.reserved = set(reserved)
        self.free = list(free)
        self.suggest_calls = []

    def is_reserved(self, port):
        return port in self.reserved

    def suggest_port(self, avoid=()):
        self.suggest_calls.append(tuple(avoid))
        taken = {int(port) for port in avoid if port}
        return next(
            (port for port in self.free if port not in taken), None
        )


with TemporaryDirectory() as directory:
    executable = Path(directory) / "mpc-hc64.exe"
    executable.write_bytes(b"test")

    def controller_with(reservations, port=13579, be_port=13580):
        configuration = FakeConfiguration(port=port)
        configuration.playback["mpc_be_port"] = be_port

        return MpcHcController(
            configuration=configuration,
            session=FakeSession(error=OSError("not listening")),
            process_iter=lambda _fields: [],
            executable=executable,
            port_reservations=reservations,
        )

    fine = controller_with(FakeReservations())

    assert fine.port_problem() is None
    assert fine.is_installed() is True

    fine_status = fine.status()

    assert fine_status["state"] == "setup_required"
    assert "port_blocked" not in fine_status
    assert "localhost" in fine_status["message"]

    print(
        "✓ With its port free, an unreachable MPC-HC still gets the "
        "ordinary 'enable the web interface' help"
    )

    blocked_reservations = FakeReservations(reserved={13579})
    blocked = controller_with(blocked_reservations)
    problem = blocked.port_problem()

    assert problem["port"] == 13579
    assert problem["suggested_port"] == 24680
    assert "Windows has taken over" in problem["message"]
    assert "not a fault in MPC-HC" in problem["message"]
    assert 'change "Listen on port" to 24680' in problem["message"]
    assert "enter 24680 for MPC-HC" in problem["message"]

    blocked_status = blocked.status()

    assert blocked_status["state"] == "setup_required"
    assert blocked_status["port_blocked"] is True
    assert blocked_status["port"] == 13579
    assert blocked_status["suggested_port"] == 24680
    assert blocked_status["message"] == problem["message"]
    assert blocked_status["can_launch"] is True
    assert "enable the web interface" not in blocked_status["message"]

    print(
        "✓ When Windows has reserved MPC-HC's port, the help says "
        "exactly that and which number to change it to - not 'enable "
        "the web interface', which was already on (Richard's real "
        "case, 2026-10-03)"
    )

    class LaunchedProcess:
        pid = 4343

        def poll(self):
            return None

    blocked_launcher = controller_with(
        FakeReservations(reserved={13579})
    )
    blocked_launcher.process_launcher = (
        lambda command, **options: LaunchedProcess()
    )
    blocked_launcher.window_activator = FakeActivator()
    launched_blocked = blocked_launcher.launch()

    assert launched_blocked["ok"] is True
    assert launched_blocked["message"].startswith(
        "MPC-HC was launched. Windows has taken over"
    )
    assert "Enable its local web" not in launched_blocked["message"]

    print(
        "✓ Launching MPC-HC while its port is blocked gives the same "
        "plain explanation, not the misleading 'enable its web "
        "interface'"
    )

    avoiding = controller_with(
        FakeReservations(reserved={13579}), be_port=24680
    )

    assert avoiding.port_problem()["suggested_port"] == 24681

    print(
        "✓ The suggested number is never the one MPC-BE is already "
        "set to use"
    )

    nothing_free = controller_with(
        FakeReservations(reserved={13579}, free=())
    )
    no_suggestion = nothing_free.port_problem()

    assert no_suggestion["suggested_port"] is None
    assert "a different number" in no_suggestion["message"]
    assert "None" not in no_suggestion["message"]

    print(
        "✓ With no free number to suggest, the help still makes "
        "sense rather than printing 'None'"
    )

    class ExplodingReservations:

        def is_reserved(self, port):
            raise OSError("netsh is missing")

    broken = controller_with(ExplodingReservations())

    assert broken.port_problem() is None
    assert "localhost" in broken.status()["message"]

    print(
        "✓ If the reservation check itself fails, status falls back "
        "to the ordinary help - never a crash"
    )

    not_installed = MpcHcController(
        configuration=FakeConfiguration(port=13579),
        session=FakeSession(error=OSError("not listening")),
        process_iter=lambda _fields: [],
        executable=Path(directory) / "missing.exe",
        port_reservations=FakeReservations(reserved={13579}),
    )

    assert not_installed.is_installed() is False
    assert not_installed.status()["state"] == "unavailable"

    print(
        "✓ A PC without MPC-HC is still simply 'not found', whatever "
        "Windows has reserved"
    )

print()
print("✓ MPC-HC controller test passed")
