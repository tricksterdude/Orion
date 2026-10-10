import socket
from unittest.mock import patch

from app.vlc_controller import (
    VlcConfigurationError,
    VlcController,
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
print("VLC CONTROLLER TEST")
print("=" * 60)
print()


class FakeConfiguration:

    def __init__(self, host=""):

        self.host = host

    def read(self, kind):

        return {
            "playback": {
                "vlc_host": self.host,
            }
        }


class FakeSecureSettings:

    VLC_PASSWORD = SecureSettingsStore.VLC_PASSWORD

    def __init__(self, password=""):

        self.password = password

    def get(self, name):

        return self.password if name == self.VLC_PASSWORD else None


class FakeResponse:

    def __init__(self, status_code=200, payload=None):

        self.status_code = status_code
        self._payload = payload

    def json(self):

        if self._payload is None:
            raise ValueError("no payload")

        return self._payload


class FakeSession:

    def __init__(self, responses=None, error=None):

        self.responses = list(responses or [])
        self.error = error
        self.calls = []

    def get(self, url, auth=None, timeout=None):

        self.calls.append({"url": url, "auth": auth, "timeout": timeout})

        if self.error is not None:
            raise self.error

        return self.responses[
            min(len(self.calls) - 1, len(self.responses) - 1)
        ]


controller = VlcController(
    configuration=FakeConfiguration(host="192.168.1.70:8080"),
    session=FakeSession(responses=[FakeResponse(200, {"state": "stopped"})]),
)

assert controller.is_configured() is True

print("✓ A saved host alone means VLC is configured - no password required")

unconfigured = VlcController(
    configuration=FakeConfiguration(host=""),
    session=FakeSession(),
)

assert unconfigured.is_configured() is False

print("✓ A missing host means VLC is not configured")

dns_lookup = patch(
    "app.network_address.socket.getaddrinfo",
    side_effect=fake_getaddrinfo,
)
fake_dns = dns_lookup.start()

assert VlcController.validate_host("192.168.1.70") == "192.168.1.70"
assert VlcController.validate_host("htpc.local") == "htpc.local"

try:
    VlcController.validate_host("8.8.8.8")
    raise AssertionError("A public IP address was accepted")
except VlcConfigurationError as error:
    assert "local network" in str(error)

try:
    VlcController.validate_host("host/with?bad#chars")
    raise AssertionError("An unsafe host string was accepted")
except VlcConfigurationError:
    pass

print(
    "✓ VLC's host is restricted to a safe local network address, "
    "same as Kodi"
)

SECRET = "vlc-test-password"

# ---- Host names are resolved, not just shape-checked ---------------

# Literal IPs are still checked directly (regression).
assert VlcController.validate_host("127.0.0.1") == "127.0.0.1"
assert VlcController.validate_host("10.0.0.5:8080") == "10.0.0.5:8080"

try:
    VlcController.validate_host("8.8.8.8:8080")
    raise AssertionError("A public IP address was accepted")
except VlcConfigurationError as error:
    assert "local network" in str(error)

# The security fix: a name used to pass on its shape alone, so one
# pointing at an internet server could receive the stored secret.
for public_name in (
    "media.attacker.example:8080",
    "https://media.attacker.example:8080",
    "mixed.example:8080",
    "134744072:8080",
):
    try:
        VlcController.validate_host(public_name)
        raise AssertionError(
            f"A name resolving to a public address was accepted: "
            f"{public_name}"
        )
    except VlcConfigurationError as error:
        assert "local network" in str(error)

# A name that resolves only to local addresses is still accepted.
assert VlcController.validate_host("media-box:8080") == "media-box:8080"
assert VlcController.validate_host("localhost:8080") == "localhost:8080"

# A name that can't be resolved right now (a switched-off *.local
# server) is still accepted - it is re-checked before any request.
assert VlcController.validate_host("offline.local") == "offline.local"

# Re-reading an already-saved profile checks the shape only, with no
# DNS lookup on every read.
fake_dns.reset_mock()
assert VlcController.validate_host(
    "media.attacker.example",
    resolve=False,
) == "media.attacker.example"
assert fake_dns.call_count == 0

print(
    "✓ VLC's host name is resolved, and refused if it points "
    "outside the local network"
)


def attempted_requests(host):

    session = RecordingSession()
    controller = VlcController(
        configuration=FakeConfiguration(host=host),
        secure_settings=FakeSecureSettings(password=SECRET),
        session=session,
    )
    controller.is_reachable()

    return session.calls


# Checked again right before sending: a saved name that points (or has
# since been re-pointed) outside the local network, or can't be
# resolved at all, never receives the stored secret.
assert attempted_requests("media.attacker.example:8080") == []
assert attempted_requests("mixed.example:8080") == []
assert attempted_requests("offline.local:8080") == []
assert attempted_requests("8.8.8.8:8080") == []

for local_host in ("media-box:8080", "192.168.1.50:8080"):
    sent = attempted_requests(local_host)
    assert len(sent) == 1
    assert sent[0][0].startswith(f"http://{local_host}/")
    assert SECRET in repr(sent[0][1])

dns_lookup.stop()

print(
    "✓ VLC's stored secret is only ever sent to a host that "
    "resolves to the local network"
)

no_auth_session = FakeSession(responses=[FakeResponse(200, {"state": "stopped"})])
no_auth_controller = VlcController(
    configuration=FakeConfiguration(host="192.168.1.70:8080"),
    session=no_auth_session,
)

assert no_auth_controller.is_reachable() is True
assert no_auth_session.calls[0]["auth"] is None
assert no_auth_session.calls[0]["url"] == (
    "http://192.168.1.70:8080/requests/status.json"
)

print(
    "✓ With no password saved, requests carry no credentials at all"
)

auth_session = FakeSession(responses=[FakeResponse(200, {"state": "stopped"})])
auth_controller = VlcController(
    configuration=FakeConfiguration(host="192.168.1.70:8080"),
    secure_settings=FakeSecureSettings(password="hunter2"),
    session=auth_session,
)
auth_controller.is_reachable()

assert auth_session.calls[0]["auth"] == ("", "hunter2")

print(
    "✓ A saved password is sent as HTTP Basic auth with a blank "
    "username, VLC's own requirement"
)

not_playing_session = FakeSession(
    responses=[FakeResponse(200, {"state": "stopped"})]
)
not_playing_controller = VlcController(
    configuration=FakeConfiguration(host="192.168.1.70:8080"),
    session=not_playing_session,
)

assert not_playing_controller.now_playing() is None

print("✓ A stopped player means nothing is now playing")

# VLC lists audio-only playback the same way as video - only a genuine
# video stream should ever be treated as cinema playback.
audio_only_session = FakeSession(
    responses=[
        FakeResponse(
            200,
            {
                "state": "playing",
                "currentplid": 3,
                "information": {
                    "category": {
                        "meta": {"title": "A Song"},
                        "Stream 0": {
                            "Type": "Audio",
                            "Codec": "mp3",
                        },
                    }
                },
            },
        )
    ]
)
audio_only_controller = VlcController(
    configuration=FakeConfiguration(host="192.168.1.70:8080"),
    session=audio_only_session,
)

assert audio_only_controller.now_playing() is None

print("✓ Audio-only playback is never mistaken for cinema playback")


video_status = FakeResponse(
    200,
    {
        "state": "playing",
        "currentplid": 7,
        "information": {
            "category": {
                "meta": {"title": "A Movie"},
                "Stream 0": {
                    "Type": "Video",
                    "Codec": "h264",
                    "Resolution": "1920x1080",
                },
                "Stream 1": {
                    "Type": "Audio",
                    "Codec": "eac3",
                    "Channels": "6",
                },
            }
        },
    },
)
video_playlist = FakeResponse(
    200,
    {
        "children": [
            {
                "children": [
                    {
                        "id": 7,
                        "name": "a-movie.mkv",
                        "uri": "file:///C:/Media/Movies/a-movie.mkv",
                    }
                ]
            }
        ]
    },
)
video_session = FakeSession(responses=[video_status, video_playlist])
video_controller = VlcController(
    configuration=FakeConfiguration(host="192.168.1.70:8080"),
    session=video_session,
)

playing = video_controller.now_playing()

assert playing is not None
assert playing["file"] == "C:/Media/Movies/a-movie.mkv"
assert playing["title"] == "A Movie"
assert playing["video_stream"]["Codec"] == "h264"
assert playing["audio_stream"]["Codec"] == "eac3"

print(
    "✓ A genuine video item resolves the real local file path from "
    "the playlist and returns its stream information"
)

network_status = FakeResponse(
    200,
    {
        "state": "playing",
        "currentplid": 9,
        "information": {
            "category": {
                "meta": {"title": "A Stream"},
                "Stream 0": {"Type": "Video", "Codec": "h264"},
            }
        },
    },
)
network_playlist = FakeResponse(
    200,
    {
        "children": [
            {
                "id": 9,
                "name": "A Stream",
                "uri": "http://example.invalid/stream.m3u8",
            }
        ]
    },
)
network_controller = VlcController(
    configuration=FakeConfiguration(host="192.168.1.70:8080"),
    session=FakeSession(responses=[network_status, network_playlist]),
)

playing_stream = network_controller.now_playing()
assert playing_stream is not None
assert playing_stream["file"] == "http://example.invalid/stream.m3u8"

print(
    "✓ A web stream (what Stremio hands to VLC) is reported as playing, "
    "with its web address for the probe to read"
)

assert VlcController._file_from_uri("dvd:///D:/") is None
assert VlcController._file_from_uri("") is None
assert VlcController._file_from_uri(None) is None

print("✓ A disc or other non-file, non-web source is still not reported")

class FakeActivator:
    def __init__(self, closes=True):
        self.closes = closes
        self.calls = []

    def close(self, process_ids=None, process_id_supplier=None, title_hint="", timeout=10.0):
        self.calls.append((set(process_ids or ()), title_hint))
        return self.closes


class FakeProc:
    def __init__(self, name, pid):
        self.info = {"name": name, "pid": pid}


activator = FakeActivator()
closer = VlcController(
    configuration=FakeConfiguration(host="localhost:8080"),
    session=FakeSession(),
    window_activator=activator,
    process_iter=lambda attrs: [FakeProc("explorer.exe", 1), FakeProc("vlc.exe", 42)],
)
assert closer.close() == {"ok": True, "message": "VLC was closed."}
assert activator.calls == [({42}, "VLC")]

not_running = VlcController(
    configuration=FakeConfiguration(host="localhost:8080"),
    session=FakeSession(),
    window_activator=FakeActivator(),
    process_iter=lambda attrs: [FakeProc("explorer.exe", 1)],
)
assert not_running.close()["ok"] is False

refused = VlcController(
    configuration=FakeConfiguration(host="localhost:8080"),
    session=FakeSession(),
    window_activator=FakeActivator(closes=False),
    process_iter=lambda attrs: [FakeProc("vlc.exe", 7)],
)
assert refused.close()["ok"] is False

print("✓ close() closes VLC through its window (not a kill), and says so when it is not running or will not close")

failing_controller = VlcController(
    configuration=FakeConfiguration(host="192.168.1.70:8080"),
    session=FakeSession(error=OSError("connection refused")),
)

assert failing_controller.is_reachable() is False
assert failing_controller.now_playing() is None

unauthorized_controller = VlcController(
    configuration=FakeConfiguration(host="192.168.1.70:8080"),
    session=FakeSession(responses=[FakeResponse(401)]),
)

assert unauthorized_controller.is_reachable() is False

print(
    "✓ A network error or bad response is treated as unreachable, "
    "never raised"
)

class FakeReservations:
    """Stands in for Windows' own port reservations, so these tests
    never depend on what the PC running them happens to have reserved."""

    def __init__(self, reserved=(), free=(24680, 24681)):
        self.reserved = set(reserved)
        self.free = list(free)
        self.checked = []

    def is_reserved(self, port):
        self.checked.append(port)
        return port in self.reserved

    def suggest_port(self, avoid=()):
        taken = {int(port) for port in avoid if port}
        return next(
            (port for port in self.free if port not in taken), None
        )


class ExplodingReservations:

    def is_reserved(self, port):
        raise OSError("netsh is missing")


def vlc_with(host, reservations):
    return VlcController(
        configuration=FakeConfiguration(host=host),
        port_reservations=reservations,
    )


assert vlc_with(
    "localhost:8081", FakeReservations()
).port_problem() is None

vlc_blocked = vlc_with(
    "localhost:8081", FakeReservations(reserved={8081})
).port_problem()

assert vlc_blocked["port"] == 8081
assert vlc_blocked["suggested_port"] == 24680
assert "Windows has taken over" in vlc_blocked["message"]
assert "not a fault in VLC" in vlc_blocked["message"]
assert "HTTP server port" in vlc_blocked["message"]
assert "127.0.0.1:24680" in vlc_blocked["message"]

print(
    "✓ When Windows has reserved VLC's own port on this PC, "
    "port_problem() says so in plain words and which number to "
    "change it to"
)

for local_form in ("127.0.0.1:8081", "LOCALHOST:8081"):
    assert vlc_with(
        local_form, FakeReservations(reserved={8081})
    ).port_problem() is not None

remote_reservations = FakeReservations(reserved={8081})

assert vlc_with(
    "192.168.1.60:8081", remote_reservations
).port_problem() is None
assert remote_reservations.checked == []

print(
    "✓ A VLC on another device is never checked - it opens its "
    "port there, where this PC's reservations do not apply"
)

assert vlc_with("", FakeReservations()).port_problem() is None

vlc_none_free = vlc_with(
    "localhost:8081",
    FakeReservations(reserved={8081}, free=()),
).port_problem()

assert vlc_none_free["suggested_port"] is None
assert "a different number" in vlc_none_free["message"]
assert "None" not in vlc_none_free["message"]

assert vlc_with(
    "localhost:8081", ExplodingReservations()
).port_problem() is None

print(
    "✓ No address saved, no free number, or the check itself failing "
    "never produces a broken message or a crash"
)

playing_status = FakeResponse(200, {"state": "playing"})
ok_status = FakeResponse(200, {"state": "playing"})

pausing_session = FakeSession(responses=[playing_status, ok_status])
pausing = VlcController(
    configuration=FakeConfiguration(host="localhost:8080"),
    session=pausing_session,
)
assert pausing.toggle_pause() is True
assert pausing_session.calls[-1]["url"].endswith(
    "/requests/status.json?command=pl_pause"
)

idle_session = FakeSession(responses=[FakeResponse(200, {"state": "stopped"})])
idle = VlcController(
    configuration=FakeConfiguration(host="localhost:8080"),
    session=idle_session,
)
assert idle.toggle_pause() is False
assert len(idle_session.calls) == 1
assert idle.stop_playback()["ok"] is False

stopping_session = FakeSession(responses=[playing_status, ok_status])
stopping = VlcController(
    configuration=FakeConfiguration(host="localhost:8080"),
    session=stopping_session,
)
assert stopping.stop_playback() == {
    "ok": True,
    "message": "VLC stopped playing.",
}
assert stopping_session.calls[-1]["url"].endswith(
    "/requests/status.json?command=pl_stop"
)

unreachable = VlcController(
    configuration=FakeConfiguration(host="localhost:8080"),
    session=FakeSession(error=OSError("refused")),
)
assert unreachable.toggle_pause() is False
assert unreachable.stop_playback()["ok"] is False

print(
    "✓ Pause and Stop use VLC's own pl_pause/pl_stop, only while "
    "something is playing or paused, and fail quietly when VLC is "
    "unreachable"
)

print()
print("✓ VLC controller test passed")
