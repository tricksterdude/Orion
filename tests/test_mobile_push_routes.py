from app.api import routes
from app.api.server import OrionAPIServer
from app.secure_settings import SecureSettingsStore


print("=" * 60)
print("MOBILE PUSH REGISTRATION ROUTE TEST")
print("=" * 60)
print()


class FakeSecureSettingsStore:

    def __init__(self, token=None):

        self.token = token
        self.connected = False
        self.push_token = None
        self.raise_on_push_set = None

    def get(self, key, default=None):

        if key == SecureSettingsStore.MOBILE_API_TOKEN:
            return self.token

        if key == SecureSettingsStore.MOBILE_API_CONNECTED:
            return "connected" if self.connected else None

        if key == SecureSettingsStore.MOBILE_PUSH_TOKEN:
            return self.push_token

        return default

    def set(self, key, value):

        if key == SecureSettingsStore.MOBILE_API_TOKEN:
            self.token = value

        if key == SecureSettingsStore.MOBILE_API_CONNECTED:
            self.connected = True

        if key == SecureSettingsStore.MOBILE_PUSH_TOKEN:
            if self.raise_on_push_set is not None:
                raise self.raise_on_push_set
            self.push_token = value

    def delete(self, key):

        return False


def profile_with(mobile_api_enabled, network_access_enabled=True, player="Stremio"):

    return {
        "media": {
            "playback": {
                "player": player,
                "network_access_enabled": network_access_enabled,
                "mobile_api_enabled": mobile_api_enabled,
            }
        }
    }


original_snapshot = routes.setup_profile_manager.snapshot
original_store = routes.secure_settings_store

fake_store = FakeSecureSettingsStore(token="a-real-token-value-1234567890ab")
routes.secure_settings_store = fake_store

try:

    server = OrionAPIServer()
    client = server.app.test_client()

    routes.setup_profile_manager.snapshot = (
        lambda: profile_with(mobile_api_enabled=True)
    )

    response = client.post("/api/mobile/push/register")

    assert response.status_code == 403

    print("✓ Missing bearer token is refused before the body is even read")

    response = client.post(
        "/api/mobile/push/register",
        headers={"Authorization": "Bearer wrong-token"},
        json={"fcm_token": "a-real-fcm-token-value"},
    )

    assert response.status_code == 403
    assert fake_store.push_token is None

    print("✓ Wrong token is refused, no token is stored")

    routes.setup_profile_manager.snapshot = (
        lambda: profile_with(mobile_api_enabled=False)
    )

    response = client.post(
        "/api/mobile/push/register",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
        json={"fcm_token": "a-real-fcm-token-value"},
    )

    assert response.status_code == 403
    assert fake_store.push_token is None

    print("✓ Disabled in Setup refuses even a correct token")

    routes.setup_profile_manager.snapshot = (
        lambda: profile_with(mobile_api_enabled=True)
    )

    response = client.post(
        "/api/mobile/push/register",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
        json={},
    )

    assert response.status_code == 400
    assert response.get_json()["error"] == "fcm_token is required."
    assert fake_store.push_token is None

    print("✓ A missing fcm_token is rejected with a clear error")

    response = client.post(
        "/api/mobile/push/register",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
        json={"fcm_token": "  "},
    )

    assert response.status_code == 400
    assert fake_store.push_token is None

    print("✓ A blank fcm_token is rejected the same way")

    response = client.post(
        "/api/mobile/push/register",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
        json={"fcm_token": "a-real-fcm-registration-token-value"},
    )

    assert response.status_code == 200
    assert response.get_json() == {"registered": True}
    assert fake_store.push_token == (
        "a-real-fcm-registration-token-value"
    )
    assert response.headers["Cache-Control"] == "no-store, max-age=0"

    print(
        "✓ A valid call with the right token stores the FCM "
        "registration token"
    )

    from app.secure_settings import SecureSettingsError

    fake_store.raise_on_push_set = SecureSettingsError(
        "The mobile app push token is invalid."
    )

    response = client.post(
        "/api/mobile/push/register",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
        json={"fcm_token": "another-fcm-registration-token-value"},
    )

    assert response.status_code == 400
    assert response.get_json()["error"] == (
        "The mobile app push token is invalid."
    )

    print(
        "✓ A store-level validation failure surfaces as a 400, not "
        "a crash"
    )

finally:

    routes.setup_profile_manager.snapshot = original_snapshot
    routes.secure_settings_store = original_store

print()
print("✓ Mobile push registration route test passed")
