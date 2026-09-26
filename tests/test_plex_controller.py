import socket
from unittest.mock import patch

from app.plex_controller import (
    PlexConfigurationError,
    PlexController,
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
print("PLEX CONTROLLER TEST")
print("=" * 60)
print()


class FakeConfiguration:

    def __init__(self, host="", device_name=""):

        self.host = host
        self.device_name = device_name

    def read(self, kind):

        return {
            "playback": {
                "plex_host": self.host,
                "plex_device_name": self.device_name,
            }
        }


class FakeSecureSettings:

    PLEX_TOKEN = SecureSettingsStore.PLEX_TOKEN

    def __init__(self, key=""):

        self.key = key

    def get(self, name):

        return self.key if name == self.PLEX_TOKEN else None


class FakeResponse:

    def __init__(self, status_code=200, payload=None):

        self.status_code = status_code
        self._payload = payload

    def json(self):

        if self._payload is None:
            raise ValueError("no payload")

        return self._payload


class FakeSession:

    def __init__(self, response=None, error=None):

        self.response = response
        self.error = error
        self.calls = []

    def get(self, url, headers=None, timeout=None):

        self.calls.append(
            {"url": url, "headers": headers, "timeout": timeout}
        )

        if self.error is not None:
            raise self.error

        return self.response


def sessions_payload(metadata):

    return {"MediaContainer": {"size": len(metadata), "Metadata": metadata}}


TOKEN = "y2yngKayswBWUiGazzv-"

controller = PlexController(
    configuration=FakeConfiguration(host="192.168.1.50:32400"),
    secure_settings=FakeSecureSettings(key=TOKEN),
    session=FakeSession(
        response=FakeResponse(200, sessions_payload([]))
    ),
)

assert controller.is_configured() is True

print("✓ A saved host and token together mean Plex is configured")

unconfigured = PlexController(
    configuration=FakeConfiguration(host=""),
    secure_settings=FakeSecureSettings(key=TOKEN),
    session=FakeSession(),
)

assert unconfigured.is_configured() is False

print("✓ A missing host means Plex is not configured")

dns_lookup = patch(
    "app.network_address.socket.getaddrinfo",
    side_effect=fake_getaddrinfo,
)
fake_dns = dns_lookup.start()

assert PlexController.validate_host("192.168.1.50") == "192.168.1.50"
assert PlexController.validate_host("plex.local") == "plex.local"

try:
    PlexController.validate_host("8.8.8.8")
    raise AssertionError("A public IP address was accepted")
except PlexConfigurationError as error:
    assert "local network" in str(error)

try:
    PlexController.validate_host("host/with?bad#chars")
    raise AssertionError("An unsafe host string was accepted")
except PlexConfigurationError:
    pass

print(
    "✓ Plex's host is restricted to a safe local network address, "
    "same as Jellyfin, the receiver and television"
)

SECRET = TOKEN

# ---- Host names are resolved, not just shape-checked ---------------

# Literal IPs are still checked directly (regression).
assert PlexController.validate_host("127.0.0.1") == "127.0.0.1"
assert PlexController.validate_host("10.0.0.5:32400") == "10.0.0.5:32400"

try:
    PlexController.validate_host("8.8.8.8:32400")
    raise AssertionError("A public IP address was accepted")
except PlexConfigurationError as error:
    assert "local network" in str(error)

# The security fix: a name used to pass on its shape alone, so one
# pointing at an internet server could receive the stored secret.
for public_name in (
    "media.attacker.example:32400",
    "https://media.attacker.example:32400",
    "mixed.example:32400",
    "134744072:32400",
):
    try:
        PlexController.validate_host(public_name)
        raise AssertionError(
            f"A name resolving to a public address was accepted: "
            f"{public_name}"
        )
    except PlexConfigurationError as error:
        assert "local network" in str(error)

# A name that resolves only to local addresses is still accepted.
assert PlexController.validate_host("media-box:32400") == "media-box:32400"
assert PlexController.validate_host("localhost:32400") == "localhost:32400"

# A name that can't be resolved right now (a switched-off *.local
# server) is still accepted - it is re-checked before any request.
assert PlexController.validate_host("offline.local") == "offline.local"

# Re-reading an already-saved profile checks the shape only, with no
# DNS lookup on every read.
fake_dns.reset_mock()
assert PlexController.validate_host(
    "media.attacker.example",
    resolve=False,
) == "media.attacker.example"
assert fake_dns.call_count == 0

print(
    "✓ Plex's host name is resolved, and refused if it points "
    "outside the local network"
)


def attempted_requests(host):

    session = RecordingSession()
    controller = PlexController(
        configuration=FakeConfiguration(host=host),
        secure_settings=FakeSecureSettings(key=SECRET),
        session=session,
    )
    controller.is_reachable()

    return session.calls


# Checked again right before sending: a saved name that points (or has
# since been re-pointed) outside the local network, or can't be
# resolved at all, never receives the stored secret.
assert attempted_requests("media.attacker.example:32400") == []
assert attempted_requests("mixed.example:32400") == []
assert attempted_requests("offline.local:32400") == []
assert attempted_requests("8.8.8.8:32400") == []

for local_host in ("media-box:32400", "192.168.1.50:32400"):
    sent = attempted_requests(local_host)
    assert len(sent) == 1
    assert sent[0][0].startswith(f"http://{local_host}/")
    assert SECRET in repr(sent[0][1])

dns_lookup.stop()

print(
    "✓ Plex's stored secret is only ever sent to a host that "
    "resolves to the local network"
)

auth_session = FakeSession(
    response=FakeResponse(200, sessions_payload([]))
)
auth_controller = PlexController(
    configuration=FakeConfiguration(host="192.168.1.50:32400"),
    secure_settings=FakeSecureSettings(key=TOKEN),
    session=auth_session,
)
auth_controller.is_reachable()
headers = auth_session.calls[0]["headers"]

assert headers["X-Plex-Token"] == TOKEN
assert headers["Accept"] == "application/json"
assert auth_session.calls[0]["url"] == (
    "http://192.168.1.50:32400/status/sessions"
)

print(
    "✓ Requests authenticate with Plex's X-Plex-Token header and ask "
    "for JSON, not Plex's default XML"
)

not_playing_session = FakeSession(
    response=FakeResponse(200, sessions_payload([]))
)
not_playing_controller = PlexController(
    configuration=FakeConfiguration(host="192.168.1.50:32400"),
    secure_settings=FakeSecureSettings(key=TOKEN),
    session=not_playing_session,
)

assert not_playing_controller.now_playing() is None

# Plex is a shared household server - /status/sessions returns every
# connected client, not just this PC's, and a Player's "local" flag
# only means "somewhere on the home network" per Plex's own API docs -
# never "this specific PC". A phone or tablet elsewhere in the house
# playing something must never be mistaken for local playback.
someone_elses_phone_session = FakeSession(
    response=FakeResponse(
        200,
        sessions_payload(
            [
                {
                    "title": "Someone Else's Movie",
                    "sessionKey": "1",
                    "Player": {
                        "device": "Sams Galaxy",
                        "address": "192.168.1.77",
                        "local": True,
                    },
                },
            ]
        ),
    )
)
someone_elses_phone_controller = PlexController(
    configuration=FakeConfiguration(host="192.168.1.50:32400"),
    secure_settings=FakeSecureSettings(key=TOKEN),
    session=someone_elses_phone_session,
    hostname=lambda: "HTPC",
)

assert someone_elses_phone_controller.now_playing() is None

print(
    "✓ Someone else's phone or tablet playing through the shared "
    "server is never mistaken for playback on this PC, even though "
    "Plex marks it local to the home network"
)

hostname_session = FakeSession(
    response=FakeResponse(
        200,
        sessions_payload(
            [
                {
                    "title": "Not This One",
                    "sessionKey": "1",
                    "Player": {
                        "device": "Sams Galaxy",
                        "address": "192.168.1.77",
                    },
                },
                {
                    "title": "A Movie",
                    "sessionKey": "2",
                    "Player": {
                        "device": "HTPC",
                        "address": "172.17.0.1",
                    },
                },
            ]
        ),
    )
)
hostname_controller = PlexController(
    configuration=FakeConfiguration(host="192.168.1.50:32400"),
    secure_settings=FakeSecureSettings(key=TOKEN),
    session=hostname_session,
    hostname=lambda: "HTPC",
)

now_playing = hostname_controller.now_playing()

assert now_playing is not None
assert now_playing["title"] == "A Movie"

print(
    "✓ This PC's own Plex client is recognised safely by matching "
    "its device name against this machine's own hostname"
)

loopback_session = FakeSession(
    response=FakeResponse(
        200,
        sessions_payload(
            [
                {
                    "title": "A Movie",
                    "sessionKey": "1",
                    "Player": {
                        "device": "Chrome",
                        "address": "127.0.0.1",
                    },
                },
            ]
        ),
    )
)
loopback_controller = PlexController(
    configuration=FakeConfiguration(host="192.168.1.50:32400"),
    secure_settings=FakeSecureSettings(key=TOKEN),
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
        sessions_payload(
            [
                {
                    "title": "A Movie",
                    "sessionKey": "1",
                    "Player": {
                        "device": "Chrome",
                        "address": "172.17.0.1",
                    },
                },
            ]
        ),
    )
)

not_configured_controller = PlexController(
    configuration=FakeConfiguration(host="192.168.1.50:32400"),
    secure_settings=FakeSecureSettings(key=TOKEN),
    session=configured_device_session,
    hostname=lambda: "HTPC",
)

# Same session, no override configured - a Docker-gateway address is
# not a loopback address, so it's correctly untrusted by default.
assert not_configured_controller.now_playing() is None

configured_controller = PlexController(
    configuration=FakeConfiguration(
        host="192.168.1.50:32400",
        device_name="Chrome",
    ),
    secure_settings=FakeSecureSettings(key=TOKEN),
    session=configured_device_session,
    hostname=lambda: "HTPC",
)

assert configured_controller.now_playing() is not None

print(
    "✓ An explicitly configured device name is an opt-in escape "
    "hatch, not trusted unless deliberately set"
)

failing_controller = PlexController(
    configuration=FakeConfiguration(host="192.168.1.50:32400"),
    secure_settings=FakeSecureSettings(key=TOKEN),
    session=FakeSession(error=OSError("connection refused")),
)

assert failing_controller.is_reachable() is False
assert failing_controller.now_playing() is None

unauthorized_controller = PlexController(
    configuration=FakeConfiguration(host="192.168.1.50:32400"),
    secure_settings=FakeSecureSettings(key=TOKEN),
    session=FakeSession(response=FakeResponse(401)),
)

assert unauthorized_controller.is_reachable() is False

print(
    "✓ A network error or bad response is treated as unreachable, "
    "never raised"
)

print()
print("✓ Plex controller test passed")
