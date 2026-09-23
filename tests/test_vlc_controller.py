from app.vlc_controller import (
    VlcConfigurationError,
    VlcController,
)
from app.secure_settings import SecureSettingsStore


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

assert network_controller.now_playing() is None

print(
    "✓ A non-file source (a network stream) is not reported as "
    "playing - there is no real local file to probe"
)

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

print()
print("✓ VLC controller test passed")
