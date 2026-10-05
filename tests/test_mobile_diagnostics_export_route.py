from app.api import routes
from app.api.server import OrionAPIServer
from app.secure_settings import SecureSettingsStore
from app.mobile_tls import allow_plain_mobile_for_tests

# The running app only answers the mobile API over its encrypted port.
# This test drives those routes through Flask's plain test client, so
# it uses the tests-only opt-in (see app/mobile_tls.py).
allow_plain_mobile_for_tests()


print("=" * 60)
print("MOBILE DIAGNOSTICS EXPORT ROUTE TEST")
print("=" * 60)
print()


SNAPSHOT = {
    "status": "warning",
    "label": "Warning",
    "generated_at": "2026-09-02T12:00:00+00:00",
    "counts": {
        "healthy": 5,
        "warning": 1,
        "action_required": 1,
    },
    "checks": [],
}


class FakeDiagnostics:

    def __init__(self):

        self.calls = []

    def run(self, services=None, force=False):

        self.calls.append(
            {
                "services": services,
                "force": force,
            }
        )

        return SNAPSHOT

    def report(self, snapshot):

        assert snapshot is SNAPSHOT

        return (
            "STREAMGAFFER SAFE DIAGNOSTIC REPORT\n"
            "Overall status: Warning\n"
            "No private values included.\n"
        )


class FakeCinemaCheckup:

    def __init__(self):

        self.snapshot = None

    def latest(self):

        return self.snapshot

    def report(self, snapshot):

        assert snapshot is self.snapshot

        return (
            "Overall status: Ready\n"
            "No private values included.\n"
        )


class FakeCinemaStateMonitor:

    def get(self):

        return {"active": False, "components": {}}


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


original_diagnostics = routes.system_diagnostics
original_service_get_all = routes.service_status.get_all
original_cinema_checkup = routes.cinema_checkup
original_cinema_state_monitor = routes.cinema_state_monitor
original_snapshot = routes.setup_profile_manager.snapshot
original_store = routes.secure_settings_store

fake_diagnostics = FakeDiagnostics()
fake_cinema_checkup = FakeCinemaCheckup()
fake_store = FakeSecureSettingsStore(token="a-real-token-value-1234567890ab")

routes.system_diagnostics = fake_diagnostics
routes.service_status.get_all = lambda: [
    {"name": "AIOStreams", "healthy": True}
]
routes.cinema_checkup = fake_cinema_checkup
routes.cinema_state_monitor = FakeCinemaStateMonitor()
routes.setup_profile_manager.snapshot = (
    lambda: profile_with(mobile_api_enabled=True)
)
routes.secure_settings_store = fake_store

try:

    client = OrionAPIServer().app.test_client()

    no_token = client.post("/api/mobile/diagnostics/export")

    assert no_token.status_code == 403
    assert fake_diagnostics.calls == []

    print("✓ Missing bearer token is refused before anything runs")

    response = client.post(
        "/api/mobile/diagnostics/export",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
    )

    assert response.status_code == 200
    body = response.get_json()
    assert "no-store" in response.headers["Cache-Control"]
    assert "STREAMGAFFER SAFE DIAGNOSTIC REPORT" in body["report"]
    assert "CINEMA CHECKUP" in body["report"]
    assert "has not been run yet" in body["report"]

    print(
        "✓ A valid call returns the same combined report text the "
        "desktop download produces, as JSON"
    )

    fake_cinema_checkup.snapshot = {
        "generated_at": "2026-09-02T12:05:00+00:00",
        "label": "Ready",
        "checks": [],
    }

    with_checkup = client.post(
        "/api/mobile/diagnostics/export",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
    ).get_json()

    assert "LAST SAVED CINEMA CHECKUP" in with_checkup["report"]
    assert "2026-09-02T12:05:00+00:00" in with_checkup["report"]
    assert "has not been run yet" not in with_checkup["report"]

    print(
        "✓ The exported report includes Cinema Checkup results once "
        "available, same as the desktop version"
    )

finally:

    routes.system_diagnostics = original_diagnostics
    routes.service_status.get_all = original_service_get_all
    routes.cinema_checkup = original_cinema_checkup
    routes.cinema_state_monitor = original_cinema_state_monitor
    routes.setup_profile_manager.snapshot = original_snapshot
    routes.secure_settings_store = original_store

print()
print("✓ Mobile diagnostics export route test passed")
