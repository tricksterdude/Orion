from app.mpc_be_controller import (
    MpcBeConfigurationError,
    MpcBeController,
)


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


class FakeSlaveSession:

    def __init__(self, connected=True, track=(1, "TrueHD Atmos 7.1")):

        self.connected = connected
        self.track = track
        self.calls = 0

    def is_connected(self):

        return self.connected

    def selected_audio_track(self):

        self.calls += 1
        return self.track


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

print()
print("✓ MPC-BE controller test passed")
