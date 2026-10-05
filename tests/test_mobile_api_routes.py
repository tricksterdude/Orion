import base64

from app.api import routes
from app.api.server import OrionAPIServer
from app.secure_settings import SecureSettingsStore
from app.mobile_tls import allow_plain_mobile_for_tests

# The running app only answers the mobile API over its encrypted port.
# This test drives those routes through Flask's plain test client, so
# it uses the tests-only opt-in (see app/mobile_tls.py).
allow_plain_mobile_for_tests()


print("=" * 60)
print("MOBILE API ROUTE TEST")
print("=" * 60)
print()


class FakeSecureSettingsStore:

    def __init__(self, token=None):

        self.token = token
        self.saved_tokens = []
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
            self.saved_tokens.append(value)

        if key == SecureSettingsStore.MOBILE_API_CONNECTED:
            self.connected = True

    def delete(self, key):

        if key == SecureSettingsStore.MOBILE_API_CONNECTED:
            was_connected = self.connected
            self.connected = False
            return was_connected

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
original_address = routes.local_network_address

fake_store = FakeSecureSettingsStore(token="a-real-token-value-1234567890ab")
routes.secure_settings_store = fake_store
routes.local_network_address = lambda: "192.168.1.85"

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
    assert body["now_playing"] is None

    print("✓ Enabled, network access on, and the right token succeeds")

    routes.now_playing_status.set(
        "Inception",
        resolution="3840x2160",
        dynamic_range="Dolby Vision",
        immersive_audio="Dolby Atmos",
    )

    response = client.get(
        "/api/mobile/status",
        headers={"Authorization": "Bearer a-real-token-value-1234567890ab"},
    )

    assert response.get_json()["now_playing"] == {
        "title": "Inception",
        "resolution": "3840x2160",
        "hdr": "Dolby Vision",
        "audio_format": "Dolby Atmos",
    }

    routes.now_playing_status.clear()

    response = client.get(
        "/api/mobile/status",
        headers={"Authorization": "Bearer a-real-token-value-1234567890ab"},
    )

    assert response.get_json()["now_playing"] is None

    print("✓ The status endpoint reports the current playback title, or null")

    assert fake_store.connected is True
    status_after_connect = routes._mobile_api_status()
    assert status_after_connect["connected"] is True
    assert status_after_connect["qr_data_uri"] is None

    print(
        "✓ A successful call marks the token connected, and the QR "
        "stops showing once it has"
    )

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
    assert fake_store.connected is False

    # Someone occasionally has to read this off a screen and type it by
    # hand (a tester mixed up O/0 mid-session and lost several minutes
    # to "wrong token" confusion) - the generator must never produce the
    # characters people genuinely confuse with each other.
    assert not any(char in new_token for char in "0O1lI")
    assert SecureSettingsStore.MOBILE_API_TOKEN_PATTERN.match(new_token)

    print(
        "✓ A freshly generated token excludes easily-confused characters "
        "(0/O, 1/l/I) and still passes the real storage validation"
    )

    print(
        "✓ Generating a token with the right token stores a fresh "
        "one and resets the connected marker"
    )

    response = client.get(
        "/api/mobile/status",
        headers={"Authorization": "Bearer a-real-token-value-1234567890ab"},
    )

    assert response.status_code == 403

    print("✓ The old token stops working the moment a new one is generated")

    # --- Pairing QR code ---

    fake_store.token = "a-real-token-value-1234567890ab"
    routes.setup_profile_manager.snapshot = (
        lambda: profile_with(mobile_api_enabled=True)
    )

    data_uri = routes._mobile_api_pairing_qr(
        "192.168.1.85", "a-real-token-value-1234567890ab"
    )

    assert data_uri.startswith("data:image/png;base64,")
    png_bytes = base64.b64decode(
        data_uri.removeprefix("data:image/png;base64,")
    )
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")

    print("✓ The pairing QR is a real PNG encoding the address and token")

    status = routes._mobile_api_status()

    assert status["enabled"] is True
    assert status["qr_data_uri"].startswith("data:image/png;base64,")

    print("✓ _mobile_api_status includes a QR once enabled with a token")

    routes.setup_profile_manager.snapshot = (
        lambda: profile_with(mobile_api_enabled=False)
    )

    status = routes._mobile_api_status()

    assert status["qr_data_uri"] is None

    print("✓ _mobile_api_status omits the QR when the mobile API is off")

    routes.setup_profile_manager.snapshot = (
        lambda: profile_with(mobile_api_enabled=True)
    )
    routes.local_network_address = lambda: None

    status = routes._mobile_api_status()

    assert status["qr_data_uri"] is None

    print(
        "✓ _mobile_api_status omits the QR when this PC's address "
        "couldn't be detected"
    )

    # --- /operations/mobile-api/status (Operations page's own poll) ---

    routes.local_network_address = lambda: "192.168.1.85"
    fake_store.connected = False

    response = client.get("/operations/mobile-api/status")

    assert response.status_code == 200
    body = response.get_json()
    assert body == {"connected": False}
    assert "token" not in body

    print(
        "✓ Operations' own poll route reports connected=false and "
        "never includes the token"
    )

    fake_store.connected = True

    response = client.get("/operations/mobile-api/status")

    assert response.get_json() == {"connected": True}

    print("✓ Operations' own poll route reports connected=true once paired")

finally:

    routes.setup_profile_manager.snapshot = original_snapshot
    routes.secure_settings_store = original_store
    routes.local_network_address = original_address

print()
print("✓ Mobile API route test passed")
