import socket
from unittest.mock import patch

from app.jellyfin_controller import (
    JellyfinConfigurationError,
    JellyfinController,
    _reset_pending_selections,
)
from app.secure_settings import SecureSettingsStore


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
print("JELLYFIN CONTROLLER TEST")
print("=" * 60)
print()


class FakeConfiguration:

    def __init__(self, host="", device_name=""):

        self.host = host
        self.device_name = device_name

    def read(self, kind):

        return {
            "playback": {
                "jellyfin_host": self.host,
                "jellyfin_device_name": self.device_name,
            }
        }


class FakeSecureSettings:

    JELLYFIN_API_KEY = SecureSettingsStore.JELLYFIN_API_KEY

    def __init__(self, key=""):

        self.key = key

    def get(self, name):

        return self.key if name == self.JELLYFIN_API_KEY else None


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
        self, response=None, error=None, post_response=None
    ):

        self.response = response
        self.error = error
        self.post_response = post_response
        self.calls = []
        self.post_calls = []

    def get(self, url, headers=None, timeout=None):

        self.calls.append(
            {"url": url, "headers": headers, "timeout": timeout}
        )

        if self.error is not None:
            raise self.error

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

controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=FakeSession(
        response=FakeResponse(200, [])
    ),
)

assert controller.is_configured() is True

print("✓ A saved host and API key together mean Jellyfin is configured")

unconfigured = JellyfinController(
    configuration=FakeConfiguration(host=""),
    secure_settings=FakeSecureSettings(key=KEY),
    session=FakeSession(),
)

assert unconfigured.is_configured() is False

print("✓ A missing host means Jellyfin is not configured")

dns_lookup = patch(
    "app.network_address.socket.getaddrinfo",
    side_effect=fake_getaddrinfo,
)
fake_dns = dns_lookup.start()

assert JellyfinController.validate_host("192.168.1.50") == (
    "192.168.1.50"
)
assert JellyfinController.validate_host(
    "jellyfin.local"
) == "jellyfin.local"

try:
    JellyfinController.validate_host("8.8.8.8")
    raise AssertionError("A public IP address was accepted")
except JellyfinConfigurationError as error:
    assert "local network" in str(error)

try:
    JellyfinController.validate_host("host/with?bad#chars")
    raise AssertionError("An unsafe host string was accepted")
except JellyfinConfigurationError:
    pass

print(
    "✓ Jellyfin's host is restricted to a safe local network address, "
    "same as the receiver and television"
)

SECRET = KEY

# ---- Host names are resolved, not just shape-checked ---------------

# Literal IPs are still checked directly (regression).
assert JellyfinController.validate_host("127.0.0.1") == "127.0.0.1"
assert JellyfinController.validate_host("10.0.0.5:8096") == "10.0.0.5:8096"

try:
    JellyfinController.validate_host("8.8.8.8:8096")
    raise AssertionError("A public IP address was accepted")
except JellyfinConfigurationError as error:
    assert "local network" in str(error)

# The security fix: a name used to pass on its shape alone, so one
# pointing at an internet server could receive the stored secret.
for public_name in (
    "media.attacker.example:8096",
    "https://media.attacker.example:8096",
    "mixed.example:8096",
    "134744072:8096",
):
    try:
        JellyfinController.validate_host(public_name)
        raise AssertionError(
            f"A name resolving to a public address was accepted: "
            f"{public_name}"
        )
    except JellyfinConfigurationError as error:
        assert "local network" in str(error)

# A name that resolves only to local addresses is still accepted.
assert JellyfinController.validate_host("media-box:8096") == "media-box:8096"
assert JellyfinController.validate_host("localhost:8096") == "localhost:8096"

# A name that can't be resolved right now (a switched-off *.local
# server) is still accepted - it is re-checked before any request.
assert JellyfinController.validate_host("offline.local") == "offline.local"

# Re-reading an already-saved profile checks the shape only, with no
# DNS lookup on every read.
fake_dns.reset_mock()
assert JellyfinController.validate_host(
    "media.attacker.example",
    resolve=False,
) == "media.attacker.example"
assert fake_dns.call_count == 0

print(
    "✓ Jellyfin's host name is resolved, and refused if it points "
    "outside the local network"
)


def attempted_requests(host):

    session = RecordingSession()
    controller = JellyfinController(
        configuration=FakeConfiguration(host=host),
        secure_settings=FakeSecureSettings(key=SECRET),
        session=session,
    )
    controller.is_reachable()

    return session.calls


# Checked again right before sending: a saved name that points (or has
# since been re-pointed) outside the local network, or can't be
# resolved at all, never receives the stored secret.
assert attempted_requests("media.attacker.example:8096") == []
assert attempted_requests("mixed.example:8096") == []
assert attempted_requests("offline.local:8096") == []
assert attempted_requests("8.8.8.8:8096") == []

for local_host in ("media-box:8096", "192.168.1.50:8096"):
    sent = attempted_requests(local_host)
    assert len(sent) == 1
    assert sent[0][0].startswith(f"http://{local_host}/")
    assert SECRET in repr(sent[0][1])

dns_lookup.stop()

print(
    "✓ Jellyfin's stored secret is only ever sent to a host that "
    "resolves to the local network"
)

auth_session = FakeSession(response=FakeResponse(200, []))
auth_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=auth_session,
)
auth_controller.is_reachable()
auth_header = auth_session.calls[0]["headers"]["Authorization"]

assert f'Token="{KEY}"' in auth_header
assert 'Client="StreamGaffer"' in auth_header
assert auth_session.calls[0]["url"] == (
    "http://192.168.1.50:8096/Sessions"
)

print(
    "✓ Requests use Jellyfin's full MediaBrowser authorization header, "
    "not a bare token"
)

not_playing_session = FakeSession(
    response=FakeResponse(
        200,
        [
            {"Client": "Jellyfin Web"},
            {"Client": "Jellyfin Android", "NowPlayingItem": None},
        ],
    )
)
not_playing_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=not_playing_session,
)

assert not_playing_controller.now_playing() is None

# Jellyfin is a shared household server - /Sessions returns every
# connected client, not just this PC's. A phone or tablet elsewhere
# in the house playing something must never be mistaken for local
# playback, even though it's the only thing playing at all.
someone_elses_phone_session = FakeSession(
    response=FakeResponse(
        200,
        [
            {
                "Client": "Jellyfin Android",
                "DeviceName": "Sams Galaxy",
                "RemoteEndPoint": "192.168.1.77",
                "NowPlayingItem": {"Name": "Someone Else's Movie"},
            },
        ],
    )
)
someone_elses_phone_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=someone_elses_phone_session,
    hostname=lambda: "HTPC",
)

assert someone_elses_phone_controller.now_playing() is None

print(
    "✓ Someone else's phone or tablet playing through the shared "
    "server is never mistaken for playback on this PC"
)

hostname_session = FakeSession(
    response=FakeResponse(
        200,
        [
            {
                "Client": "Jellyfin Android",
                "DeviceName": "Sams Galaxy",
                "RemoteEndPoint": "192.168.1.77",
                "NowPlayingItem": {"Name": "Not This One"},
            },
            {
                "Client": "Jellyfin Desktop",
                "DeviceName": "HTPC",
                "RemoteEndPoint": "172.17.0.1",
                "NowPlayingItem": {"Name": "A Movie"},
            },
        ],
    )
)
hostname_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=hostname_session,
    hostname=lambda: "HTPC",
)

now_playing = hostname_controller.now_playing()

assert now_playing is not None
assert now_playing["NowPlayingItem"]["Name"] == "A Movie"

print(
    "✓ This PC's own Jellyfin app is recognised safely by matching "
    "its device name against this machine's own hostname"
)

loopback_session = FakeSession(
    response=FakeResponse(
        200,
        [
            {
                "Client": "Jellyfin Web",
                "DeviceName": "Chrome",
                "RemoteEndPoint": "127.0.0.1",
                "NowPlayingItem": {"Name": "A Movie"},
            },
        ],
    )
)
loopback_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=loopback_session,
    hostname=lambda: "HTPC",
)

assert loopback_controller.now_playing() is not None

print(
    "✓ A genuine loopback connection is trusted regardless of client "
    "type, covering a browser on a natively-installed server"
)

configured_device_session = FakeSession(
    response=FakeResponse(
        200,
        [
            {
                "Client": "Jellyfin Web",
                "DeviceName": "Chrome",
                "RemoteEndPoint": "172.17.0.1",
                "NowPlayingItem": {"Name": "A Movie"},
            },
        ],
    )
)

not_configured_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=configured_device_session,
    hostname=lambda: "HTPC",
)

# Same session, no override configured - a Docker-gateway address is
# not a loopback address, so it's correctly untrusted by default.
assert not_configured_controller.now_playing() is None

configured_controller = JellyfinController(
    configuration=FakeConfiguration(
        host="192.168.1.50:8096",
        device_name="Chrome",
    ),
    secure_settings=FakeSecureSettings(key=KEY),
    session=configured_device_session,
    hostname=lambda: "HTPC",
)

assert configured_controller.now_playing() is not None

print(
    "✓ An explicitly configured device name is an opt-in escape "
    "hatch, not trusted unless deliberately set"
)

failing_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=FakeSession(error=OSError("connection refused")),
)

assert failing_controller.is_reachable() is False
assert failing_controller.now_playing() is None

unauthorized_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=FakeSession(response=FakeResponse(401)),
)

assert unauthorized_controller.is_reachable() is False

print(
    "✓ A network error or bad response is treated as unreachable, "
    "never raised"
)

timeout_session = FakeSession(response=FakeResponse(200, payload=[]))
timeout_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=timeout_session,
)

timeout_controller.now_playing(timeout=0.5)

assert timeout_session.calls[0]["timeout"] == 0.5

timeout_controller.now_playing()

assert timeout_session.calls[1]["timeout"] == (
    JellyfinController.REQUEST_TIMEOUT
)

print(
    "✓ now_playing() accepts an optional short timeout override - "
    "found live 2026-10-02 that the mobile catalog's own 'is "
    "anything playing' check paid Jellyfin's full REQUEST_TIMEOUT on "
    "every single poll whenever it was unreachable, one of several "
    "contributors to an ~8s Quick Launch load. With no override, it "
    "keeps using the full, more tolerant REQUEST_TIMEOUT real "
    "callers like tracks() need"
)

MEDIA_STREAMS = [
    {"Index": 0, "Type": "Video"},
    {"Index": 1, "Type": "Audio"},
    {"Index": 2, "Type": "Audio"},
    {"Index": 3, "Type": "Audio"},
    {"Index": 4, "Type": "Subtitle"},
    {"Index": 5, "Type": "Subtitle"},
    {"Index": 6, "Type": "Subtitle"},
]

track_session = FakeSession(
    response=FakeResponse(
        200,
        [
            {
                "Id": "session-abc123",
                "Client": "Jellyfin Web",
                "DeviceName": "Chrome",
                "RemoteEndPoint": "127.0.0.1",
                "NowPlayingItem": {
                    "Name": "A Movie",
                    "MediaStreams": MEDIA_STREAMS,
                },
            },
        ],
    ),
    post_response=FakeResponse(204),
)
track_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=track_session,
    hostname=lambda: "HTPC",
)

assert track_controller.set_audio_track(2) is True
assert track_session.post_calls[0]["url"] == (
    "http://192.168.1.50:8096/Sessions/session-abc123/Command"
)
assert track_session.post_calls[0]["json"] == {
    "Name": "SetAudioStreamIndex",
    "Arguments": {"Index": "2"},
}

print(
    "✓ set_audio_track()/set_subtitle_track() find this PC's own "
    "session, the same lookup now_playing() already uses, then send "
    "Jellyfin's own real Sessions/{id}/Command with the index as a "
    "string - Jellyfin's Arguments dictionary is string-only on its "
    "own side"
)

# Confirmed live (2026-09-28): Jellyfin numbers every stream in a file
# together (video, then every audio track, then every subtitle track),
# not separately per type - a real file's 1st subtitle track sat at
# combined index 4, not 1. "The 1st subtitle track" (the same 1-based
# convention every other player here uses) must be translated into
# that real combined index, not sent through as-is.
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
    "✓ Subtitle position 1 is translated into Jellyfin's own combined "
    "MediaStreams index (4, after 3 audio tracks) rather than sent "
    "straight through, confirmed live against a real session where "
    "sending 1 unchanged silently selected an audio track instead - "
    "-1 (subtitles off) still passes through untranslated"
)

# --- tracks() reports our own just-requested selection while --------
# --- Jellyfin's server-side session state is still catching up ------
# Found live 2026-10-02: Jellyfin Media Player switches tracks locally
# and instantly, but only reports the new selection back to the server
# on its own slow schedule - genuinely stale server data for a while,
# not a polling-timing problem on the mobile apps' side.

import app.jellyfin_controller as jellyfin_controller_module  # noqa: E402

# The pending-selection store is module-level/shared, not per-instance
# (see the comment above _pending_lock in jellyfin_controller.py for
# why) - reset it before this block so the earlier subtitle-switching
# tests above don't leak a pending entry into these assertions.
_reset_pending_selections()

# tracks() only lists a stream that has a DisplayTitle or Language -
# the plain MEDIA_STREAMS fixture above has neither (it only needs to
# exist for _stream_index()'s position-translation tests), so this
# test gets its own three-audio-track fixture instead.
PENDING_MEDIA_STREAMS = [
    {"Index": 0, "Type": "Video"},
    {
        "Index": 1,
        "Type": "Audio",
        "DisplayTitle": "English - Dolby TrueHD Atmos 7.1",
        "Language": "eng",
    },
    {
        "Index": 2,
        "Type": "Audio",
        "DisplayTitle": "English - Dolby Digital 5.1",
        "Language": "eng",
    },
    {
        "Index": 3,
        "Type": "Audio",
        "DisplayTitle": "English - DTS-HD MA 7.1",
        "Language": "eng",
    },
]

fake_clock = [1_000.0]
real_monotonic = jellyfin_controller_module.time.monotonic
jellyfin_controller_module.time.monotonic = lambda: fake_clock[0]

try:
    pending_session = FakeSession(
        response=FakeResponse(
            200,
            [
                {
                    "Id": "session-pending-1",
                    "DeviceName": "Chrome",
                    "RemoteEndPoint": "127.0.0.1",
                    "PlayState": {"AudioStreamIndex": 1},
                    "NowPlayingItem": {
                        "Name": "A Movie",
                        "MediaStreams": PENDING_MEDIA_STREAMS,
                    },
                },
            ],
        ),
        post_response=FakeResponse(204),
    )
    pending_controller = JellyfinController(
        configuration=FakeConfiguration(host="192.168.1.50:8096"),
        secure_settings=FakeSecureSettings(key=KEY),
        session=pending_session,
        hostname=lambda: "HTPC",
    )

    # The server still reports track 1 (combined index 1) selected -
    # real life, before Jellyfin Media Player's own slow progress
    # update has caught up.
    before_switch = pending_controller.tracks()
    assert before_switch["audio"][0]["selected"] is True
    assert before_switch["audio"][1]["selected"] is False

    # Switch to position 2 (combined index 2) - succeeds, but the
    # server's own PlayState hasn't been told yet.
    assert pending_controller.set_audio_track(2) is True

    just_switched = pending_controller.tracks()
    assert just_switched["audio"][0]["selected"] is False
    assert just_switched["audio"][1]["selected"] is True

    print(
        "✓ tracks() reports the just-requested track as selected "
        "immediately after a successful switch, even though the "
        "server's own session still reports the old one"
    )

    # The server's own report catches up and agrees - the override
    # clears itself rather than sticking around.
    pending_session.response = FakeResponse(
        200,
        [
            {
                "Id": "session-pending-1",
                "DeviceName": "Chrome",
                "RemoteEndPoint": "127.0.0.1",
                "PlayState": {"AudioStreamIndex": 2},
                "NowPlayingItem": {
                    "Name": "A Movie",
                    "MediaStreams": PENDING_MEDIA_STREAMS,
                },
            },
        ],
    )
    assert (
        jellyfin_controller_module._pending_selections["Audio"]
        is not None
    )
    confirmed = pending_controller.tracks()
    assert confirmed["audio"][1]["selected"] is True
    assert (
        jellyfin_controller_module._pending_selections["Audio"] is None
    )

    print(
        "✓ Once the server's own report agrees, the override clears "
        "itself instead of sticking around and masking a later "
        "real change"
    )

    # A second switch that never gets confirmed by the server expires
    # after the bounded timeout, instead of lying forever.
    assert pending_controller.set_audio_track(3) is True
    fake_clock[0] += (
        JellyfinController.PENDING_SELECTION_SECONDS + 1
    )
    expired = pending_controller.tracks()
    assert expired["audio"][1]["selected"] is True
    assert expired["audio"][2]["selected"] is False
    assert (
        jellyfin_controller_module._pending_selections["Audio"] is None
    )

    print(
        "✓ An override that's never confirmed by the server expires "
        "after a bounded timeout rather than overriding the real "
        "answer forever"
    )

    # A failed switch (no local session) never sets an override at all.
    offline_controller = JellyfinController(
        configuration=FakeConfiguration(host="192.168.1.50:8096"),
        secure_settings=FakeSecureSettings(key=KEY),
        session=FakeSession(response=FakeResponse(200, [])),
        hostname=lambda: "HTPC",
    )
    assert offline_controller.set_audio_track(1) is False
    assert (
        jellyfin_controller_module._pending_selections["Audio"] is None
    )

    print(
        "✓ A failed switch never sets a pending override, since "
        "nothing was actually requested"
    )

    # now_playing() gets the same override tracks() does - this is
    # what actually closes the detection-lag gap, not just the mobile
    # app's own displayed selection: JellyfinPlaybackProvider's own
    # watch loop (app/providers/playback/jellyfin.py) keys directly on
    # now_playing()'s PlayState.AudioStreamIndex to decide whether a
    # new "continue" request should fire at all.
    _reset_pending_selections()

    now_playing_session = FakeSession(
        response=FakeResponse(
            200,
            [
                {
                    "Id": "session-pending-2",
                    "DeviceName": "Chrome",
                    "RemoteEndPoint": "127.0.0.1",
                    "PlayState": {"AudioStreamIndex": 1},
                    "NowPlayingItem": {
                        "Name": "A Movie",
                        "MediaStreams": PENDING_MEDIA_STREAMS,
                    },
                },
            ],
        ),
        post_response=FakeResponse(204),
    )
    now_playing_controller = JellyfinController(
        configuration=FakeConfiguration(host="192.168.1.50:8096"),
        secure_settings=FakeSecureSettings(key=KEY),
        session=now_playing_session,
        hostname=lambda: "HTPC",
    )

    assert now_playing_controller.set_audio_track(2) is True

    live_session = now_playing_controller.now_playing()

    assert live_session["PlayState"]["AudioStreamIndex"] == 2

    print(
        "✓ now_playing() reports the just-requested audio index "
        "immediately too, the same override tracks() gets"
    )

    # The whole reason this is module-level rather than per-instance:
    # ProviderManager constructs its own, separate JellyfinController
    # for the actual polling playback provider (no controller= passed
    # at all), independent from the mobile API's own module-level
    # singleton in routes.py that actually sends the switch command -
    # a pending override set by one has to be visible to the other.
    detection_controller = JellyfinController(
        configuration=FakeConfiguration(host="192.168.1.50:8096"),
        secure_settings=FakeSecureSettings(key=KEY),
        session=now_playing_session,
        hostname=lambda: "HTPC",
    )

    detected_session = detection_controller.now_playing()

    assert detected_session["PlayState"]["AudioStreamIndex"] == 2

    print(
        "✓ A pending override set by one JellyfinController instance "
        "(the one that sent the switch) is visible through "
        "now_playing() on a completely separate instance (the one "
        "actually polling for playback detection) - the real fix for "
        "the multi-second display-reconnect lag, not just the mobile "
        "app's own highlight"
    )

    _reset_pending_selections()

    # Clean handoff - don't leak this block's pending state into
    # whatever test runs next.
    _reset_pending_selections()
finally:
    jellyfin_controller_module.time.monotonic = real_monotonic

out_of_range_track_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=FakeSession(
        response=FakeResponse(
            200,
            [
                {
                    "Id": "session-abc123",
                    "DeviceName": "Chrome",
                    "RemoteEndPoint": "127.0.0.1",
                    "NowPlayingItem": {
                        "Name": "A Movie",
                        "MediaStreams": MEDIA_STREAMS,
                    },
                },
            ],
        ),
        post_response=FakeResponse(204),
    ),
    hostname=lambda: "HTPC",
)

assert out_of_range_track_controller.set_subtitle_track(9) is False

print(
    "✓ A track position beyond what the file actually has is refused, "
    "never sent as a guess"
)

close_session = FakeSession(
    response=FakeResponse(
        200,
        [
            {
                "Id": "session-stop-1",
                "DeviceName": "Chrome",
                "RemoteEndPoint": "127.0.0.1",
                "NowPlayingItem": {
                    "Name": "A Movie",
                    "MediaStreams": MEDIA_STREAMS,
                },
            },
        ],
    ),
    post_response=FakeResponse(204),
)
close_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=close_session,
    hostname=lambda: "HTPC",
)

close_result = close_controller.close()
assert close_result == {"ok": True, "message": "Jellyfin was stopped."}
assert close_session.post_calls[-1]["url"] == (
    "http://192.168.1.50:8096/Sessions/session-stop-1/Playing/Stop"
)
assert close_session.post_calls[-1]["json"] == {}

print(
    "✓ close() finds this PC's own session and sends Jellyfin's own "
    "native Playing/Stop command - the same thing pressing Stop in "
    "the app does, not a forced kill"
)

no_session_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=FakeSession(response=FakeResponse(200, [])),
    hostname=lambda: "HTPC",
)
assert no_session_controller.close() == {
    "ok": False,
    "message": "Jellyfin is not playing anything right now.",
}

print(
    "✓ Stopping when nothing is playing locally is refused with a "
    "clear error, not a crash or a silent no-op"
)

playing_pause_session = FakeSession(
    response=FakeResponse(
        200,
        [
            {
                "Id": "session-pause-1",
                "DeviceName": "Chrome",
                "RemoteEndPoint": "127.0.0.1",
                "PlayState": {"IsPaused": False},
                "NowPlayingItem": {
                    "Name": "A Movie",
                    "MediaStreams": MEDIA_STREAMS,
                },
            },
        ],
    ),
    post_response=FakeResponse(204),
)
playing_pause_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=playing_pause_session,
    hostname=lambda: "HTPC",
)
assert playing_pause_controller.toggle_pause() is True
assert playing_pause_session.post_calls[-1]["url"] == (
    "http://192.168.1.50:8096/Sessions/session-pause-1/Playing/Pause"
)

print(
    "✓ toggle_pause() while playing reads the session's own reported "
    "PlayState.IsPaused and sends Playing/Pause, Jellyfin's own real "
    "session command - not a hard kill"
)

paused_session = FakeSession(
    response=FakeResponse(
        200,
        [
            {
                "Id": "session-pause-2",
                "DeviceName": "Chrome",
                "RemoteEndPoint": "127.0.0.1",
                "PlayState": {"IsPaused": True},
                "NowPlayingItem": {
                    "Name": "A Movie",
                    "MediaStreams": MEDIA_STREAMS,
                },
            },
        ],
    ),
    post_response=FakeResponse(204),
)
paused_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=paused_session,
    hostname=lambda: "HTPC",
)
assert paused_controller.toggle_pause() is True
assert paused_session.post_calls[-1]["url"] == (
    "http://192.168.1.50:8096/Sessions/session-pause-2/Playing/Unpause"
)

print(
    "✓ toggle_pause() while already paused reads the same state and "
    "sends Playing/Unpause instead - one button, the right direction "
    "either way, unlike Kodi/mpv which have a real native toggle of "
    "their own"
)

no_session_pause_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=FakeSession(response=FakeResponse(200, [])),
    hostname=lambda: "HTPC",
)
assert no_session_pause_controller.toggle_pause() is False

print(
    "✓ toggle_pause() with no identifiable local session is refused, "
    "never attempted against someone else's session"
)

no_session_track_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=FakeSession(response=FakeResponse(200, [])),
)
assert no_session_track_controller.set_audio_track(0) is False
assert no_session_track_controller.set_subtitle_track(0) is False

print(
    "✓ Track switching with no identifiable local session is refused, "
    "never attempted against someone else's session"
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

tracks_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=FakeSession(
        response=FakeResponse(
            200,
            [
                {
                    "Id": "session-abc123",
                    "DeviceName": "Chrome",
                    "RemoteEndPoint": "127.0.0.1",
                    "PlayState": {
                        "AudioStreamIndex": 2,
                        "SubtitleStreamIndex": 4,
                    },
                    "NowPlayingItem": {
                        "Name": "A Movie",
                        "MediaStreams": LABELLED_MEDIA_STREAMS,
                    },
                },
            ],
        ),
    ),
    hostname=lambda: "HTPC",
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
    "re-numbered from Jellyfin's combined MediaStreams index to the "
    "same 1-based position set_audio_track()/set_subtitle_track() "
    "expect"
)
print(
    "✓ tracks() marks whichever stream PlayState.AudioStreamIndex/"
    "SubtitleStreamIndex point at, by Jellyfin's own combined index"
)

no_session_tracks_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=FakeSession(response=FakeResponse(200, [])),
)
assert no_session_tracks_controller.tracks() is None

print(
    "✓ tracks() with no identifiable local session is None, not a "
    "crash"
)

print()
print("✓ Jellyfin controller test passed")
