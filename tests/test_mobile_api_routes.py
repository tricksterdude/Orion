from app.api import routes
from app.api.server import OrionAPIServer
from app.secure_settings import SecureSettingsStore


print("=" * 60)
print("MOBILE API ROUTE TEST")
print("=" * 60)
print()


class FakeSecureSettingsStore:

    def __init__(self, token=None):

        self.token = token
        self.saved_tokens = []

    def get(self, key, default=None):

        if key == SecureSettingsStore.MOBILE_API_TOKEN:
            return self.token

        return default

    def set(self, key, value):

        if key == SecureSettingsStore.MOBILE_API_TOKEN:
            self.token = value
            self.saved_tokens.append(value)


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

    # --- /api/mobile/status: disabled cases ---

    routes.setup_profile_manager.snapshot = (
        lambda: profile_with(mobile_api_enabled=False)
    )

    response = client.get(
        "/api/mobile/status",
        headers={"Authorization": "Bearer a-real-token-value-1234567890ab"},
    )

    assert response.status_code == 403

    print("✓ Disabled in Setup refuses even a correct token")

    routes.setup_profile_manager.snapshot = (
        lambda: profile_with(
            mobile_api_enabled=True, network_access_enabled=False
        )
    )

    response = client.get(
        "/api/mobile/status",
        headers={"Authorization": "Bearer a-real-token-value-1234567890ab"},
    )

    assert response.status_code == 403

    print("✓ Enabled without network access still refuses")

    routes.setup_profile_manager.snapshot = (
        lambda: profile_with(mobile_api_enabled=True)
    )

    response = client.get("/api/mobile/status")

    assert response.status_code == 403

    print("✓ Missing Authorization header refused")

    response = client.get(
        "/api/mobile/status",
        headers={"Authorization": "Bearer wrong-token"},
    )

    assert response.status_code == 403

    print("✓ Wrong token refused")

    fake_store.token = None

    response = client.get(
        "/api/mobile/status",
        headers={"Authorization": "Bearer a-real-token-value-1234567890ab"},
    )

    assert response.status_code == 403

    print("✓ No token generated yet refuses everything, even a guess")

    fake_store.token = "a-real-token-value-1234567890ab"

    response = client.get(
        "/api/mobile/status",
        headers={"Authorization": "Bearer a-real-token-value-1234567890ab"},
    )

    assert response.status_code == 200
    body = response.get_json()
    assert body["app"] == "StreamGaffer"
    assert body["player"] == "Stremio"

    print("✓ Enabled, network access on, and the right token succeeds")

    # --- /operations/mobile-api/generate-token ---

    response = client.post("/operations/mobile-api/generate-token")

    assert response.status_code == 403

    print("✓ Generating a token without the settings token is refused")

    response = client.post(
        "/operations/mobile-api/generate-token",
        data={"token": routes.settings_management_token},
    )

    assert response.status_code == 302
    assert response.headers["Location"].startswith("/operations?")
    assert len(fake_store.saved_tokens) == 1
    new_token = fake_store.saved_tokens[0]
    assert new_token != "a-real-token-value-1234567890ab"
    assert len(new_token) >= 32

    print("✓ Generating a token with the right token stores a fresh one")

    response = client.get(
        "/api/mobile/status",
        headers={"Authorization": "Bearer a-real-token-value-1234567890ab"},
    )

    assert response.status_code == 403

    print("✓ The old token stops working the moment a new one is generated")

finally:

    routes.setup_profile_manager.snapshot = original_snapshot
    routes.secure_settings_store = original_store

print()
print("✓ Mobile API route test passed")
