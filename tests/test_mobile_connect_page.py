import copy

from app.api import routes
from app.api.server import OrionAPIServer
from app.secure_settings import SecureSettingsStore


print("=" * 60)
print("MOBILE CONNECT INTERSTITIAL TEST")
print("=" * 60)
print()


class FakeSecureSettingsStore:

    def __init__(self, token=None, connected=False):

        self.token = token
        self.connected = connected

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

    def configured(self, key):

        return bool(self.get(key))


original_snapshot = routes.setup_profile_manager.snapshot
original_completed = routes.setup_profile_manager.completed
original_store = routes.secure_settings_store
original_address = routes.local_network_address


def profile_with(mobile_enabled, network_enabled=True):

    profile = copy.deepcopy(original_snapshot())
    profile["media"]["playback"]["mobile_api_enabled"] = mobile_enabled
    profile["media"]["playback"]["network_access_enabled"] = network_enabled

    return profile


routes.setup_profile_manager.completed = lambda: True
routes.local_network_address = lambda: "192.168.1.85"

try:

    client = OrionAPIServer().app.test_client()

    # --- Not enabled at all: straight to the normal homepage ---

    routes.setup_profile_manager.snapshot = (
        lambda: profile_with(mobile_enabled=False)
    )
    fake_store = FakeSecureSettingsStore()
    routes.secure_settings_store = fake_store

    response = client.get("/")
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "<title>StreamGaffer</title>" in page
    assert "Connect your phone" not in page

    print("✓ Mobile app off entirely skips straight to the homepage")

    # --- Enabled, not yet connected: the interstitial takes over "/" ---

    routes.setup_profile_manager.snapshot = (
        lambda: profile_with(mobile_enabled=True, network_enabled=True)
    )
    fake_store = FakeSecureSettingsStore()
    routes.secure_settings_store = fake_store

    response = client.get("/")
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "<title>Connect your phone · StreamGaffer</title>" in page
    assert "Scan this code with the StreamGaffer app" in page
    assert 'src="data:image/png;base64,' in page
    assert fake_store.token is not None and len(fake_store.token) >= 32

    print(
        "✓ Enabling the mobile app (with network access on) shows the "
        "QR interstitial and auto-provisions a token"
    )

    reused_token = fake_store.token
    client.get("/")
    assert fake_store.token == reused_token

    print("✓ An existing token is reused, not replaced, on later visits")

    # --- network access off: mobile app alone isn't enough ---

    routes.setup_profile_manager.snapshot = (
        lambda: profile_with(mobile_enabled=True, network_enabled=False)
    )

    response = client.get("/")
    page = response.get_data(as_text=True)

    assert "Connect your phone" not in page
    assert "<title>StreamGaffer</title>" in page

    print(
        "✓ Mobile app on but network access off still shows the normal "
        "homepage, matching the same gate the API itself uses"
    )

    # --- Address undetectable: no dead-end interstitial ---

    routes.setup_profile_manager.snapshot = (
        lambda: profile_with(mobile_enabled=True, network_enabled=True)
    )
    routes.local_network_address = lambda: None

    response = client.get("/")
    page = response.get_data(as_text=True)

    assert "Connect your phone" not in page
    assert "<title>StreamGaffer</title>" in page

    print(
        "✓ An undetectable address falls through to the homepage instead "
        "of a QR screen with nothing useful to show"
    )

    routes.local_network_address = lambda: "192.168.1.85"

    # --- Skip link bypasses the interstitial for this request ---

    fake_store = FakeSecureSettingsStore()
    routes.secure_settings_store = fake_store

    response = client.get("/?skip_mobile_connect=1")
    page = response.get_data(as_text=True)

    assert "Connect your phone" not in page
    assert "<title>StreamGaffer</title>" in page

    print("✓ The skip link's query flag opens the real homepage instead")

    # --- Once connected, the interstitial stops appearing on its own ---

    fake_store = FakeSecureSettingsStore(
        token="a-real-token-value-1234567890ab", connected=True
    )
    routes.secure_settings_store = fake_store

    response = client.get("/")
    page = response.get_data(as_text=True)

    assert "Connect your phone" not in page
    assert "<title>StreamGaffer</title>" in page

    print("✓ Once a phone has paired, '/' goes back to the homepage")

finally:

    routes.setup_profile_manager.snapshot = original_snapshot
    routes.setup_profile_manager.completed = original_completed
    routes.secure_settings_store = original_store
    routes.local_network_address = original_address

print()
print("✓ Mobile connect interstitial test passed")
