import json

from app.api import routes
from app.api.server import OrionAPIServer
from app.push_notifications import PushNotifier
from app.secure_settings import SecureSettingsError, SecureSettingsStore
from app.mobile_tls import allow_plain_mobile_for_tests

# The running app only answers the mobile API over its encrypted port.
# This test drives those routes through Flask's plain test client, so
# it uses the tests-only opt-in (see app/mobile_tls.py).
allow_plain_mobile_for_tests()


print("=" * 60)
print("MOBILE PUSH REGISTRATION ROUTE TEST")
print("=" * 60)
print()


class FakeSecureSettingsStore:

    # A generic key/value double, the same shape
    # tests/test_mobile_settings_routes.py already uses - everything
    # but the mobile API auth token/connected-marker is just stored in
    # a plain dict, so this one double can stand in for both the
    # route's own secure_settings_store (the bearer-token check) and
    # push_notifier's injected secure_settings (the registered-device
    # list), the same way the real SecureSettingsStore is one object
    # used for both in production.

    def __init__(self, token=None):

        self.token = token
        self.connected = False
        self.values = {}
        self.raise_on_set = {}

    def get(self, key, default=None):

        if key == SecureSettingsStore.MOBILE_API_TOKEN:
            return self.token

        if key == SecureSettingsStore.MOBILE_API_CONNECTED:
            return "connected" if self.connected else None

        return self.values.get(key, default)

    def set(self, key, value):

        if key in self.raise_on_set:
            raise self.raise_on_set[key]

        if key == SecureSettingsStore.MOBILE_API_TOKEN:
            self.token = value

        if key == SecureSettingsStore.MOBILE_API_CONNECTED:
            self.connected = True

        self.values[key] = value

    def delete(self, key):

        return False


def registered_devices(store):

    stored = store.values.get(SecureSettingsStore.MOBILE_PUSH_DEVICES)
    return json.loads(stored) if stored else []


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
original_push_notifier = routes.push_notifier

fake_store = FakeSecureSettingsStore(token="a-real-token-value-1234567890ab")
routes.secure_settings_store = fake_store
routes.push_notifier = PushNotifier(secure_settings=fake_store)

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
    assert registered_devices(fake_store) == []

    print("✓ Wrong token is refused, no device is stored")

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
    assert registered_devices(fake_store) == []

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
    assert registered_devices(fake_store) == []

    print("✓ A missing fcm_token is rejected with a clear error")

    response = client.post(
        "/api/mobile/push/register",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
        json={"fcm_token": "  "},
    )

    assert response.status_code == 400
    assert registered_devices(fake_store) == []

    print("✓ A blank fcm_token is rejected the same way")

    # --- An old-style request (fcm_token only, the only shape the
    # already-shipped Android app ever sends) must keep working exactly
    # as it does today, and is stored as an Android device with no
    # device_id. ---

    response = client.post(
        "/api/mobile/push/register",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
        json={"fcm_token": "a-real-fcm-registration-token-value"},
    )

    assert response.status_code == 200
    assert response.get_json() == {"registered": True}
    assert response.headers["Cache-Control"] == "no-store, max-age=0"

    devices = registered_devices(fake_store)
    assert len(devices) == 1
    assert devices[0]["fcm_token"] == "a-real-fcm-registration-token-value"
    assert devices[0]["platform"] == "android"
    assert devices[0]["device_id"] is None

    print(
        "✓ An old-style request with only fcm_token still works, and is "
        "stored as an Android device"
    )

    # --- A new-style request with platform + device_id is stored as a
    # second, separate device. ---

    response = client.post(
        "/api/mobile/push/register",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
        json={
            "fcm_token": "an-iphone-fcm-token",
            "platform": "ios",
            "device_id": "iphone-15-pro-abc123",
        },
    )

    assert response.status_code == 200

    devices = registered_devices(fake_store)
    assert len(devices) == 2
    iphone = next(
        device
        for device in devices
        if device["device_id"] == "iphone-15-pro-abc123"
    )
    assert iphone["fcm_token"] == "an-iphone-fcm-token"
    assert iphone["platform"] == "ios"

    print(
        "✓ A new-style request with platform and device_id registers a "
        "second device alongside the Android one"
    )

    # --- Registering the same device_id again updates that device in
    # place rather than creating a duplicate. ---

    response = client.post(
        "/api/mobile/push/register",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
        json={
            "fcm_token": "a-rotated-iphone-fcm-token",
            "platform": "ios",
            "device_id": "iphone-15-pro-abc123",
        },
    )

    assert response.status_code == 200

    devices = registered_devices(fake_store)
    assert len(devices) == 2
    iphone = next(
        device
        for device in devices
        if device["device_id"] == "iphone-15-pro-abc123"
    )
    assert iphone["fcm_token"] == "a-rotated-iphone-fcm-token"

    print(
        "✓ Registering the same device_id again updates that device in "
        "place instead of duplicating it"
    )

    # --- Registering the same fcm_token again with no device_id (the
    # old-style Android shape) also updates in place. ---

    response = client.post(
        "/api/mobile/push/register",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
        json={"fcm_token": "a-real-fcm-registration-token-value"},
    )

    assert response.status_code == 200

    devices = registered_devices(fake_store)
    assert len(devices) == 2

    print(
        "✓ Registering the same fcm_token again with no device_id "
        "updates that entry in place too"
    )

    fake_store.raise_on_set[SecureSettingsStore.MOBILE_PUSH_DEVICES] = (
        SecureSettingsError(
            "The mobile app's registered devices are invalid."
        )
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
        "The mobile app's registered devices are invalid."
    )

    print(
        "✓ A store-level validation failure surfaces as a 400, not "
        "a crash"
    )

    del fake_store.raise_on_set[SecureSettingsStore.MOBILE_PUSH_DEVICES]

    # --- An install that only ever used the old single-token slot gets
    # migrated into the device list the first time it's touched, without
    # losing the original value. ---

    migrating_store = FakeSecureSettingsStore(
        token="a-real-token-value-1234567890ab"
    )
    migrating_store.values[SecureSettingsStore.MOBILE_PUSH_TOKEN] = (
        "a-pre-existing-android-token"
    )
    routes.push_notifier = PushNotifier(secure_settings=migrating_store)
    routes.secure_settings_store = migrating_store

    response = client.post(
        "/api/mobile/push/register",
        headers={
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        },
        json={
            "fcm_token": "a-second-phone-fcm-token",
            "platform": "ios",
            "device_id": "second-phone",
        },
    )

    assert response.status_code == 200

    devices = registered_devices(migrating_store)
    tokens = {device["fcm_token"] for device in devices}
    assert tokens == {
        "a-pre-existing-android-token",
        "a-second-phone-fcm-token",
    }
    # The legacy slot itself is left in place, not deleted.
    assert migrating_store.values[SecureSettingsStore.MOBILE_PUSH_TOKEN] == (
        "a-pre-existing-android-token"
    )

    print(
        "✓ An old single-token install is migrated into the device list "
        "the first time it's touched, without deleting the original "
        "value"
    )

finally:

    routes.setup_profile_manager.snapshot = original_snapshot
    routes.secure_settings_store = original_store
    routes.push_notifier = original_push_notifier

print()
print("✓ Mobile push registration route test passed")
