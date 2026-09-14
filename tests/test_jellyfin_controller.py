from app.jellyfin_controller import (
    JellyfinConfigurationError,
    JellyfinController,
)
from app.secure_settings import SecureSettingsStore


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

print()
print("✓ Jellyfin controller test passed")
