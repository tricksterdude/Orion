from app.api import routes
from app.api.server import OrionAPIServer
from app.push_notifications import PushNotificationError
from app.secure_settings import SecureSettingsStore


print("=" * 60)
print("MOBILE SETTINGS ROUTE TEST")
print("=" * 60)
print()


class FakeSecureSettingsStore:

    def __init__(self, token=None):
        self.token = token
        self.connected = False
        self.values = {}

    def get(self, key, default=None):
        if key == SecureSettingsStore.MOBILE_API_TOKEN:
            return self.token
        if key == SecureSettingsStore.MOBILE_API_CONNECTED:
            return "connected" if self.connected else None
        return self.values.get(key, default)

    def set(self, key, value):
        if key == SecureSettingsStore.MOBILE_API_TOKEN:
            self.token = value
        if key == SecureSettingsStore.MOBILE_API_CONNECTED:
            self.connected = True
        self.values[key] = value


class FakePushNotifier:

    def __init__(self):
        self.sent = []
        self.raise_error = None

    def send(self, fcm_token, title, body):
        if self.raise_error:
            raise self.raise_error
        self.sent.append((fcm_token, title, body))
        return True


def profile_with():
    return {
        "media": {
            "playback": {
                "player": "Stremio",
                "network_access_enabled": True,
                "mobile_api_enabled": True,
            }
        }
    }


original_snapshot = routes.setup_profile_manager.snapshot
original_store = routes.secure_settings_store
original_push_notifier = routes.push_notifier

fake_store = FakeSecureSettingsStore(token="a-real-token-value-1234567890ab")
fake_push_notifier = FakePushNotifier()
routes.secure_settings_store = fake_store
routes.setup_profile_manager.snapshot = profile_with
routes.push_notifier = fake_push_notifier

try:

    client = OrionAPIServer().app.test_client()
    AUTH = {"Authorization": "Bearer a-real-token-value-1234567890ab"}

    # --- Notification settings: auth gating ---

    response = client.get("/api/mobile/settings/notifications")
    assert response.status_code == 403

    response = client.post("/api/mobile/settings/notifications")
    assert response.status_code == 403

    print("✓ Both notification-settings routes require the bearer token")

    # --- Default state: both on, nothing ever set ---

    response = client.get(
        "/api/mobile/settings/notifications", headers=AUTH
    )

    assert response.status_code == 200
    assert response.get_json() == {
        "receiver_disconnect": True,
        "session_recap": True,
        "cinema_mismatch": True,
        "service_unhealthy": True,
    }

    print("✓ All four notification types default to on until explicitly set")

    # --- Turn one off ---

    response = client.post(
        "/api/mobile/settings/notifications",
        headers=AUTH,
        json={"receiver_disconnect": False},
    )

    assert response.status_code == 200
    assert response.get_json() == {
        "receiver_disconnect": False,
        "session_recap": True,
        "cinema_mismatch": True,
        "service_unhealthy": True,
    }
    assert (
        fake_store.values[
            SecureSettingsStore.MOBILE_NOTIFY_RECEIVER_DISCONNECT
        ]
        == "off"
    )

    print(
        "✓ Turning one preference off leaves the other untouched, and "
        "persists as 'off'"
    )

    response = client.get(
        "/api/mobile/settings/notifications", headers=AUTH
    )
    assert response.get_json()["receiver_disconnect"] is False

    print("✓ The updated preference is reflected back on a fresh read")

    # --- Turn it back on ---

    response = client.post(
        "/api/mobile/settings/notifications",
        headers=AUTH,
        json={"receiver_disconnect": True},
    )
    assert response.get_json()["receiver_disconnect"] is True

    print("✓ A preference can be turned back on")

    # --- The two new preference types work the same way ---

    response = client.post(
        "/api/mobile/settings/notifications",
        headers=AUTH,
        json={"cinema_mismatch": False, "service_unhealthy": False},
    )
    assert response.status_code == 200
    assert response.get_json()["cinema_mismatch"] is False
    assert response.get_json()["service_unhealthy"] is False
    assert (
        fake_store.values[
            SecureSettingsStore.MOBILE_NOTIFY_CINEMA_MISMATCH
        ]
        == "off"
    )
    assert (
        fake_store.values[
            SecureSettingsStore.MOBILE_NOTIFY_SERVICE_UNHEALTHY
        ]
        == "off"
    )

    print(
        "✓ Cinema-mismatch and service-unhealthy preferences can be "
        "set independently of the original two"
    )

    # --- Test push: no token registered ---

    response = client.post("/api/mobile/push/test", headers=AUTH)

    assert response.status_code == 400
    assert "No push token" in response.get_json()["error"]
    assert fake_push_notifier.sent == []

    print(
        "✓ Testing a push with no registered token is refused plainly"
    )

    # --- Test push: success ---

    fake_store.values[SecureSettingsStore.MOBILE_PUSH_TOKEN] = (
        "a-real-fcm-registration-token"
    )

    response = client.post("/api/mobile/push/test", headers=AUTH)

    assert response.status_code == 200
    assert response.get_json() == {"sent": True}
    assert fake_push_notifier.sent == [
        (
            "a-real-fcm-registration-token",
            "StreamGaffer",
            "This is a test notification from StreamGaffer.",
        )
    ]

    print("✓ A registered token gets a real test push sent to it")

    # --- Test push: sending fails ---

    fake_push_notifier.raise_error = PushNotificationError(
        "StreamGaffer could not send the push notification."
    )

    response = client.post("/api/mobile/push/test", headers=AUTH)

    assert response.status_code == 400
    assert "could not send" in response.get_json()["error"]

    print("✓ A failed send surfaces as a 400, not a crash")

finally:

    routes.setup_profile_manager.snapshot = original_snapshot
    routes.secure_settings_store = original_store
    routes.push_notifier = original_push_notifier

print()
print("✓ Mobile settings route test passed")
