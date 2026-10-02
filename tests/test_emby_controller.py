import socket
from unittest.mock import patch

from app.emby_controller import (
    EmbyConfigurationError,
    EmbyController,
)
from app.secure_settings import SecureSettingsError, SecureSettingsStore


# Stand-in DNS, so the host-name checks never depend on the real
# network. A name that isn't listed fails to resolve, like a
# switched-off "*.local" server.
DNS_ANSWERS = {
    "localhost": ["127.0.0.1", "::1"],
    "media-box": ["192.168.1.50", "fe80::1%12"],
    "media.attacker.example": ["8.8.8.8"],
    "mixed.example": ["192.168.1.50", "8.8.8.8"],
    # 8.8.8.8 written as a single decimal number, which Windows accepts
    # as a host name.
    "134744072": ["8.8.8.8"],
}


def fake_getaddrinfo(host, *_args, **_kwargs):

    if host not in DNS_ANSWERS:
        raise socket.gaierror(11001, "No such host is known.")

    return [
        (
            socket.AF_INET6 if ":" in address else socket.AF_INET,
            socket.SOCK_STREAM,
            6,
            "",
            (address, 0),
        )
        for address in DNS_ANSWERS[host]
    ]


class RecordingSession:
    """Records every request a controller tries to send (and fails
    it), to prove whether a stored key or password left the PC."""

    def __init__(self):

        self.calls = []

    def get(self, url, **kwargs):

        self.calls.append((url, kwargs))
        raise OSError("offline")

    def post(self, url, **kwargs):

        self.calls.append((url, kwargs))
        raise OSError("offline")


print("=" * 60)
print("EMBY CONTROLLER TEST")
print("=" * 60)
print()


class FakeConfiguration:

    def __init__(self, host="", device_name=""):

        self.host = host
        self.device_name = device_name

    def read(self, kind):

        return {
            "playback": {
                "emby_host": self.host,
                "emby_device_name": self.device_name,
                # Jellyfin's saved address must never be mistaken for
                # Emby's.
                "jellyfin_host": "10.9.9.9:8096",
            }
        }


class FakeSecureSettings:

    EMBY_API_KEY = SecureSettingsStore.EMBY_API_KEY

    def __init__(self, key=""):

        self.key = key

    def get(self, name):

        return self.key if name == self.EMBY_API_KEY else None


class BrokenSecureSettings:

    EMBY_API_KEY = SecureSettingsStore.EMBY_API_KEY

    def get(self, name):

        raise SecureSettingsError("locked")


class FakeResponse:

    def __init__(self, status_code=200, payload=None):

        self.status_code = status_code
        self._payload = payload

    def json(self):

        if self._payload is None:
            raise ValueError("no payload")

        return self._payload


class FakeSession:

    def __init__(
        self,
        response=None,
        error=None,
        by_path=None,
        post_response=None,
    ):

        self.response = response
        self.error = error
        self.by_path = by_path or {}
        self.post_response = post_response
        self.calls = []
        self.post_calls = []

    def get(self, url, headers=None, timeout=None):

        self.calls.append(
            {"url": url, "headers": headers, "timeout": timeout}
        )

        if self.error is not None:
            raise self.error

        for path, response in self.by_path.items():
            if url.endswith(path):
                return response

        return self.response

    def post(self, url, headers=None, json=None, timeout=None):

        self.post_calls.append(
            {
                "url": url,
                "headers": headers,
                "json": json,
                "timeout": timeout,
            }
        )

        if self.error is not None:
            raise self.error

        return self.post_response


KEY = "0123456789abcdef0123456789abcdef"
HOST = "192.168.1.50:8097"


def make(host=HOST, device_name="", key=KEY, session=None, hostname=None):

    return EmbyController(
        configuration=FakeConfiguration(host, device_name),
        secure_settings=FakeSecureSettings(key=key),
        session=session or FakeSession(response=FakeResponse(200, [])),
        hostname=hostname or (lambda: "HTPC"),
    )


# ---- Configured ----------------------------------------------------

assert make().is_configured() is True
assert make(host="").is_configured() is False
assert make(key="").is_configured() is False

locked = EmbyController(
    configuration=FakeConfiguration(HOST),
    secure_settings=BrokenSecureSettings(),
    session=FakeSession(),
)
assert locked.is_configured() is False

print("✓ Emby is configured only with both a saved address and API key")

# ---- Address validation -------------------------------------------

dns_lookup = patch(
    "app.network_address.socket.getaddrinfo",
    side_effect=fake_getaddrinfo,
)
fake_dns = dns_lookup.start()

assert EmbyController.validate_host("") == ""
assert EmbyController.validate_host("192.168.1.50") == "192.168.1.50"
assert EmbyController.validate_host("127.0.0.1:8097") == "127.0.0.1:8097"
assert EmbyController.validate_host("localhost:8097") == "localhost:8097"
assert EmbyController.validate_host("emby.local") == "emby.local"
assert (
    EmbyController.validate_host("http://192.168.1.50:8097")
    == "http://192.168.1.50:8097"
)

try:
    EmbyController.validate_host("8.8.8.8")
    raise AssertionError("A public IP address was accepted")
except EmbyConfigurationError as error:
    assert "Emby" in str(error)
    assert "local network" in str(error)

for unsafe in (
    "host/with?bad#chars",
    "http://user:pass@192.168.1.50",
    "192.168.1.50/emby/web",
    "ftp://192.168.1.50",
):
    try:
        EmbyController.validate_host(unsafe)
        raise AssertionError(f"An unsafe address was accepted: {unsafe}")
    except EmbyConfigurationError as error:
        assert "Emby" in str(error)

assert EmbyController.validate_device_name("  Chrome ") == "Chrome"

try:
    EmbyController.validate_device_name("bad\x00name")
    raise AssertionError("A control character was accepted")
except EmbyConfigurationError:
    pass

print("✓ Emby's address is restricted to a safe local network address")

SECRET = KEY

# ---- Host names are resolved, not just shape-checked ---------------

# Literal IPs are still checked directly (regression).
assert EmbyController.validate_host("127.0.0.1") == "127.0.0.1"
assert EmbyController.validate_host("10.0.0.5:8097") == "10.0.0.5:8097"

try:
    EmbyController.validate_host("8.8.8.8:8097")
    raise AssertionError("A public IP address was accepted")
except EmbyConfigurationError as error:
    assert "local network" in str(error)

# The security fix: a name used to pass on its shape alone, so one
# pointing at an internet server could receive the stored secret.
for public_name in (
    "media.attacker.example:8097",
    "https://media.attacker.example:8097",
    "mixed.example:8097",
    "134744072:8097",
):
    try:
        EmbyController.validate_host(public_name)
        raise AssertionError(
            f"A name resolving to a public address was accepted: "
            f"{public_name}"
        )
    except EmbyConfigurationError as error:
        assert "local network" in str(error)

# A name that resolves only to local addresses is still accepted.
assert EmbyController.validate_host("media-box:8097") == "media-box:8097"
assert EmbyController.validate_host("localhost:8097") == "localhost:8097"

# A name that can't be resolved right now (a switched-off *.local
# server) is still accepted - it is re-checked before any request.
assert EmbyController.validate_host("offline.local") == "offline.local"

# Re-reading an already-saved profile checks the shape only, with no
# DNS lookup on every read.
fake_dns.reset_mock()
assert EmbyController.validate_host(
    "media.attacker.example",
    resolve=False,
) == "media.attacker.example"
assert fake_dns.call_count == 0

print(
    "✓ Emby's host name is resolved, and refused if it points "
    "outside the local network"
)


def attempted_requests(host):

    session = RecordingSession()
    controller = make(host=host, key=SECRET, session=session)
    controller.is_reachable()

    return session.calls


# Checked again right before sending: a saved name that points (or has
# since been re-pointed) outside the local network, or can't be
# resolved at all, never receives the stored secret.
assert attempted_requests("media.attacker.example:8097") == []
assert attempted_requests("mixed.example:8097") == []
assert attempted_requests("offline.local:8097") == []
assert attempted_requests("8.8.8.8:8097") == []

for local_host in ("media-box:8097", "192.168.1.50:8097"):
    sent = attempted_requests(local_host)
    assert len(sent) == 1
    assert sent[0][0].startswith(f"http://{local_host}/")
    assert SECRET in repr(sent[0][1])

dns_lookup.stop()

print(
    "✓ Emby's stored secret is only ever sent to a host that "
    "resolves to the local network"
)

# ---- Requests: which URL, which header -----------------------------

auth_session = FakeSession(response=FakeResponse(200, []))
auth_controller = make(session=auth_session)
assert auth_controller.is_reachable() is True
call = auth_session.calls[0]

# Verified against Emby Server 4.10: an API key goes in X-Emby-Token,
# and the routes work without an /emby prefix.
assert call["headers"] == {"X-Emby-Token": KEY}
assert call["url"] == "http://192.168.1.50:8097/Sessions"
assert call["timeout"] == EmbyController.REQUEST_TIMEOUT
# The key is never put in the address, where it could reach a log.
assert KEY not in call["url"]
assert "api_key" not in call["url"]

with_scheme = make(
    host="http://192.168.1.50:8097/",
    session=auth_session,
)
with_scheme.is_reachable()
assert auth_session.calls[-1]["url"] == "http://192.168.1.50:8097/Sessions"

print("✓ Requests carry the key in Emby's own header, never in the URL")

# ---- Whose playback counts -----------------------------------------


def playing(name="A Movie", **fields):

    session = {"NowPlayingItem": {"Id": "1", "Name": name}}
    session.update(fields)

    return session


def now_playing(sessions, **kwargs):

    controller = make(
        session=FakeSession(response=FakeResponse(200, sessions)),
        **kwargs,
    )

    return controller.now_playing()


assert now_playing([{"Client": "Emby Web"}, {"NowPlayingItem": None}]) is None

# A phone or tablet elsewhere in the house is never this PC's playback,
# even when it is the only thing playing.
assert (
    now_playing(
        [
            playing(
                Client="Emby for Android",
                DeviceName="Sams Galaxy",
                RemoteEndPoint="192.168.1.77",
            )
        ]
    )
    is None
)

print("✓ Someone else's device on the shared server is never picked up")

# Loopback in every spelling Emby or Windows can produce.
for endpoint in (
    "127.0.0.1",
    "::1",
    "::ffff:127.0.0.1",
    "127.0.0.1:53211",
    "[::1]:53211",
    "localhost",
):
    assert (
        now_playing(
            [playing(DeviceName="Chrome", RemoteEndPoint=endpoint)]
        )
        is not None
    ), endpoint

# ...and none of the look-alikes.
for endpoint in (
    "192.168.1.77",
    "::ffff:192.168.1.77",
    "192.168.1.77:53211",
    "172.17.0.1",
    "",
    None,
    "not an address",
):
    assert (
        now_playing(
            [playing(DeviceName="Chrome", RemoteEndPoint=endpoint)]
        )
        is None
    ), endpoint

print("✓ A loopback connection is recognised however it is written")

# Emby's own app on this PC is recognised by the PC's name, even when
# it reaches a Docker-hosted server through the Docker gateway.
found = now_playing(
    [
        playing(
            "Not This One",
            DeviceName="Sams Galaxy",
            RemoteEndPoint="192.168.1.77",
        ),
        playing(
            "A Movie",
            Client="Emby Theater",
            DeviceName="htpc",
            RemoteEndPoint="172.17.0.1",
        ),
    ]
)
assert found is not None
assert found["NowPlayingItem"]["Name"] == "A Movie"

print("✓ This PC's own Emby app is recognised by the PC's name")

docker_browser = [
    playing(
        Client="Emby Web",
        DeviceName="Chrome",
        RemoteEndPoint="172.17.0.1",
    )
]
assert now_playing(docker_browser) is None
assert now_playing(docker_browser, device_name="Chrome") is not None
assert now_playing(docker_browser, device_name="Firefox") is None

print("✓ A named device is an opt-in, never trusted unless set")

# ---- Failure handling ----------------------------------------------

failing = make(session=FakeSession(error=OSError("connection refused")))
assert failing.is_reachable() is False
assert failing.now_playing() is None

for status in (401, 403, 404, 500):
    denied = make(session=FakeSession(response=FakeResponse(status)))
    assert denied.is_reachable() is False
    assert denied.now_playing() is None

not_json = make(session=FakeSession(response=FakeResponse(200, None)))
assert not_json.is_reachable() is False

not_a_list = make(
    session=FakeSession(response=FakeResponse(200, {"oops": True}))
)
assert not_a_list.now_playing() is None

print("✓ A network error or bad reply is 'unreachable', never raised")

timeout_session = FakeSession(response=FakeResponse(200, []))
timeout_controller = make(session=timeout_session)

timeout_controller.now_playing(timeout=0.5)

assert timeout_session.calls[0]["timeout"] == 0.5

timeout_controller.now_playing()

assert timeout_session.calls[1]["timeout"] == (
    EmbyController.REQUEST_TIMEOUT
)

print(
    "✓ now_playing() accepts an optional short timeout override - "
    "found live 2026-10-02 (same issue as Jellyfin/MPC-BE/Kodi) that "
    "the mobile catalog's own 'is anything playing' check paid "
    "Emby's full REQUEST_TIMEOUT on every single poll whenever it "
    "was unreachable, one of several contributors to an ~8s Quick "
    "Launch load. With no override, it keeps using the full, more "
    "tolerant REQUEST_TIMEOUT real callers need"
)

# ---- Track switching -------------------------------------------------

MEDIA_STREAMS = [
    {"Index": 0, "Type": "Video"},
    {"Index": 1, "Type": "Audio"},
    {"Index": 2, "Type": "Audio"},
    {"Index": 3, "Type": "Audio"},
    {"Index": 4, "Type": "Subtitle"},
    {"Index": 5, "Type": "Subtitle"},
    {"Index": 6, "Type": "Subtitle"},
]

local_session = playing(
    "A Movie",
    Id="sess-1",
    DeviceName="htpc",
    RemoteEndPoint="127.0.0.1",
)
local_session["NowPlayingItem"]["MediaStreams"] = MEDIA_STREAMS

track_session = FakeSession(
    response=FakeResponse(200, [local_session]),
    post_response=FakeResponse(204),
)
track_controller = make(session=track_session)

assert track_controller.set_audio_track(2) is True
assert track_session.post_calls[0]["url"] == (
    "http://192.168.1.50:8097/Sessions/sess-1/Command"
)
assert track_session.post_calls[0]["json"] == {
    "Name": "SetAudioStreamIndex",
    "Arguments": {"Index": "2"},
}
assert track_session.post_calls[0]["headers"] == {"X-Emby-Token": KEY}

print(
    "✓ set_audio_track() posts Jellyfin's own GeneralCommand shape "
    "(command name in the body, Index as a string) - Emby's own "
    "published docs describe a URL-path command with Index as a real "
    "number instead, but confirmed live (2026-09-28) that this server "
    "version silently accepts that request and does nothing with it; "
    "GeneralCommand is what actually moves PlayState.AudioStreamIndex"
)

# Emby shares Jellyfin's own combined MediaStreams numbering (video,
# then every audio track, then every subtitle track, all in one list) -
# "the 1st subtitle track" has to be translated into that combined
# index (4, after 3 audio tracks), confirmed live for both servers.
assert track_controller.set_subtitle_track(1) is True
assert track_session.post_calls[1]["json"] == {
    "Name": "SetSubtitleStreamIndex",
    "Arguments": {"Index": "4"},
}

assert track_controller.set_subtitle_track(-1) is True
assert track_session.post_calls[2]["json"] == {
    "Name": "SetSubtitleStreamIndex",
    "Arguments": {"Index": "-1"},
}

print(
    "✓ set_subtitle_track() translates a track position into Emby's "
    "own combined MediaStreams index the same way, and still passes "
    "-1 (subtitles off) through untranslated - confirmed live that -1 "
    "turns subtitles off natively, same as Jellyfin"
)

assert track_controller.set_subtitle_track(9) is False

print(
    "✓ A track position beyond what the file actually has is refused, "
    "never sent as a guess"
)

close_session_payload = playing(
    "A Movie",
    Id="sess-stop-1",
    DeviceName="htpc",
    RemoteEndPoint="127.0.0.1",
)
close_session = FakeSession(
    response=FakeResponse(200, [close_session_payload]),
    post_response=FakeResponse(204),
)
close_controller = make(session=close_session)

close_result = close_controller.close()
assert close_result == {"ok": True, "message": "Emby was stopped."}
assert close_session.post_calls[-1]["url"] == (
    "http://192.168.1.50:8097/Sessions/sess-stop-1/Playing/Stop"
)
assert close_session.post_calls[-1]["json"] == {}
assert close_session.post_calls[-1]["headers"] == {"X-Emby-Token": KEY}

print(
    "✓ close() finds this PC's own session and sends the same "
    "Playing/Stop shape Jellyfin uses - not yet confirmed live against "
    "a real Emby server, unlike the track-switch calls above"
)

no_session_close_controller = make(
    session=FakeSession(response=FakeResponse(200, []))
)
assert no_session_close_controller.close() == {
    "ok": False,
    "message": "Emby is not playing anything right now.",
}

print(
    "✓ Stopping when nothing is playing locally is refused with a "
    "clear error, not a crash or a silent no-op"
)

playing_pause_payload = playing(
    "A Movie",
    Id="sess-pause-1",
    DeviceName="htpc",
    RemoteEndPoint="127.0.0.1",
    PlayState={"IsPaused": False},
)
playing_pause_session = FakeSession(
    response=FakeResponse(200, [playing_pause_payload]),
    post_response=FakeResponse(204),
)
playing_pause_controller = make(session=playing_pause_session)

assert playing_pause_controller.toggle_pause() is True
assert playing_pause_session.post_calls[-1]["url"] == (
    "http://192.168.1.50:8097/Sessions/sess-pause-1/Playing/Pause"
)

print(
    "✓ toggle_pause() while playing reads the session's own reported "
    "PlayState.IsPaused and sends Playing/Pause - modelled on "
    "Jellyfin's own confirmed-working shape and Emby's own documented "
    "Playstate command family, not yet confirmed live against a real "
    "Emby server, same caution as close()'s own Playing/Stop above"
)

paused_payload = playing(
    "A Movie",
    Id="sess-pause-2",
    DeviceName="htpc",
    RemoteEndPoint="127.0.0.1",
    PlayState={"IsPaused": True},
)
paused_session = FakeSession(
    response=FakeResponse(200, [paused_payload]),
    post_response=FakeResponse(204),
)
paused_controller = make(session=paused_session)

assert paused_controller.toggle_pause() is True
assert paused_session.post_calls[-1]["url"] == (
    "http://192.168.1.50:8097/Sessions/sess-pause-2/Playing/Unpause"
)

print(
    "✓ toggle_pause() while already paused reads the same state and "
    "sends Playing/Unpause instead, one button either direction - "
    "same shape as Jellyfin's own toggle_pause()"
)

no_session_pause_controller = make(
    session=FakeSession(response=FakeResponse(200, []))
)
assert no_session_pause_controller.toggle_pause() is False

print(
    "✓ toggle_pause() with no identifiable local session is refused, "
    "never attempted against someone else's session"
)

no_session_controller = make(
    session=FakeSession(response=FakeResponse(200, []))
)
assert no_session_controller.set_audio_track(1) is False

print(
    "✓ Track switching with no local session found is reported as "
    "false, not a crash"
)

LABELLED_MEDIA_STREAMS = [
    {"Index": 0, "Type": "Video"},
    {
        "Index": 1,
        "Type": "Audio",
        "DisplayTitle": "English - Dolby TrueHD Atmos 7.1 - Default",
        "Language": "eng",
    },
    {
        "Index": 2,
        "Type": "Audio",
        "DisplayTitle": "English - Dolby Digital 5.1",
        "Language": "eng",
    },
    {
        "Index": 4,
        "Type": "Subtitle",
        "DisplayTitle": "English (SDH)",
        "Language": "eng",
    },
    {
        "Index": 5,
        "Type": "Subtitle",
        "DisplayTitle": "Spanish",
        "Language": "spa",
    },
]

labelled_session = playing(
    "A Movie",
    Id="sess-2",
    DeviceName="htpc",
    RemoteEndPoint="127.0.0.1",
    PlayState={"AudioStreamIndex": 2, "SubtitleStreamIndex": 4},
)
labelled_session["NowPlayingItem"]["MediaStreams"] = LABELLED_MEDIA_STREAMS

tracks_controller = make(
    session=FakeSession(response=FakeResponse(200, [labelled_session]))
)
listed = tracks_controller.tracks()

assert listed["audio"] == [
    {
        "index": 1,
        "label": "English - Dolby TrueHD Atmos 7.1 - Default",
        "selected": False,
    },
    {
        "index": 2,
        "label": "English - Dolby Digital 5.1",
        "selected": True,
    },
]
assert listed["subtitle"] == [
    {"index": 1, "label": "English (SDH)", "selected": True},
    {"index": 2, "label": "Spanish", "selected": False},
]

print(
    "✓ tracks() lists every real track with its own DisplayTitle, "
    "re-numbered from Emby's combined MediaStreams index to the same "
    "1-based position set_audio_track()/set_subtitle_track() expect"
)
print(
    "✓ tracks() marks whichever stream PlayState.AudioStreamIndex/"
    "SubtitleStreamIndex point at, by Emby's own combined index"
)

no_session_tracks_controller = make(
    session=FakeSession(response=FakeResponse(200, []))
)
assert no_session_tracks_controller.tracks() is None

print(
    "✓ tracks() with no local session found is None, not a crash"
)

unreachable_track_controller = make(
    session=FakeSession(error=OSError("offline"))
)
assert unreachable_track_controller.set_audio_track(1) is False
assert unreachable_track_controller.set_subtitle_track(1) is False

print(
    "✓ Track switching while Emby is unreachable is reported as false"
)

# ---- Stream lookup ---------------------------------------------------

lookup_session = FakeSession(
    by_path={
        "/Users/user-1/Items/item-9": FakeResponse(
            200, {"Id": "item-9", "MediaSources": []}
        ),
    },
    response=FakeResponse(404),
)
lookup = make(session=lookup_session)

item = lookup.item_streams(
    {"UserId": "user-1", "NowPlayingItem": {"Id": "item-9"}}
)
assert item == {"Id": "item-9", "MediaSources": []}
assert lookup_session.calls[0]["headers"] == {"X-Emby-Token": KEY}
assert lookup.item_streams({"NowPlayingItem": {"Id": "item-9"}}) is None
assert lookup.item_streams({"UserId": "user-1"}) is None

print("✓ Stream details can be fetched for one item, nothing else")

# ---- Which server answers at the address ---------------------------

EMBY_REPLY = {
    "LocalAddresses": [],
    "RemoteAddresses": [],
    "ServerName": "MINI",
    "Version": "4.10.0.40",
    "Id": "7d1c9393fd094d6b9364cf09a7570f3a",
}
JELLYFIN_REPLY = {
    "LocalAddress": "http://172.17.0.3:8096",
    "ServerName": "TrickyHome",
    "Version": "12.0.0",
    "ProductName": "Jellyfin Server",
    "OperatingSystem": "",
    "Id": "2c44da19e94c4281ac4e2f4e77849b2d",
    "StartupWizardCompleted": True,
}

right = make(
    session=FakeSession(response=FakeResponse(200, EMBY_REPLY))
)
assert right.identify_server() == {"kind": "Emby", "name": "MINI"}

wrong = make(
    session=FakeSession(response=FakeResponse(200, JELLYFIN_REPLY))
)
assert wrong.identify_server() == {
    "kind": "Jellyfin",
    "name": "TrickyHome",
}

assert make(host="").identify_server() is None
assert make(session=FakeSession(error=OSError("down"))).identify_server() is None

print("✓ The controller can say which server really answers its address")

print()
print("✓ Emby controller test passed")
