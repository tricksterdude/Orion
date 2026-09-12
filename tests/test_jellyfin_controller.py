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

    def __init__(self, host=""):

        self.host = host

    def read(self, kind):

        return {"playback": {"jellyfin_host": self.host}}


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
assert 'Client="Orion"' in auth_header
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

playing_session = FakeSession(
    response=FakeResponse(
        200,
        [
            {"Client": "Jellyfin Web"},
            {
                "Client": "Jellyfin Android",
                "NowPlayingItem": {"Name": "A Movie"},
            },
        ],
    )
)
playing_controller = JellyfinController(
    configuration=FakeConfiguration(host="192.168.1.50:8096"),
    secure_settings=FakeSecureSettings(key=KEY),
    session=playing_session,
)

now_playing = playing_controller.now_playing()

assert now_playing is not None
assert now_playing["NowPlayingItem"]["Name"] == "A Movie"

print(
    "✓ now_playing() finds the session that's actually playing "
    "something"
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
