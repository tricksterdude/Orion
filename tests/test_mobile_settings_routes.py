from app.api import routes
from app.api.server import OrionAPIServer
from app.push_notifications import PushNotificationError
from app.secure_settings import SecureSettingsStore
from app.mobile_tls import allow_plain_mobile_for_tests

# The running app only answers the mobile API over its encrypted port.
# This test drives those routes through Flask's plain test client, so
# it uses the tests-only opt-in (see app/mobile_tls.py).
allow_plain_mobile_for_tests()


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
        # Mirrors a real PushNotifier.broadcast() with nothing
        # registered: it raises the same "No push token is registered
        # yet." error rather than silently doing nothing, until a test
        # flips this on to simulate at least one registered device.
        self.has_devices = False

    def broadcast(self, title, body, notification_type=None):
        if not self.has_devices:
            raise PushNotificationError(
                "No push token is registered yet."
            )
        if self.raise_error:
            raise self.raise_error
        self.sent.append((title, body, notification_type))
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
        "window_fallback": True,
    }

    print("✓ All five notification types default to on until explicitly set")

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
        "window_fallback": True,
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

    fake_push_notifier.has_devices = True

    response = client.post("/api/mobile/push/test", headers=AUTH)

    assert response.status_code == 200
    assert response.get_json() == {"sent": True}
    assert fake_push_notifier.sent == [
        (
            "StreamGaffer",
            "This is a test notification from StreamGaffer.",
            "test",
        )
    ]

    print("✓ A registered device gets a real test push sent to it")

    # --- Test push: sending fails ---

    fake_push_notifier.raise_error = PushNotificationError(
        "StreamGaffer could not send the push notification."
    )

    response = client.post("/api/mobile/push/test", headers=AUTH)

    assert response.status_code == 400
    assert "could not send" in response.get_json()["error"]

    print("✓ A failed send surfaces as a 400, not a crash")

    # --- Window fallback notify: loopback-only, not part of the mobile
    # API token surface, called by the desktop window's own separate
    # helper process rather than the phone app ---

    fake_push_notifier.raise_error = None
    fake_push_notifier.sent = []

    remote = client.post(
        "/window/fallback-notify",
        environ_base={"REMOTE_ADDR": "192.0.2.10"},
    )
    assert remote.status_code == 403
    assert fake_push_notifier.sent == []

    print("✓ The fallback-notify route refuses a non-loopback caller")

    # A web page open in the user's browser can make the browser POST
    # to loopback too, but the browser always labels such a request;
    # the desktop window's own plain-Python helper never does.
    fake_push_notifier.has_devices = True

    for browser_headers in (
        {"Origin": "http://evil.example"},
        {"Origin": "null"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
        {"Sec-Fetch-Site": "same-origin"},
        {"Origin": "http://evil.example", "Sec-Fetch-Site": "cross-site"},
    ):
        browser_request = client.post(
            "/window/fallback-notify",
            headers=browser_headers,
        )
        assert browser_request.status_code == 403, browser_headers

    assert fake_push_notifier.sent == []

    print(
        "✓ The fallback-notify route refuses a request a browser "
        "labelled with an Origin or a non-direct Sec-Fetch-Site"
    )

    fake_push_notifier.has_devices = False

    response = client.post("/window/fallback-notify")
    assert response.status_code == 200
    assert response.get_json() == {"acknowledged": True}
    assert fake_push_notifier.sent == []

    print(
        "✓ With no device registered, the route still acknowledges "
        "but sends nothing"
    )

    fake_push_notifier.has_devices = True

    response = client.post("/window/fallback-notify")
    assert response.status_code == 200
    assert response.get_json() == {"acknowledged": True}
    assert fake_push_notifier.sent == [
        (
            "StreamGaffer",
            "StreamGaffer opened in your browser instead of its "
            "usual window.",
            "window_fallback",
        )
    ]

    print(
        "✓ A registered device gets a real push when the native window "
        "falls back to the browser"
    )

    fake_push_notifier.sent = []
    fake_store.values[
        SecureSettingsStore.MOBILE_NOTIFY_WINDOW_FALLBACK
    ] = "off"

    response = client.post("/window/fallback-notify")
    assert response.status_code == 200
    assert fake_push_notifier.sent == []

    print(
        "✓ Turning the window-fallback preference off suppresses the "
        "push"
    )

    fake_store.values[
        SecureSettingsStore.MOBILE_NOTIFY_WINDOW_FALLBACK
    ] = "on"
    fake_push_notifier.raise_error = PushNotificationError(
        "StreamGaffer could not send the push notification."
    )

    response = client.post("/window/fallback-notify")
    assert response.status_code == 200
    assert response.get_json() == {"acknowledged": True}

    print(
        "✓ A failed send is swallowed, not surfaced as an error - the "
        "desktop window has already opened the browser fallback "
        "regardless by the time this is called"
    )

finally:

    routes.setup_profile_manager.snapshot = original_snapshot
    routes.secure_settings_store = original_store
    routes.push_notifier = original_push_notifier

print()
print("✓ Mobile settings route test passed")
