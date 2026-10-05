from app.api import routes
from app.api.server import OrionAPIServer
from app.cinema_checkup import CinemaCheckupError
from app.secure_settings import SecureSettingsStore
from app.mobile_tls import allow_plain_mobile_for_tests

# The running app only answers the mobile API over its encrypted port.
# This test drives those routes through Flask's plain test client, so
# it uses the tests-only opt-in (see app/mobile_tls.py).
allow_plain_mobile_for_tests()


print("=" * 60)
print("MOBILE CHECKUP ROUTE TEST")
print("=" * 60)
print()


SNAPSHOT = {
    "version": 3,
    "generated_at": "2026-09-27T12:00:00+00:00",
    "status": "warning",
    "display_status": "warning",
    "label": "Ready with notes",
    "counts": {
        "healthy": 10,
        "warning": 1,
        "action_required": 0,
    },
    "checks": [
        {
            "id": "desktop_baseline",
            "category": "Picture",
            "name": "Desktop restoration baseline",
            "status": "warning",
            "label": "Ready with notes",
            "summary": "The current display mode differs from the baseline.",
            "guidance": "Confirm the normal desktop mode in Setup.",
            "detail": "3840x2160 at 23 Hz.",
        },
    ],
    "notes_acknowledged": False,
    "has_acknowledgeable_notes": True,
}


class FakeCheckup:

    def __init__(self):

        self.calls = []
        self.cached = None
        self.acknowledge_result = True
        self.acknowledge_error = None
        self.acknowledge_calls = 0

    def run(self, services=None, playback_active=False):

        self.calls.append(
            {
                "services": services,
                "playback_active": playback_active,
            }
        )

        if playback_active:
            raise CinemaCheckupError(
                "Cinema Checkup cannot run during playback. Stop the "
                "title and wait for StreamGaffer to restore the desktop "
                "first."
            )

        return SNAPSHOT

    def latest(self):

        return self.cached

    def acknowledge_notes(self):

        self.acknowledge_calls += 1

        if self.acknowledge_error is not None:
            raise self.acknowledge_error

        return self.acknowledge_result


class FakeAudioGuidance:

    def __init__(self):

        self.active = False

    def get(self):

        return {"active": self.active}


class FakeSecureSettingsStore:

    def __init__(self, token=None):

        self.token = token
        self.connected = False

    def get(self, key, default=None):

        if key == SecureSettingsStore.MOBILE_API_TOKEN:
            return self.token

        if key == SecureSettingsStore.MOBILE_API_CONNECTED:
            return "connected" if self.connected else None

        return default

    def set(self, key, value):

        if key == SecureSettingsStore.MOBILE_API_TOKEN:
            self.token = value

        if key == SecureSettingsStore.MOBILE_API_CONNECTED:
            self.connected = True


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


original_checkup = routes.cinema_checkup
original_audio_guidance = routes.audio_guidance_status
original_service_get_all = routes.service_status.get_all
original_snapshot = routes.setup_profile_manager.snapshot
original_store = routes.secure_settings_store

fake_checkup = FakeCheckup()
fake_audio_guidance = FakeAudioGuidance()
services = [{"name": "AIOStreams", "healthy": True}]
fake_store = FakeSecureSettingsStore(token="a-real-token-value-1234567890ab")

routes.cinema_checkup = fake_checkup
routes.audio_guidance_status = fake_audio_guidance
routes.service_status.get_all = lambda: services
routes.setup_profile_manager.snapshot = (
    lambda: profile_with(mobile_api_enabled=True)
)
routes.secure_settings_store = fake_store

try:

    client = OrionAPIServer().app.test_client()

    response = client.post("/api/mobile/checkup/run")

    assert response.status_code == 403
    assert fake_checkup.calls == []

    print("✓ Missing bearer token is refused before Cinema Checkup runs")

    response = client.post(
        "/api/mobile/checkup/run",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
    )

    assert response.status_code == 200
    body = response.get_json()
    assert body["status"] == "warning"
    assert body["label"] == "Ready with notes"
    assert body["generated_at"] == "2026-09-27T12:00:00+00:00"
    assert body["counts"] == SNAPSHOT["counts"]
    assert body["checks"] == SNAPSHOT["checks"]
    assert "version" not in body
    assert "notes_acknowledged" not in body
    assert fake_checkup.calls[-1] == {
        "services": services,
        "playback_active": False,
    }

    print(
        "✓ A valid call runs Cinema Checkup and returns its result, "
        "trimmed to the fields the app needs"
    )

    fake_audio_guidance.active = True

    refused = client.post(
        "/api/mobile/checkup/run",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
    )

    assert refused.status_code == 400
    assert "cannot run during playback" in refused.get_json()["error"]
    assert fake_checkup.calls[-1]["playback_active"] is True

    print(
        "✓ A checkup during playback is refused the same way the web "
        "page's own route refuses it"
    )

    no_token_status = client.get("/api/mobile/checkup/status")

    assert no_token_status.status_code == 403

    print("✓ Missing bearer token is refused for the status route too")

    not_run_status = client.get(
        "/api/mobile/checkup/status",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
    )

    assert not_run_status.status_code == 200
    not_run_body = not_run_status.get_json()
    assert not_run_body["status"] == "not_run"
    assert not_run_body["label"] == "Not run yet"
    assert not_run_body["generated_at"] is None
    assert not_run_body["counts"] == {}
    assert not_run_body["checks"] == []
    assert len(fake_checkup.calls) == 2

    print(
        "✓ A phone asking before any checkup has ever run gets a plain "
        "'not run yet' answer, not an error"
    )

    fake_checkup.cached = SNAPSHOT

    cached_status = client.get(
        "/api/mobile/checkup/status",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
    )

    assert cached_status.status_code == 200
    cached_body = cached_status.get_json()
    assert cached_body["status"] == "warning"
    assert cached_body["label"] == "Ready with notes"
    assert cached_body["generated_at"] == "2026-09-27T12:00:00+00:00"
    assert cached_body["counts"] == SNAPSHOT["counts"]
    assert cached_body["checks"] == SNAPSHOT["checks"]
    assert "no-store" in cached_status.headers["Cache-Control"]

    print(
        "✓ The status route reads the last saved result without "
        "re-running Cinema Checkup, for a live Home screen tile"
    )

    no_token_acknowledge = client.post("/api/mobile/checkup/acknowledge")

    assert no_token_acknowledge.status_code == 403
    assert fake_checkup.acknowledge_calls == 0

    print("✓ Missing bearer token is refused for the acknowledge route too")

    acknowledged_response = client.post(
        "/api/mobile/checkup/acknowledge",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
    )

    assert acknowledged_response.status_code == 200
    assert acknowledged_response.get_json() == {"acknowledged": True}
    assert fake_checkup.acknowledge_calls == 1
    assert "no-store" in acknowledged_response.headers["Cache-Control"]

    print(
        "✓ A valid call marks Cinema Checkup's notes as read, same as "
        "the desktop page's own button"
    )

    fake_checkup.acknowledge_result = False

    nothing_to_acknowledge = client.post(
        "/api/mobile/checkup/acknowledge",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
    )

    assert nothing_to_acknowledge.status_code == 200
    assert nothing_to_acknowledge.get_json() == {"acknowledged": False}

    print(
        "✓ Acknowledging when there is nothing to acknowledge is not "
        "treated as an error"
    )

    fake_checkup.acknowledge_error = CinemaCheckupError(
        "Run Cinema Checkup before marking notes as read."
    )

    failed_acknowledge = client.post(
        "/api/mobile/checkup/acknowledge",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
    )

    assert failed_acknowledge.status_code == 400
    assert (
        "before marking notes as read"
        in failed_acknowledge.get_json()["error"]
    )

    print(
        "✓ Acknowledging before Cinema Checkup has ever run is refused "
        "with a clear error, not a crash"
    )

finally:

    routes.cinema_checkup = original_checkup
    routes.audio_guidance_status = original_audio_guidance
    routes.service_status.get_all = original_service_get_all
    routes.setup_profile_manager.snapshot = original_snapshot
    routes.secure_settings_store = original_store

print()
print("✓ Mobile checkup route test passed")
