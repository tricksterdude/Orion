from app.plex_controller import (
    PlexConfigurationError,
    PlexController,
)
from app.secure_settings import SecureSettingsStore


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
