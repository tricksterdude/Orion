from app.kodi_controller import (
    KodiConfigurationError,
    KodiController,
)
from app.secure_settings import SecureSettingsStore


print("=" * 60)
print("KODI CONTROLLER TEST")
print("=" * 60)
print()


class FakeConfiguration:

    def __init__(self, host="", username=""):

        self.host = host
        self.username = username

    def read(self, kind):

        return {
            "playback": {
                "kodi_host": self.host,
                "kodi_username": self.username,
            }
        }


class FakeSecureSettings:

    KODI_PASSWORD = SecureSettingsStore.KODI_PASSWORD

    def __init__(self, password=""):

        self.password = password

    def get(self, name):

        return self.password if name == self.KODI_PASSWORD else None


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

    def post(self, url, json=None, auth=None, timeout=None):

        self.calls.append(
            {
                "url": url,
                "json": json,
                "auth": auth,
                "timeout": timeout,
            }
        )

        if self.error is not None:
            raise self.error

        return self.response


def rpc_result(result):

    return {"jsonrpc": "2.0", "id": 1, "result": result}


controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=FakeSession(response=FakeResponse(200, rpc_result([]))),
)

assert controller.is_configured() is True

print("✓ A saved host alone means Kodi is configured - no password required")

unconfigured = KodiController(
    configuration=FakeConfiguration(host=""),
    session=FakeSession(),
)

assert unconfigured.is_configured() is False

print("✓ A missing host means Kodi is not configured")

assert KodiController.validate_host("192.168.1.60") == "192.168.1.60"
assert KodiController.validate_host("htpc.local") == "htpc.local"

try:
    KodiController.validate_host("8.8.8.8")
    raise AssertionError("A public IP address was accepted")
except KodiConfigurationError as error:
    assert "local network" in str(error)

try:
    KodiController.validate_host("host/with?bad#chars")
    raise AssertionError("An unsafe host string was accepted")
except KodiConfigurationError:
    pass

print(
    "✓ Kodi's host is restricted to a safe local network address, "
    "same as Jellyfin and Plex"
)

no_auth_session = FakeSession(
    response=FakeResponse(200, rpc_result("pong"))
)
no_auth_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=no_auth_session,
)

assert no_auth_controller.is_reachable() is True
assert no_auth_session.calls[0]["auth"] is None
assert no_auth_session.calls[0]["url"] == (
    "http://192.168.1.60:8080/jsonrpc"
)

print(
    "✓ With no password saved, requests carry no credentials at all - "
    "Kodi's own webserver has no authentication unless one is set"
)

auth_session = FakeSession(
    response=FakeResponse(200, rpc_result("pong"))
)
auth_controller = KodiController(
    configuration=FakeConfiguration(
        host="192.168.1.60:8080",
        username="htpc",
    ),
    secure_settings=FakeSecureSettings(password="hunter2"),
    session=auth_session,
)
auth_controller.is_reachable()

assert auth_session.calls[0]["auth"] == ("htpc", "hunter2")

print(
    "✓ A saved password is sent as HTTP Basic auth alongside the "
    "configured username"
)

default_username_session = FakeSession(
    response=FakeResponse(200, rpc_result("pong"))
)
default_username_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    secure_settings=FakeSecureSettings(password="hunter2"),
    session=default_username_session,
)
default_username_controller.is_reachable()

assert default_username_session.calls[0]["auth"] == (
    "kodi",
    "hunter2",
)

print(
    "✓ A saved password without a configured username falls back to "
    "Kodi's own default webserver username"
)

not_playing_session = FakeSession(
    response=FakeResponse(200, rpc_result([]))
)
not_playing_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=not_playing_session,
)

assert not_playing_controller.now_playing() is None

print("✓ No active player means nothing is now playing")

# Kodi lists audio-only (music) players the same way as video players -
# only a genuine video player should ever be treated as cinema
# playback.
music_only_session = FakeSession(
    response=FakeResponse(
        200,
        rpc_result([{"playerid": 0, "type": "audio"}]),
    )
)
music_only_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=music_only_session,
)

assert music_only_controller.now_playing() is None

print(
    "✓ An active music player is never mistaken for cinema playback"
)


class SequencedSession:

    def __init__(self, responses):

        self.responses = list(responses)
        self.calls = []

    def post(self, url, json=None, auth=None, timeout=None):

        self.calls.append({"url": url, "json": json})

        return self.responses[
            min(len(self.calls) - 1, len(self.responses) - 1)
        ]


video_session = SequencedSession(
    [
        FakeResponse(
            200,
            rpc_result([{"playerid": 1, "type": "video"}]),
        ),
        FakeResponse(
            200,
            rpc_result(
                {
                    "item": {
                        "title": "A Movie",
                        "file": "C:\\Media\\Movies\\a-movie.mkv",
                    }
                }
            ),
        ),
        FakeResponse(
            200,
            rpc_result(
                {
                    "currentaudiostream": {
                        "codec": "truehd",
                        "channels": 8,
                    },
                    "currentvideostream": {
                        "codec": "hevc",
                        "width": 3840,
                        "height": 2160,
                    },
                }
            ),
        ),
        FakeResponse(
            200,
            rpc_result(
                {"Player.Passthrough": True}
            ),
        ),
        FakeResponse(
            200,
            rpc_result({"value": 2}),
        ),
    ]
)
video_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=video_session,
)

playing = video_controller.now_playing()

assert playing is not None
assert playing["item"]["title"] == "A Movie"
assert playing["properties"]["currentvideostream"]["codec"] == "hevc"
assert playing["audio_passthrough"] is True
assert playing["display_refresh_managed"] is True
assert video_session.calls[3]["json"]["method"] == (
    "XBMC.GetInfoBooleans"
)
assert video_session.calls[3]["json"]["params"] == {
    "booleans": ["Player.Passthrough"]
}
assert video_session.calls[4]["json"]["method"] == (
    "Settings.GetSettingValue"
)
assert video_session.calls[4]["json"]["params"] == {
    "setting": "videoplayer.adjustrefreshrate"
}

print(
    "✓ A genuine video player's item, stream properties and live "
    "audio/display ownership are returned together"
)

unknown_ownership_session = SequencedSession(
    [
        FakeResponse(
            200,
            rpc_result([{"playerid": 1, "type": "video"}]),
        ),
        FakeResponse(
            200,
            rpc_result(
                {
                    "item": {
                        "title": "A Movie",
                        "file": "C:\\Media\\Movies\\a-movie.mkv",
                    }
                }
            ),
        ),
        FakeResponse(200, rpc_result({})),
        FakeResponse(200, rpc_result({})),
        FakeResponse(200, rpc_result({"value": "unexpected"})),
    ]
)
unknown_ownership = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=unknown_ownership_session,
).now_playing()

assert unknown_ownership["audio_passthrough"] is None
assert unknown_ownership["display_refresh_managed"] is None

print("✓ Unrecognised ownership values remain safely unknown")

failing_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=FakeSession(error=OSError("connection refused")),
)

assert failing_controller.is_reachable() is False
assert failing_controller.now_playing() is None

unauthorized_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=FakeSession(response=FakeResponse(401)),
)

assert unauthorized_controller.is_reachable() is False

print(
    "✓ A network error or bad response is treated as unreachable, "
    "never raised"
)

print()
print("✓ Kodi controller test passed")
