from app import lifecycle
from app.api import routes
from app.api.server import OrionAPIServer
from app.secure_settings import SecureSettingsStore
from app.mobile_tls import allow_plain_mobile_for_tests

# The running app only answers the mobile API over its encrypted port.
# This test drives those routes through Flask's plain test client, so
# it uses the tests-only opt-in (see app/mobile_tls.py).
allow_plain_mobile_for_tests()


print("=" * 60)
print("MOBILE OPERATIONS ROUTES TEST")
print("=" * 60)
print()


class FakeSecureSettingsStore:

    def __init__(self, token=None):

        self.token = token

    def get(self, key, default=None):

        if key == SecureSettingsStore.MOBILE_API_TOKEN:
            return self.token

        return default

    def set(self, key, value):

        if key == SecureSettingsStore.MOBILE_API_TOKEN:
            self.token = value


class FakeCinemaStateMonitor:

    def __init__(self, state):

        self.state = state

    def get(self):

        return self.state


class FakeServiceStatus:

    def __init__(self, services):

        self._services = services

    def get_all(self):

        return self._services


class FakeHistoryStore:

    def __init__(self, current=None):

        self.current = current


def profile_with(mobile_api_enabled, network_access_enabled=True):

    return {
        "media": {
            "playback": {
                "player": "Stremio",
                "network_access_enabled": network_access_enabled,
                "mobile_api_enabled": mobile_api_enabled,
            }
        }
    }


original_snapshot = routes.setup_profile_manager.snapshot
original_store = routes.secure_settings_store
original_spawn_helper = routes.spawn_restart_helper
original_schedule_stop = routes.schedule_runtime_stop
original_cinema_state_monitor = routes.cinema_state_monitor
original_service_status = routes.service_status
original_history_store = routes.history_store

fake_store = FakeSecureSettingsStore(token="a-real-token-value-1234567890ab")

routes.setup_profile_manager.snapshot = (
    lambda: profile_with(mobile_api_enabled=True)
)
routes.secure_settings_store = fake_store

try:

    client = OrionAPIServer().app.test_client()
    headers = {
        "Authorization": "Bearer a-real-token-value-1234567890ab"
    }

    # --- restart ---

    restart_calls = {"spawned": 0, "scheduled": 0}
    routes.spawn_restart_helper = (
        lambda: restart_calls.__setitem__(
            "spawned", restart_calls["spawned"] + 1
        )
    )
    routes.schedule_runtime_stop = (
        lambda: restart_calls.__setitem__(
            "scheduled", restart_calls["scheduled"] + 1
        )
    )

    no_token_restart = client.post("/api/mobile/restart")

    assert no_token_restart.status_code == 403
    assert restart_calls == {"spawned": 0, "scheduled": 0}

    print("✓ Restart is refused without a valid bearer token")

    restart_response = client.post(
        "/api/mobile/restart", headers=headers
    )

    assert restart_response.status_code == 200
    assert restart_calls == {"spawned": 1, "scheduled": 1}
    assert lifecycle.window_kept_through_restart()
    restart_body = restart_response.get_json()
    assert restart_body["status"] == "restarting"
    assert restart_body["previous_instance"] == routes.runtime_instance_id
    assert "no-store" in restart_response.headers["Cache-Control"]

    print(
        "✓ A valid call triggers the same restart mechanism the "
        "desktop Setup page uses"
    )

    # --- cinema state ---

    routes.cinema_state_monitor = FakeCinemaStateMonitor(
        {
            "active": True,
            "components": {
                "display": {
                    "status": "healthy",
                    "message": "Matches the active-session target.",
                }
            },
        }
    )

    no_token_state = client.get("/api/mobile/cinema-state")

    assert no_token_state.status_code == 403

    print("✓ Cinema state is refused without a valid bearer token")

    state_response = client.get(
        "/api/mobile/cinema-state", headers=headers
    )

    assert state_response.status_code == 200
    state_body = state_response.get_json()
    assert state_body["active"] is True
    assert state_body["components"]["display"]["status"] == "healthy"
    assert "no-store" in state_response.headers["Cache-Control"]

    print(
        "✓ A valid call returns the same live cinema-state observation "
        "the desktop homepage already shows"
    )

    # --- services ---

    routes.service_status = FakeServiceStatus(
        [
            {
                "name": "AIOStreams",
                "slug": "aiostreams",
                "container": "aiostreams",
                "port": 3500,
                "url": "http://localhost:3500",
                "healthy": True,
                "status_code": 200,
                "response_time": 0.02,
            },
            {
                "name": "Jellyfin",
                "slug": "jellyfin",
                "container": "jellyfin",
                "port": 8096,
                "url": "http://localhost:8096",
                "healthy": False,
                "status_code": None,
                "response_time": None,
            },
        ]
    )

    no_token_services = client.get("/api/mobile/services")

    assert no_token_services.status_code == 403

    print("✓ Services status is refused without a valid bearer token")

    services_response = client.get(
        "/api/mobile/services", headers=headers
    )

    assert services_response.status_code == 200
    services_body = services_response.get_json()["services"]

    assert services_body == [
        {"name": "AIOStreams", "healthy": True},
        {"name": "Jellyfin", "healthy": False},
    ]
    assert "no-store" in services_response.headers["Cache-Control"]

    print(
        "✓ Each service is trimmed to name and healthy only - no "
        "container, port or URL detail leaks through"
    )

    # --- confirmed status ---

    routes.history_store = FakeHistoryStore(current=None)

    no_token_confirmed = client.get("/api/mobile/confirmed-status")

    assert no_token_confirmed.status_code == 403

    print("✓ Confirmed status is refused without a valid bearer token")

    inactive_response = client.get(
        "/api/mobile/confirmed-status", headers=headers
    )

    assert inactive_response.status_code == 200
    assert inactive_response.get_json() == {"active": False}

    print(
        "✓ With no session currently playing, confirmed status reports "
        "active: false rather than stale or guessed data"
    )

    routes.history_store = FakeHistoryStore(
        current={
            "playback": {"title": "A Movie", "source": "Kodi"},
            "output_signal": {
                "version": 1,
                "status": "verified",
                "status_label": "Verified",
                "summary": "The signal reported by your devices was read.",
                "capable": True,
                "picture": {
                    "status": "verified",
                    "status_label": "Verified",
                    "summary": (
                        "Signal reported by the television: "
                        "3840x2160 · 24 Hz · Dolby Vision."
                    ),
                    "capable": True,
                    "resolution": "3840x2160",
                    "refresh_hz": 24,
                    "dynamic_range": "Dolby Vision",
                },
                "audio": {
                    "status": "verified",
                    "status_label": "Verified",
                    "summary": (
                        "Signal reported by the receiver: Dolby Atmos."
                    ),
                    "capable": True,
                    "format": "Dolby Atmos",
                },
            },
        }
    )

    active_response = client.get(
        "/api/mobile/confirmed-status", headers=headers
    )

    assert active_response.status_code == 200
    active_body = active_response.get_json()

    assert active_body["active"] is True
    assert active_body["title"] == "A Movie"
    assert active_body["track_switch_id"] == "kodi"
    assert active_body["status"] == "verified"
    assert active_body["picture"]["resolution"] == "3840x2160"
    assert active_body["audio"]["format"] == "Dolby Atmos"
    assert "no-store" in active_response.headers["Cache-Control"]

    print(
        "✓ With a session playing, confirmed status returns the same "
        "OutputSignalReadModel verdict already kept live for that "
        "session, plus its title and track_switch_id for context"
    )

    # --- track_switch_id: Stremio/Nuvio alias to mpv, matching the
    # players list's own alias, since its PlaybackRequest.source is
    # its own distinct label ("AIOStreams"), not "stremio" ---

    minimal_output_signal = {
        "version": 1,
        "status": "unavailable",
        "status_label": "Unavailable",
        "summary": "No configured device reports the incoming signal.",
        "capable": False,
        "picture": {
            "status": "unavailable",
            "status_label": "Unavailable",
            "summary": "The television does not report the picture signal.",
            "capable": False,
        },
        "audio": {
            "status": "unavailable",
            "status_label": "Unavailable",
            "summary": "The receiver does not report the audio format.",
            "capable": False,
        },
    }

    routes.history_store = FakeHistoryStore(
        current={
            "playback": {"title": "A Show", "source": "AIOStreams"},
            "output_signal": minimal_output_signal,
        }
    )

    stremio_response = client.get(
        "/api/mobile/confirmed-status", headers=headers
    )

    assert stremio_response.get_json()["track_switch_id"] == "mpv"

    print(
        "✓ track_switch_id aliases Stremio's own source label "
        "(AIOStreams) to mpv, the same alias the players list uses"
    )

    # --- track_switch_id: a player with no track-switch controller at
    # all (VLC) reports null, not a guess ---

    routes.history_store = FakeHistoryStore(
        current={
            "playback": {"title": "A Clip", "source": "VLC"},
            "output_signal": minimal_output_signal,
        }
    )

    vlc_response = client.get(
        "/api/mobile/confirmed-status", headers=headers
    )

    assert vlc_response.get_json()["track_switch_id"] is None

    print(
        "✓ track_switch_id is null for a player with no track-switch "
        "controller at all, rather than guessing"
    )

    # --- track_switch_id: Nuvio deliberately does NOT alias to mpv,
    # unlike Stremio - its mpv path is only optional/unconfirmed ---

    routes.history_store = FakeHistoryStore(
        current={
            "playback": {
                "title": "A Film",
                "source": "Nuvio via AIOStreams",
            },
            "output_signal": minimal_output_signal,
        }
    )

    nuvio_response = client.get(
        "/api/mobile/confirmed-status", headers=headers
    )

    assert nuvio_response.get_json()["track_switch_id"] is None

    print(
        "✓ track_switch_id is null for Nuvio, not guessed as mpv - "
        "live-reported 2026-09-29 that guessing mpv here produced "
        "'No active session' errors when Nuvio wasn't actually using "
        "mpv as its player"
    )

finally:

    routes.setup_profile_manager.snapshot = original_snapshot
    routes.secure_settings_store = original_store
    routes.spawn_restart_helper = original_spawn_helper
    routes.schedule_runtime_stop = original_schedule_stop
    routes.cinema_state_monitor = original_cinema_state_monitor
    routes.service_status = original_service_status
    routes.history_store = original_history_store

print()
print("✓ Mobile operations routes test passed")
