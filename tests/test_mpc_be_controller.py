from types import SimpleNamespace

from app.mpc_be_controller import (
    MpcBeConfigurationError,
    MpcBeController,
)
from app.mpc_be_slave_client import MpcBeSlaveError


print("=" * 60)
print("MPC-BE CONTROLLER TEST")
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
            "mpc_be_port": port,
            "mpc_be_display_refresh_managed": display_managed,
            "mpc_be_audio_passthrough": audio_passthrough,
        }

    def read(self, kind):

        assert kind == "media"
        return {"playback": dict(self.playback)}


class FakeResponse:

    def __init__(self, status_code=200, text=""):

        self.status_code = status_code
        self.text = text


class FakeSession:

    def __init__(self, response=None, error=None):

        self.response = response
        self.error = error
        self.calls = []

    def get(self, url, timeout=None):

        self.calls.append({"url": url, "timeout": timeout})

        if self.error is not None:
            raise self.error

        return self.response


class FakeActivator:

    def __init__(self, close_result=True):
        self.close_calls = []
        self.close_result = close_result

    def close(self, **options):
        self.close_calls.append(options)
        return self.close_result


def variables_html(**fields):

    # A trimmed stand-in for MPC-BE's real res/web/variables.html template
    # after OnVariables substitutes its [token] placeholders - only the
    # fields StreamGaffer actually reads, in the same <p id="...">
    # shape as the real page.
    body = "".join(
        f'<p id="{key}">{value}</p>'
        for key, value in fields.items()
    )
    return f"<html><body>{body}</body></html>"


PLAYING_HTML = variables_html(
    file="Film.mkv",
    filepath=r"C:\Media\Film.mkv",
    filedir=r"C:\Media",
    state="2",
    statestring="Playing",
    position="1000",
    duration="2000",
    volumelevel="100",
    muted="0",
    size="4.2 GB",
    hdr="HDR",
    version="1.6.9.1",
)

session = FakeSession(FakeResponse(text=PLAYING_HTML))
controller = MpcBeController(
    configuration=FakeConfiguration(),
    session=session,
)

assert controller.is_configured() is True
assert controller.is_reachable() is True
playing = controller.now_playing()

assert session.calls[0]["url"] == (
    "http://127.0.0.1:24680/variables.html"
)
assert playing["path"] == r"C:\Media\Film.mkv"
assert playing["file"] == "Film.mkv"
assert playing["hdr"] == "HDR"
assert playing["display_refresh_managed"] is True
assert playing["audio_passthrough"] is True
assert playing["selected_audio_index"] is None
assert playing["selected_audio_name"] is None

print(
    "✓ Playback is read only from MPC-BE's variables.html template, "
    "with no audio-track information when there is no slave session "
    "(variables.html itself reports none)"
)

assert MpcBeController.REQUEST_TIMEOUT == 0.5
assert session.calls[0]["timeout"] == 0.5

print(
    "✓ REQUEST_TIMEOUT is short (0.5s, same as MPC-HC's), not the "
    "old 3.0s - MPC-BE's web interface is always 127.0.0.1, no "
    "user-configured host to tolerate extra latency for, and the old "
    "3.0s was found live 2026-10-02 to be paid in full on every "
    "single /api/mobile/players poll whenever MPC-BE wasn't running"
)


class FakeSlaveSession:

    def __init__(
        self,
        connected=True,
        track=(1, "TrueHD Atmos 7.1"),
        subtitle_track=(None, None),
        set_audio_result=True,
        set_subtitle_result=True,
        audio_names=None,
        subtitle_names=None,
    ):

        self.connected = connected
        self.track = track
        self.subtitle_track = subtitle_track
        self.calls = 0
        self.set_audio_result = set_audio_result
        self.set_subtitle_result = set_subtitle_result
        self.audio_track_set_to = None
        self.subtitle_track_set_to = None
        self.audio_names = audio_names or []
        self.subtitle_names = subtitle_names or []

    def is_connected(self):

        return self.connected

    def selected_audio_track(self):

        self.calls += 1
        return self.track

    def selected_subtitle_track(self):

        return self.subtitle_track

    def set_audio_track(self, index):

        self.audio_track_set_to = index
        return self.set_audio_result

    def set_subtitle_track(self, index):

        self.subtitle_track_set_to = index
        return self.set_subtitle_result

    def audio_track_names(self):

        return self.audio_names

    def subtitle_track_names(self):

        return self.subtitle_names

    def list_audio_tracks(self):

        self.calls += 1
        return self.audio_names, self.track[0]

    def list_subtitle_tracks(self):

        return self.subtitle_names, self.subtitle_track[0]


slave_session = FakeSlaveSession()
slave_controller = MpcBeController(
    configuration=FakeConfiguration(),
    session=FakeSession(FakeResponse(text=PLAYING_HTML)),
    slave_session=slave_session,
)
slave_playing = slave_controller.now_playing()

assert slave_session.calls == 1
assert slave_playing["selected_audio_index"] == 1
assert slave_playing["selected_audio_name"] == "TrueHD Atmos 7.1"

print(
    "✓ A connected slave session's selected audio track is folded into "
    "now_playing() - the WM_COPYDATA channel variables.html doesn't have"
)

disconnected_session = FakeSlaveSession(connected=False)
disconnected_controller = MpcBeController(
    configuration=FakeConfiguration(),
    session=FakeSession(FakeResponse(text=PLAYING_HTML)),
    slave_session=disconnected_session,
)
disconnected_playing = disconnected_controller.now_playing()

assert disconnected_session.calls == 0
assert disconnected_playing["selected_audio_index"] is None
assert disconnected_playing["selected_audio_name"] is None

print(
    "✓ A slave session that isn't connected yet is never queried, and "
    "playback falls back to no audio-track information"
)


class ExplodingSlaveSession:

    def is_connected(self):

        return True

    def selected_audio_track(self):

        raise OSError("SendMessageTimeoutW failed")


exploding_controller = MpcBeController(
    configuration=FakeConfiguration(),
    session=FakeSession(FakeResponse(text=PLAYING_HTML)),
    slave_session=ExplodingSlaveSession(),
)
exploding_playing = exploding_controller.now_playing()

assert exploding_playing["selected_audio_index"] is None
assert exploding_playing["selected_audio_name"] is None

print(
    "✓ A slave-session failure never breaks ordinary playback detection - "
    "it just falls back to no audio-track information"
)

track_session = FakeSlaveSession()
track_controller = MpcBeController(
    configuration=FakeConfiguration(),
    session=FakeSession(FakeResponse(text=PLAYING_HTML)),
    slave_session=track_session,
)

assert track_controller.set_audio_track(2) is True
assert track_session.audio_track_set_to == 1

assert track_controller.set_subtitle_track(3) is True
assert track_session.subtitle_track_set_to == 2

assert track_controller.set_subtitle_track(-1) is True
assert track_session.subtitle_track_set_to == -1

print(
    "✓ set_audio_track()/set_subtitle_track() reach MPC-BE over the "
    "same slave session now_playing()'s track read already uses, "
    "translating the 1-based position (position 2 -> slave index 1) "
    "into MPC-BE's own zero-based slave protocol - confirmed live "
    "(2026-09-28) that sending the position unshifted picked the "
    "wrong track, or no track at all past the end of the list; -1 "
    "(subtitles off) passes through untranslated since MPC-BE's own "
    "protocol already uses -1 the same way"
)

assert track_controller.set_audio_track(0) is False

print(
    "✓ Position 0 is refused rather than silently landing on the "
    "wrong track - 1 is always the first track, never 0"
)

no_session_controller = MpcBeController(
    configuration=FakeConfiguration(),
    session=FakeSession(FakeResponse(text=PLAYING_HTML)),
    slave_session=FakeSlaveSession(connected=False),
)
assert no_session_controller.set_audio_track(1) is False
assert no_session_controller.set_subtitle_track(1) is False

print(
    "✓ Track switching without a connected slave session is refused "
    "plainly, not attempted"
)


class ExplodingTrackSession:

    def is_connected(self):

        return True

    def set_audio_track(self, index):

        raise OSError("SendMessageTimeoutW failed")

    def set_subtitle_track(self, index):

        raise OSError("SendMessageTimeoutW failed")


exploding_track_controller = MpcBeController(
    configuration=FakeConfiguration(),
    session=FakeSession(FakeResponse(text=PLAYING_HTML)),
    slave_session=ExplodingTrackSession(),
)
assert exploding_track_controller.set_audio_track(1) is False
assert exploding_track_controller.set_subtitle_track(1) is False

print(
    "✓ A slave-session failure while switching tracks is reported as "
    "false, not a crash"
)

tracks_session = FakeSlaveSession(
    track=(1, "English AC3 5.1"),
    subtitle_track=(1, "Spanish"),
    audio_names=["English TrueHD Atmos 7.1", "English AC3 5.1"],
    subtitle_names=["English (SDH)", "Spanish", "French"],
)
tracks_controller = MpcBeController(
    configuration=FakeConfiguration(),
    session=FakeSession(FakeResponse(text=PLAYING_HTML)),
    slave_session=tracks_session,
)
listed = tracks_controller.tracks()

assert listed["audio"] == [
    {"index": 1, "label": "English TrueHD Atmos 7.1", "selected": False},
    {"index": 2, "label": "English AC3 5.1", "selected": True},
]
assert listed["subtitle"] == [
    {"index": 1, "label": "English (SDH)", "selected": False},
    {"index": 2, "label": "Spanish", "selected": True},
    {"index": 3, "label": "French", "selected": False},
]

print(
    "✓ tracks() lists every real track name over the slave session, "
    "with the same 1-based position set_audio_track()/"
    "set_subtitle_track() expect"
)
print(
    "✓ tracks() marks whichever track the slave session's own "
    "list_audio_tracks()/list_subtitle_tracks() report as active, "
    "from one round trip per track type rather than two"
)

no_session_tracks_controller = MpcBeController(
    configuration=FakeConfiguration(),
    session=FakeSession(FakeResponse(text=PLAYING_HTML)),
    slave_session=FakeSlaveSession(connected=False),
)
assert no_session_tracks_controller.tracks() is None

print(
    "✓ tracks() without a connected slave session is None, not a crash"
)

stopped_html = variables_html(
    file="Film.mkv",
    filepath=r"C:\Media\Film.mkv",
    state="0",
    hdr="HDR",
    version="1.6.9.1",
)
stopped_controller = MpcBeController(
    configuration=FakeConfiguration(),
    session=FakeSession(FakeResponse(text=stopped_html)),
)
assert stopped_controller.now_playing() is None

print("✓ MPC-BE's retained path after Stop is not mistaken for playback")

idle_html = variables_html(
    file="",
    filepath="",
    state="2",
    hdr="n/a",
    version="1.6.9.1",
)
idle_controller = MpcBeController(
    configuration=FakeConfiguration(),
    session=FakeSession(FakeResponse(text=idle_html)),
)
assert idle_controller.is_reachable() is True
assert idle_controller.now_playing() is None

print(
    "✓ An empty file path is never treated as playback, even if state "
    "claims Running"
)

for html_text in (
    "<html><body>Not MPC-BE at all</body></html>",
    variables_html(file="Film.mkv", state="2"),
    "",
):
    invalid = MpcBeController(
        configuration=FakeConfiguration(),
        session=FakeSession(FakeResponse(text=html_text)),
    )
    assert invalid.is_reachable() is False

print(
    "✓ An unrelated local web page is never accepted as MPC-BE's "
    "variables.html"
)

for invalid_port in (0, 65536, -1, "2.5", "bad", True):
    try:
        MpcBeController.validate_port(invalid_port)
        raise AssertionError(invalid_port)
    except MpcBeConfigurationError:
        pass

assert MpcBeController.validate_port("") == 13579
assert MpcBeController.validate_port("13579") == 13579

print("✓ The local web-interface port is bounded and defaults to 13579")

unreachable = MpcBeController(
    configuration=FakeConfiguration(),
    session=FakeSession(error=OSError("not listening")),
)
assert unreachable.is_reachable() is False
assert unreachable.now_playing() is None

print("✓ A closed web interface is treated as simply unreachable")


NOT_INSTALLED_ENV = {
    "ProgramFiles": r"C:\DoesNotExist",
    "ProgramFiles(x86)": r"C:\AlsoNot",
}


class FakeSlaveSession:

    def __init__(self, connected):

        self.connected = connected

    def is_connected(self):

        return self.connected


not_installed = MpcBeController(
    configuration=FakeConfiguration(),
    environment=NOT_INSTALLED_ENV,
)
status = not_installed.status()
assert status["state"] == "unavailable"
assert status["installed"] is False
assert status["can_launch"] is False

print(
    "✓ status() reports unavailable when MPC-BE isn't found at any "
    "known install path"
)

installed_idle = MpcBeController(
    configuration=FakeConfiguration(),
    environment=NOT_INSTALLED_ENV,
)
installed_idle._shared_slave_session_getter = lambda: None
# installed_path() itself needs a real environment lookup to say True;
# patch it narrowly rather than requiring a real MPC-BE install on the
# machine running this test.
import app.mpc_be_controller as mpc_be_controller_module  # noqa: E402

_real_installed_path = (
    mpc_be_controller_module.MpcBeSlaveSession.installed_path
)
mpc_be_controller_module.MpcBeSlaveSession.installed_path = (
    staticmethod(lambda environment=None: r"C:\Program Files\MPC-BE\mpc-be64.exe")
)

try:
    status = installed_idle.status()
    assert status["state"] == "not_connected"
    assert status["installed"] is True
    assert status["running"] is False
    assert status["can_launch"] is True

    print(
        "✓ status() reports not_connected when MPC-BE is installed but "
        "no slave session is active"
    )

    connected_controller = MpcBeController(
        configuration=FakeConfiguration(),
    )
    connected_controller._shared_slave_session_getter = (
        lambda: FakeSlaveSession(connected=True)
    )
    status = connected_controller.status()
    assert status["state"] == "ready"
    assert status["running"] is True
    assert status["ready"] is True

    print(
        "✓ status() reports ready when a slave session (from any "
        "MpcBeController instance - the shared-session fallback) is "
        "connected"
    )

    already_running = MpcBeController(configuration=FakeConfiguration())
    already_running._shared_slave_session_getter = (
        lambda: FakeSlaveSession(connected=True)
    )
    starter_calls = []
    already_running._slave_session_starter = (
        lambda: starter_calls.append(1)
    )
    result = already_running.launch()
    assert result["ok"] is True
    assert starter_calls == []

    print(
        "✓ launch() does not start a second MPC-BE instance when one is "
        "already connected in slave mode"
    )

    unavailable_controller = MpcBeController(
        configuration=FakeConfiguration(),
        environment=NOT_INSTALLED_ENV,
    )
    mpc_be_controller_module.MpcBeSlaveSession.installed_path = (
        staticmethod(lambda environment=None: None)
    )
    unavailable_controller._shared_slave_session_getter = lambda: None
    result = unavailable_controller.launch()
    assert result["ok"] is False

    print("✓ launch() refuses when MPC-BE isn't installed at all")

    mpc_be_controller_module.MpcBeSlaveSession.installed_path = (
        staticmethod(lambda environment=None: r"C:\Program Files\MPC-BE\mpc-be64.exe")
    )

    succeeding = MpcBeController(configuration=FakeConfiguration())
    succeeding._shared_slave_session_getter = lambda: None
    succeeding._slave_session_starter = lambda: None
    result = succeeding.launch()
    assert result["ok"] is True

    print("✓ launch() succeeds when the slave session starts cleanly")

    failing = MpcBeController(configuration=FakeConfiguration())
    failing._shared_slave_session_getter = lambda: None

    def _raise():
        raise MpcBeSlaveError("MPC-BE did not report its handshake in time.")

    failing._slave_session_starter = _raise
    result = failing.launch()
    assert result["ok"] is False
    assert "handshake" in result["message"]

    print(
        "✓ launch() reports a clear failure when the slave handshake "
        "doesn't complete, instead of raising"
    )
finally:
    mpc_be_controller_module.MpcBeSlaveSession.installed_path = (
        _real_installed_path
    )

# toggle_pause()/close() - built 2026-10-01 while extending MPC-BE
# support to match MPC-HC's Pause/Stop/Close buttons. MPC-BE's own
# web interface has the same /command.html?wm_command=<id> endpoint
# MPC-HC's does, and its own resource.h defines identical numbering
# (889 for ID_PLAY_PLAYPAUSE) - both read directly from MPC-BE's own
# source, not assumed from MPC-HC just because the products share
# heritage. NOT YET LIVE-VERIFIED against a real running MPC-BE - see
# MpcBeController.PLAY_PAUSE_TOGGLE_COMMAND's own comment.
pause_session = FakeSession(response=FakeResponse(status_code=200))
pausable = MpcBeController(
    configuration=FakeConfiguration(),
    session=pause_session,
    process_iter=lambda _fields: [],
)

assert pausable.toggle_pause() is True
assert pause_session.calls[0]["url"] == (
    "http://127.0.0.1:24680/command.html?wm_command=889"
)

print(
    "✓ toggle_pause() sends MPC-BE's own ID_PLAY_PLAYPAUSE command "
    "(889), read from its own real source - not yet live-confirmed "
    "the same way MPC-HC's 889 was"
)

failed_pause = MpcBeController(
    configuration=FakeConfiguration(),
    session=FakeSession(error=OSError("not listening")),
    process_iter=lambda _fields: [],
).toggle_pause()

assert failed_pause is False

print(
    "✓ toggle_pause() when MPC-BE's web interface isn't reachable is "
    "refused plainly, not a crash"
)

not_running_close = MpcBeController(
    configuration=FakeConfiguration(),
    session=FakeSession(error=OSError("not listening")),
    process_iter=lambda _fields: [],
).close()

assert not_running_close["ok"] is False
assert "not running" in not_running_close["message"]

print("✓ Closing MPC-BE when it isn't running is refused plainly")

running_process = SimpleNamespace(
    info={"name": "mpc-be64.exe", "pid": 888}
)

close_activator = FakeActivator(close_result=True)
closeable = MpcBeController(
    configuration=FakeConfiguration(),
    session=FakeSession(error=OSError("not listening")),
    process_iter=lambda _fields: [running_process],
    window_activator=close_activator,
)

close_result = closeable.close()

assert close_result == {"ok": True, "message": "MPC-BE was closed."}
assert close_activator.close_calls == [
    {
        "process_ids": {888},
        "title_hint": "MPC-BE",
        "timeout": 10.0,
    }
]

print(
    "✓ Closing a running MPC-BE sends it the same WM_CLOSE message "
    "its own titlebar X button does - the same mechanism MPC-HC's "
    "close() uses, on the assumption MPC-BE's own resume-position "
    "save behaves the same way (not yet separately confirmed live)"
)

failed_close = MpcBeController(
    configuration=FakeConfiguration(),
    session=FakeSession(error=OSError("not listening")),
    process_iter=lambda _fields: [running_process],
    window_activator=FakeActivator(close_result=False),
).close()

assert failed_close["ok"] is False
assert "could not close" in failed_close["message"]

print(
    "✓ A failed MPC-BE close is reported plainly, not a false success"
)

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


def be_controller_with(reservations, port=13580, hc_port=13579):
    configuration = FakeConfiguration(port=port)
    configuration.playback["mpc_hc_port"] = hc_port

    return MpcBeController(
        configuration=configuration,
        session=FakeSession(error=OSError("not listening")),
        port_reservations=reservations,
    )


assert be_controller_with(FakeReservations()).port_problem() is None

be_problem = be_controller_with(
    FakeReservations(reserved={13580})
).port_problem()

assert be_problem["port"] == 13580
assert "Windows has taken over" in be_problem["message"]
assert "not a fault in MPC-BE" in be_problem["message"]
assert "View > Options > Webinterface" in be_problem["message"]

print(
    "✓ When Windows has reserved MPC-BE's port, port_problem() says "
    "so in plain words, with MPC-BE's own menu path"
)

assert be_problem["suggested_port"] == 24681
assert 'change "Listen on Port" to 24681' in be_problem["message"]

print(
    "✓ MPC-BE is offered the SECOND free number, leaving the first "
    "for MPC-HC - found 2026-10-03 on Richard's PC, where both were "
    "blocked at once and both were first told to use 24680"
)

assert be_controller_with(
    FakeReservations(reserved={13580}), hc_port=24681
).port_problem()["suggested_port"] == 24682

print(
    "✓ The suggestion also skips whatever MPC-HC is already set to"
)

be_none_free = be_controller_with(
    FakeReservations(reserved={13580}, free=())
).port_problem()

assert be_none_free["suggested_port"] is None
assert "None" not in be_none_free["message"]


class ExplodingReservations:

    def is_reserved(self, port):
        raise OSError("netsh is missing")


assert be_controller_with(ExplodingReservations()).port_problem() is None

print(
    "✓ No free number, or the check itself failing, never produces "
    "a broken message or a crash"
)

print()
print("✓ MPC-BE controller test passed")
