import socket
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from app.kodi_controller import (
    KodiConfigurationError,
    KodiController,
    _reset_reachability_cache,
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


class FakeActivator:

    def __init__(self, foreground_result=True):
        self.calls = []
        self.foreground_result = foreground_result

    def activate(self, **options):
        self.calls.append(options)
        return self.foreground_result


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

dns_lookup = patch(
    "app.network_address.socket.getaddrinfo",
    side_effect=fake_getaddrinfo,
)
fake_dns = dns_lookup.start()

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

SECRET = "kodi-test-password"

# ---- Host names are resolved, not just shape-checked ---------------

# Literal IPs are still checked directly (regression).
assert KodiController.validate_host("127.0.0.1") == "127.0.0.1"
assert KodiController.validate_host("10.0.0.5:8080") == "10.0.0.5:8080"

try:
    KodiController.validate_host("8.8.8.8:8080")
    raise AssertionError("A public IP address was accepted")
except KodiConfigurationError as error:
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
        KodiController.validate_host(public_name)
        raise AssertionError(
            f"A name resolving to a public address was accepted: "
            f"{public_name}"
        )
    except KodiConfigurationError as error:
        assert "local network" in str(error)

# A name that resolves only to local addresses is still accepted.
assert KodiController.validate_host("media-box:8080") == "media-box:8080"
assert KodiController.validate_host("localhost:8080") == "localhost:8080"

# A name that can't be resolved right now (a switched-off *.local
# server) is still accepted - it is re-checked before any request.
assert KodiController.validate_host("offline.local") == "offline.local"

# Re-reading an already-saved profile checks the shape only, with no
# DNS lookup on every read.
fake_dns.reset_mock()
assert KodiController.validate_host(
    "media.attacker.example",
    resolve=False,
) == "media.attacker.example"
assert fake_dns.call_count == 0

print(
    "✓ Kodi's host name is resolved, and refused if it points "
    "outside the local network"
)


def attempted_requests(host):

    session = RecordingSession()
    controller = KodiController(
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
    "✓ Kodi's stored secret is only ever sent to a host that "
    "resolves to the local network"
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

assert no_auth_session.calls[0]["timeout"] == (
    KodiController.REQUEST_TIMEOUT
)

print(
    "✓ is_reachable() uses the controller's own full REQUEST_TIMEOUT "
    "(3s) by default - the generous timeout real user-triggered "
    "actions like Setup's test-connection button need"
)

short_timeout_session = FakeSession(
    response=FakeResponse(200, rpc_result("pong"))
)
short_timeout_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=short_timeout_session,
)

assert short_timeout_controller.is_reachable(timeout=0.5) is True
assert short_timeout_session.calls[0]["timeout"] == 0.5

print(
    "✓ is_reachable() accepts its own short timeout override - found "
    "live 2026-10-02 that the mobile catalog's hot-path reachability "
    "check needs a much shorter one than real commands do, the same "
    "way MPC-HC's own status() already does, otherwise a slow/"
    "unreachable Kodi stalls every single /api/mobile/players poll"
)

_reset_reachability_cache()

counting_session = FakeSession(
    response=FakeResponse(200, rpc_result("pong"))
)
cache_controller_a = KodiController(
    configuration=FakeConfiguration(host="192.168.1.71:8080"),
    session=counting_session,
)
cache_controller_b = KodiController(
    configuration=FakeConfiguration(host="192.168.1.71:8080"),
    session=counting_session,
)

assert cache_controller_a.cached_is_reachable(timeout=0.5) is True
assert cache_controller_a.cached_is_reachable(timeout=0.5) is True
assert cache_controller_b.cached_is_reachable(timeout=0.5) is True
assert len(counting_session.calls) == 1

print(
    "✓ cached_is_reachable() only does one real probe for repeated "
    "calls within the cache window - found live 2026-10-02 that even "
    "with every individual probe correctly bounded to 0.5s, a burst "
    "of 20-30+ concurrent /api/mobile/players requests each doing "
    "their own probe piled up enough real blocking I/O to push some "
    "of them past the mobile app's 10s client timeout"
)

assert len(counting_session.calls) == 1, (
    "a second KodiController built for the same host must share the "
    "cache, not keep its own - the mobile API's own module-level "
    "singleton and ProviderManager's separately-constructed instance "
    "are genuinely different objects, same reason Jellyfin's own "
    "pending-selection store had to move to module-level state"
)

_reset_reachability_cache()

fresh_probe_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.71:8080"),
    session=counting_session,
)

assert fresh_probe_controller.cached_is_reachable(timeout=0.5) is True
assert len(counting_session.calls) == 2

print(
    "✓ _reset_reachability_cache() genuinely clears the shared cache, "
    "the next call pays for a real probe again"
)

different_host_session = FakeSession(
    response=FakeResponse(200, rpc_result("pong"))
)
different_host_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.72:8080"),
    session=different_host_session,
)

assert (
    different_host_controller.cached_is_reachable(timeout=0.5) is True
)
assert len(different_host_session.calls) == 1
assert len(counting_session.calls) == 2

print(
    "✓ The cache is keyed on the configured host, so a different "
    "Kodi connection never serves another one's cached result"
)

expiring_session = FakeSession(
    response=FakeResponse(200, rpc_result("pong"))
)
expiring_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.73:8080"),
    session=expiring_session,
)

assert (
    expiring_controller.cached_is_reachable(timeout=0.5, max_age=0.0)
    is True
)
assert (
    expiring_controller.cached_is_reachable(timeout=0.5, max_age=0.0)
    is True
)
assert len(expiring_session.calls) == 2

print(
    "✓ A max_age of 0 (or once real time has actually passed beyond "
    "it) means every call pays for a fresh probe again, confirming "
    "the cache genuinely expires rather than sticking forever"
)

_reset_reachability_cache()

localhost_url_session = FakeSession(
    response=FakeResponse(200, rpc_result("pong"))
)
localhost_url_controller = KodiController(
    configuration=FakeConfiguration(host="localhost:8080"),
    session=localhost_url_session,
)
localhost_url_controller.is_reachable()

assert localhost_url_session.calls[0]["url"] == (
    "http://127.0.0.1:8080/jsonrpc"
)

upper_localhost_session = FakeSession(
    response=FakeResponse(200, rpc_result("pong"))
)
upper_localhost_controller = KodiController(
    configuration=FakeConfiguration(host="LOCALHOST:8080"),
    session=upper_localhost_session,
)
upper_localhost_controller.is_reachable()

assert upper_localhost_session.calls[0]["url"] == (
    "http://127.0.0.1:8080/jsonrpc"
)

no_port_session = FakeSession(
    response=FakeResponse(200, rpc_result("pong"))
)
no_port_controller = KodiController(
    configuration=FakeConfiguration(host="localhost"),
    session=no_port_session,
)
no_port_controller.is_reachable()

assert no_port_session.calls[0]["url"] == "http://127.0.0.1/jsonrpc"

lan_url_session = FakeSession(
    response=FakeResponse(200, rpc_result("pong"))
)
lan_url_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.55:8080"),
    session=lan_url_session,
)
lan_url_controller.is_reachable()

assert lan_url_session.calls[0]["url"] == (
    "http://192.168.1.55:8080/jsonrpc"
)

print(
    "✓ A configured 'localhost' host (any case, with or without a "
    "port) connects to the literal 127.0.0.1 instead - found live "
    "2026-10-02, timed directly against Richard's own real "
    "'localhost:8080': Windows resolves 'localhost' to BOTH ::1 and "
    "127.0.0.1, and urllib3 retries each with its own full connect "
    "timeout, doubling every attempt (~1.0s instead of ~0.5s). A LAN "
    "address is left exactly as configured, since it's already a "
    "literal IP with nothing to resolve"
)

assert KodiController.validate_host("localhost:8080") == (
    "localhost:8080"
)

print(
    "✓ The saved/displayed host string in Setup is untouched by this "
    "- only the URL actually used to connect is rewritten, so "
    "Richard's own saved 'localhost:8080' still reads back exactly "
    "as he typed it"
)

_reset_reachability_cache()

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

        self.calls.append(
            {"url": url, "json": json, "timeout": timeout}
        )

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

no_player_timeout_session = SequencedSession(
    [FakeResponse(200, rpc_result([]))]
)
KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=no_player_timeout_session,
).now_playing(timeout=0.5)

assert no_player_timeout_session.calls[0]["timeout"] == 0.5

default_timeout_session = SequencedSession(
    [FakeResponse(200, rpc_result([]))]
)
KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=default_timeout_session,
).now_playing()

assert default_timeout_session.calls[0]["timeout"] == (
    KodiController.REQUEST_TIMEOUT
)

print(
    "✓ now_playing() accepts an optional short timeout override - "
    "found live 2026-10-02 (same issue as Jellyfin/Emby/MPC-BE) that "
    "the mobile catalog's own 'is anything playing' check paid "
    "Kodi's full REQUEST_TIMEOUT on every single poll whenever it "
    "was unreachable, one of several contributors to an ~8s Quick "
    "Launch load. With no override, _call() falls back to the full, "
    "more tolerant REQUEST_TIMEOUT real callers like toggle_pause() "
    "still get"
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

audio_track_session = SequencedSession(
    [
        FakeResponse(
            200,
            rpc_result([{"playerid": 1, "type": "video"}]),
        ),
        FakeResponse(200, rpc_result("OK")),
    ]
)
audio_track_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=audio_track_session,
)
assert audio_track_controller.set_audio_track(2) is True
assert audio_track_session.calls[0]["json"]["method"] == (
    "Player.GetActivePlayers"
)
assert audio_track_session.calls[1]["json"]["method"] == (
    "Player.SetAudioStream"
)
assert audio_track_session.calls[1]["json"]["params"] == {
    "playerid": 1,
    "stream": 1,
}

print(
    "✓ set_audio_track() finds the active video player then sends "
    "Kodi's own real Player.SetAudioStream call, shifting the 1-based "
    "position down by one for Kodi's own zero-based stream index - "
    "confirmed live (2026-09-28) that sending it unshifted landed on "
    "the wrong track"
)

pause_session = SequencedSession(
    [
        FakeResponse(
            200,
            rpc_result([{"playerid": 1, "type": "video"}]),
        ),
        FakeResponse(200, rpc_result("OK")),
    ]
)
pause_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=pause_session,
)
assert pause_controller.toggle_pause() is True
assert pause_session.calls[1]["json"]["method"] == "Player.PlayPause"
assert pause_session.calls[1]["json"]["params"] == {
    "playerid": 1,
    "play": "toggle",
}

print(
    "✓ toggle_pause() finds the active video player then sends Kodi's "
    "own real Player.PlayPause with play=toggle, flipping whichever "
    "state it's actually in"
)

no_player_pause_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=SequencedSession(
        [FakeResponse(200, rpc_result([]))]
    ),
)
assert no_player_pause_controller.toggle_pause() is False

print(
    "✓ toggle_pause() with no active video player is refused plainly, "
    "not a crash"
)

subtitle_track_session = SequencedSession(
    [
        FakeResponse(
            200,
            rpc_result([{"playerid": 1, "type": "video"}]),
        ),
        FakeResponse(200, rpc_result("OK")),
    ]
)
subtitle_track_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=subtitle_track_session,
)
assert subtitle_track_controller.set_subtitle_track(1) is True
assert subtitle_track_session.calls[1]["json"]["params"] == {
    "playerid": 1,
    "subtitle": 0,
    "enable": True,
}

print(
    "✓ set_subtitle_track() enables subtitles at the same time as "
    "selecting one, since Kodi treats them as a separate on/off switch "
    "- same zero-based shift as set_audio_track()"
)

disable_subtitle_session = SequencedSession(
    [
        FakeResponse(
            200,
            rpc_result([{"playerid": 1, "type": "video"}]),
        ),
        FakeResponse(200, rpc_result("OK")),
    ]
)
disable_subtitle_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=disable_subtitle_session,
)
assert disable_subtitle_controller.set_subtitle_track(-1) is True
assert disable_subtitle_session.calls[1]["json"]["params"] == {
    "playerid": 1,
    "subtitle": "off",
    "enable": False,
}

print(
    "✓ -1 maps to Kodi's own 'off', the same convention every other "
    "controller in this codebase uses for disabling subtitles"
)

no_player_track_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=not_playing_session,
)
assert no_player_track_controller.set_audio_track(0) is False
assert no_player_track_controller.set_subtitle_track(0) is False

print(
    "✓ Track switching with no active video player is refused, never "
    "attempted"
)

tracks_session = SequencedSession(
    [
        FakeResponse(
            200,
            rpc_result([{"playerid": 1, "type": "video"}]),
        ),
        FakeResponse(
            200,
            rpc_result(
                {
                    "audiostreams": [
                        {"index": 0, "name": "English - TrueHD 7.1"},
                        {"index": 1, "name": "English - AC3 5.1"},
                    ],
                    "subtitles": [
                        {"index": 0, "name": "English (SDH)"},
                        {"index": 1, "name": "Spanish"},
                    ],
                    "currentaudiostream": {"index": 1},
                    "currentsubtitle": {"index": 0},
                    "subtitleenabled": True,
                }
            ),
        ),
    ]
)
tracks_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=tracks_session,
)
listed = tracks_controller.tracks()

assert listed["audio"] == [
    {"index": 1, "label": "English - TrueHD 7.1", "selected": False},
    {"index": 2, "label": "English - AC3 5.1", "selected": True},
]
assert listed["subtitle"] == [
    {"index": 1, "label": "English (SDH)", "selected": True},
    {"index": 2, "label": "Spanish", "selected": False},
]

print(
    "✓ tracks() lists every real track with a human label, re-numbered "
    "from Kodi's own zero-based streams to the same 1-based position "
    "set_audio_track()/set_subtitle_track() expect"
)
print(
    "✓ tracks() marks whichever stream currentaudiostream/"
    "currentsubtitle report as active, and only counts a subtitle as "
    "selected when subtitleenabled is genuinely on"
)

no_player_tracks_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=not_playing_session,
)
assert no_player_tracks_controller.tracks() is None

print(
    "✓ tracks() with no active video player is None, not a crash"
)

close_session = SequencedSession(
    [
        FakeResponse(
            200,
            rpc_result([{"playerid": 1, "type": "video"}]),
        ),
        FakeResponse(200, rpc_result("OK")),
    ]
)
close_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=close_session,
)
close_result = close_controller.close()

assert close_result == {"ok": True, "message": "Kodi was stopped."}
assert close_session.calls[1]["json"]["method"] == "Player.Stop"
assert close_session.calls[1]["json"]["params"] == {"playerid": 1}

print(
    "✓ close() finds the active video player then sends Kodi's own "
    "real Player.Stop - a soft stop, Kodi itself stays open, same as "
    "Jellyfin/Emby's close()"
)

no_player_close_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=not_playing_session,
)
no_player_close_result = no_player_close_controller.close()

assert no_player_close_result == {
    "ok": False,
    "message": "Kodi is not playing anything right now.",
}

print(
    "✓ close() with no active video player is refused plainly, not a "
    "crash"
)

failed_close_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=SequencedSession(
        [
            FakeResponse(
                200,
                rpc_result([{"playerid": 1, "type": "video"}]),
            ),
            FakeResponse(200, payload={"jsonrpc": "2.0", "id": 1}),
        ]
    ),
)
failed_close_result = failed_close_controller.close()

assert failed_close_result == {
    "ok": False,
    "message": "StreamGaffer could not stop Kodi.",
}

print(
    "✓ close() reports failure plainly when Kodi's own response has "
    "no result"
)

quit_session = SequencedSession(
    [
        FakeResponse(200, rpc_result("pong")),
        FakeResponse(200, rpc_result("OK")),
    ]
)
quit_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=quit_session,
)

assert quit_controller.quit_application() == {
    "ok": True,
    "message": "Kodi was closed.",
}
assert quit_session.calls[0]["json"]["method"] == "JSONRPC.Ping"
assert quit_session.calls[1]["json"]["method"] == "Application.Quit"

closed_kodi_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=FakeSession(error=OSError("connection refused")),
)
assert closed_kodi_controller.quit_application() == {
    "ok": False,
    "message": "Kodi is not running.",
}

failed_quit_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
    session=SequencedSession(
        [
            FakeResponse(200, rpc_result("pong")),
            FakeResponse(200, payload={"jsonrpc": "2.0", "id": 1}),
        ]
    ),
)
assert failed_quit_controller.quit_application()["ok"] is False

print(
    "✓ quit_application() sends Kodi's own Application.Quit (closing Kodi "
    "itself, unlike close()'s stop-playback), and says plainly when Kodi is "
    "not running or does not accept it"
)
# ---- Local launch (Richard's own ask 2026-10-02, once he confirmed --
# ---- his real Kodi runs on this same PC) -----------------------------

with TemporaryDirectory() as directory:
    root = Path(directory)
    kodi_exe = root / "Kodi" / "kodi.exe"
    kodi_exe.parent.mkdir()
    kodi_exe.write_bytes(b"test")

    found = KodiController.installed_path(
        environment={"ProgramFiles": str(root)}
    )
    assert found == kodi_exe

    not_found = KodiController.installed_path(
        environment={"PATH": "C:\\Windows"}
    )
    assert not_found == Path()

print(
    "✓ installed_path() finds Kodi at its own real default install "
    "location (confirmed live 2026-10-02 against Richard's actual "
    "C:\\Program Files\\Kodi\\kodi.exe, and against Kodi's own "
    "official install docs) and returns an empty path when it isn't "
    "there"
)

loopback_controller = KodiController(
    configuration=FakeConfiguration(host="localhost:8080"),
)
lan_controller = KodiController(
    configuration=FakeConfiguration(host="192.168.1.60:8080"),
)
unconfigured_controller = KodiController(
    configuration=FakeConfiguration(host=""),
)

assert loopback_controller.host_is_loopback() is True
assert lan_controller.host_is_loopback() is False
assert unconfigured_controller.host_is_loopback() is False

print(
    "✓ host_is_loopback() is only true for localhost/127.0.0.1/::1 - "
    "a LAN address is deliberately NOT treated as loopback, since "
    "launching has to be certain it would start the same Kodi the "
    "configured host actually controls, not some unrelated local "
    "install that happens to share the PC"
)

with TemporaryDirectory() as directory:
    executable = Path(directory) / "kodi.exe"
    executable.write_bytes(b"test")

    not_loopback_launch = KodiController(
        configuration=FakeConfiguration(host="192.168.1.60:8080"),
        session=FakeSession(error=OSError("offline")),
        process_iter=lambda _fields: [],
        executable=executable,
    ).launch()

    assert not_loopback_launch == {
        "ok": False,
        "message": (
            "Kodi's configured address isn't this PC, so "
            "StreamGaffer can't launch it remotely."
        ),
    }

print(
    "✓ launch() refuses outright when the configured host isn't this "
    "PC, before touching the filesystem or spawning anything"
)

already_reachable_activator = FakeActivator()
already_reachable_launch = KodiController(
    configuration=FakeConfiguration(host="localhost:8080"),
    session=FakeSession(response=FakeResponse(200, rpc_result("pong"))),
    process_iter=lambda _fields: [],
    window_activator=already_reachable_activator,
).launch()

assert already_reachable_launch == {
    "ok": True,
    "foregrounded": True,
    "message": "Kodi was brought to the foreground.",
}
assert len(already_reachable_activator.calls) == 1

print(
    "✓ launch() brings an already-reachable Kodi to the foreground "
    "instead of starting a second instance"
)

running_not_reachable_activator = FakeActivator()
running_process = SimpleNamespace(
    info={"name": "kodi.exe", "pid": 777}
)
running_not_reachable_launch = KodiController(
    configuration=FakeConfiguration(host="localhost:8080"),
    session=FakeSession(error=OSError("not listening")),
    process_iter=lambda _fields: [running_process],
    window_activator=running_not_reachable_activator,
).launch()

assert running_not_reachable_launch["ok"] is True
assert (
    running_not_reachable_launch["message"]
    == "Kodi was brought to the foreground."
)

print(
    "✓ launch() also activates a Kodi that's running but not yet "
    "reachable (its own web interface not enabled/wrong port) rather "
    "than trying to start a second instance"
)

not_installed_launch = KodiController(
    configuration=FakeConfiguration(host="localhost:8080"),
    session=FakeSession(error=OSError("not listening")),
    process_iter=lambda _fields: [],
    executable=Path("missing.exe"),
).launch()

assert not_installed_launch == {
    "ok": False,
    "message": "StreamGaffer could not find Kodi.",
}

print(
    "✓ launch() is refused plainly when no local Kodi install was "
    "found, not a crash"
)

with TemporaryDirectory() as directory:
    executable = Path(directory) / "kodi.exe"
    executable.write_bytes(b"test")
    launches = []

    def launch_process(command, **options):
        launches.append((command, options))

        class FakeProcess:
            pid = 4242

            def poll(self):
                return None

        return FakeProcess()

    launch_activator = FakeActivator()
    launched = KodiController(
        configuration=FakeConfiguration(host="localhost:8080"),
        session=FakeSession(error=OSError("not listening")),
        process_iter=lambda _fields: [],
        process_launcher=launch_process,
        executable=executable,
        window_activator=launch_activator,
    ).launch()

    assert launched["ok"] is True
    assert launched["message"] == "Kodi was launched."
    assert launches[0][0] == [str(executable)]

print(
    "✓ launch() starts kodi.exe plainly, with no forced fullscreen "
    "flag the way MPC-HC's own launch does - Kodi's own windowing is "
    "controlled by its own persistent setting, not a per-launch "
    "command-line choice"
)

with TemporaryDirectory() as directory:
    executable = Path(directory) / "kodi.exe"
    executable.write_bytes(b"test")

    def failing_launch(command, **options):
        raise OSError("blocked")

    failed_launch = KodiController(
        configuration=FakeConfiguration(host="localhost:8080"),
        session=FakeSession(error=OSError("not listening")),
        process_iter=lambda _fields: [],
        process_launcher=failing_launch,
        executable=executable,
    ).launch()

assert failed_launch == {
    "ok": False,
    "message": "StreamGaffer could not launch Kodi.",
}

print(
    "✓ A launch failure (e.g. blocked by security software) is "
    "reported plainly, not raised"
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


def kodi_with(host, reservations):
    return KodiController(
        configuration=FakeConfiguration(host=host),
        port_reservations=reservations,
    )


assert kodi_with(
    "localhost:8080", FakeReservations()
).port_problem() is None

kodi_blocked = kodi_with(
    "localhost:8080", FakeReservations(reserved={8080})
).port_problem()

assert kodi_blocked["port"] == 8080
assert kodi_blocked["suggested_port"] == 24680
assert "Windows has taken over" in kodi_blocked["message"]
assert "not a fault in Kodi" in kodi_blocked["message"]
assert "Settings > Services > Control" in kodi_blocked["message"]
assert "localhost:24680" in kodi_blocked["message"]

print(
    "✓ When Windows has reserved Kodi's own port on this PC, "
    "port_problem() says so in plain words and which number to "
    "change it to"
)

for local_form in ("127.0.0.1:8080", "LOCALHOST:8080"):
    assert kodi_with(
        local_form, FakeReservations(reserved={8080})
    ).port_problem() is not None

remote_reservations = FakeReservations(reserved={8080})

assert kodi_with(
    "192.168.1.60:8080", remote_reservations
).port_problem() is None
assert remote_reservations.checked == []

print(
    "✓ A Kodi on another device is never checked - it opens its "
    "port there, where this PC's reservations do not apply"
)

assert kodi_with("", FakeReservations()).port_problem() is None

kodi_none_free = kodi_with(
    "localhost:8080",
    FakeReservations(reserved={8080}, free=()),
).port_problem()

assert kodi_none_free["suggested_port"] is None
assert "a different number" in kodi_none_free["message"]
assert "None" not in kodi_none_free["message"]

assert kodi_with(
    "localhost:8080", ExplodingReservations()
).port_problem() is None

print(
    "✓ No address saved, no free number, or the check itself failing "
    "never produces a broken message or a crash"
)

print()
print("✓ Kodi controller test passed")
