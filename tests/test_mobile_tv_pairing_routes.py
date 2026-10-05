from app.api import routes
from app.api.server import OrionAPIServer
from app.secure_settings import SecureSettingsStore
from app.televisions.base import (
    TelevisionConfigurationError,
    TelevisionPairingError,
)
from app.mobile_tls import allow_plain_mobile_for_tests

# The running app only answers the mobile API over its encrypted port.
# This test drives those routes through Flask's plain test client, so
# it uses the tests-only opt-in (see app/mobile_tls.py).
allow_plain_mobile_for_tests()


print("=" * 60)
print("MOBILE TV PAIRING ROUTE TEST")
print("=" * 60)
print()


TOKEN = "a-real-token-value-1234567890ab"


class FakeSecureSettingsStore:

    def __init__(self, token=TOKEN):

        self.token = token

    def get(self, key, default=None):

        if key == SecureSettingsStore.MOBILE_API_TOKEN:
            return self.token

        if key == SecureSettingsStore.MOBILE_API_CONNECTED:
            return "connected"

        return default

    def set(self, key, value):
        pass

    def delete(self, key):
        return False


class FakeTelevisionSecureSettings:

    def __init__(self):

        self.saved = {}

    def set(self, key, value):

        self.saved[key] = value


class FakeProfileManager:

    def __init__(self):

        self.profile = {
            "media": {
                "display": {
                    "television_adapter": "none",
                    "television_host": "",
                },
            }
        }
        self.saved = []

    def snapshot(self):
        import json

        return json.loads(json.dumps(self.profile))

    def save(self, profile, mark_complete=True):

        self.profile = profile
        self.saved.append(profile)

    def completed(self):
        return True


class FakeAndroidTVTelevision:

    adapter_id = "android_tv"
    PAIRING_REQUIRES_CODE = True
    SECURE_SETTINGS_KEY = SecureSettingsStore.ANDROID_TV_CLIENT_CREDENTIALS

    # Test-controlled behaviour, reset before each scenario.
    next_start_result = ("Living Room TV", "aa:bb:cc")
    next_start_error = None
    next_finish_result = '{"cert": "PEM", "key": "PEM"}'
    next_finish_error = None
    cancel_calls = []
    instances = []

    def __init__(self, host):
        self.host = self.validate_host(host)
        FakeAndroidTVTelevision.instances.append(self)

    @classmethod
    def validate_host(cls, value):
        host = str(value or "").strip()
        if not host:
            raise TelevisionConfigurationError(
                "Enter only the television's local IP address or host name."
            )
        return host

    def start_pairing(self):
        if FakeAndroidTVTelevision.next_start_error is not None:
            raise FakeAndroidTVTelevision.next_start_error
        return FakeAndroidTVTelevision.next_start_result

    def finish_pairing(self, code):
        if FakeAndroidTVTelevision.next_finish_error is not None:
            raise FakeAndroidTVTelevision.next_finish_error
        return FakeAndroidTVTelevision.next_finish_result

    def cancel_pairing(self):
        FakeAndroidTVTelevision.cancel_calls.append(self)


class FakeLGWebOSTelevision:

    adapter_id = "lg_webos"
    PAIRING_REQUIRES_CODE = False
    SECURE_SETTINGS_KEY = SecureSettingsStore.LG_WEBOS_CLIENT_KEY

    next_pair_result = "client-key-abc123"
    next_pair_error = None
    instances = []

    def __init__(self, host):
        self.host = self.validate_host(host)
        FakeLGWebOSTelevision.instances.append(self)

    @classmethod
    def validate_host(cls, value):
        host = str(value or "").strip()
        if not host:
            raise TelevisionConfigurationError(
                "Enter only the television's local IP address or host name."
            )
        return host

    def pair(self):
        if FakeLGWebOSTelevision.next_pair_error is not None:
            raise FakeLGWebOSTelevision.next_pair_error
        return FakeLGWebOSTelevision.next_pair_result


class FakeSamsungTizenTelevision:

    adapter_id = "samsung_tizen"
    PAIRING_REQUIRES_CODE = False
    SECURE_SETTINGS_KEY = SecureSettingsStore.SAMSUNG_TIZEN_TOKEN

    next_pair_result = "94447234"
    next_pair_error = None
    instances = []

    def __init__(self, host):
        self.host = self.validate_host(host)
        FakeSamsungTizenTelevision.instances.append(self)

    @classmethod
    def validate_host(cls, value):
        host = str(value or "").strip()
        if not host:
            raise TelevisionConfigurationError(
                "Enter only the television's local IP address or host name."
            )
        return host

    def pair(self):
        if FakeSamsungTizenTelevision.next_pair_error is not None:
            raise FakeSamsungTizenTelevision.next_pair_error
        return FakeSamsungTizenTelevision.next_pair_result


original_store = routes.secure_settings_store
original_snapshot = routes.setup_profile_manager.snapshot
original_save = routes.setup_profile_manager.save
original_completed = routes.setup_profile_manager.completed
original_android_tv = routes.AndroidTVTelevision
original_lg_webos = routes.LGWebOSTelevision
original_samsung_tizen = routes.SamsungTizenTelevision
original_television_secure_settings = routes.television_manager.secure_settings

routes.secure_settings_store = FakeSecureSettingsStore()
fake_profile_manager = FakeProfileManager()
routes.setup_profile_manager.snapshot = fake_profile_manager.snapshot
routes.setup_profile_manager.save = fake_profile_manager.save
routes.setup_profile_manager.completed = fake_profile_manager.completed
routes.AndroidTVTelevision = FakeAndroidTVTelevision
routes.LGWebOSTelevision = FakeLGWebOSTelevision
routes.SamsungTizenTelevision = FakeSamsungTizenTelevision
fake_television_secure_settings = FakeTelevisionSecureSettings()
routes.television_manager.secure_settings = fake_television_secure_settings

try:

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

    routes.setup_profile_manager.snapshot = lambda: {
        **fake_profile_manager.profile,
        "media": {
            **fake_profile_manager.profile["media"],
            "playback": profile_with(True)["media"]["playback"],
        },
    }

    server = OrionAPIServer()
    client = server.app.test_client()

    # --- start: auth gate (reuses _require_mobile_api_token, already
    # covered end to end in test_mobile_api_routes.py - just confirm
    # it's actually wired up here too) ---

    response = client.post("/api/mobile/tv-pairing/start", json={"tv_ip": "192.168.1.40"})
    assert response.status_code == 403

    print("✓ Starting TV pairing without a token is refused")

    headers = {"Authorization": f"Bearer {TOKEN}"}

    # --- start: invalid address ---

    response = client.post(
        "/api/mobile/tv-pairing/start", json={"tv_ip": ""}, headers=headers
    )
    assert response.status_code == 400
    assert response.get_json()["error_code"] == "invalid_address"

    print("✓ An empty/invalid TV address is refused with error_code invalid_address")

    # --- start: TV unreachable ---

    FakeAndroidTVTelevision.next_start_error = TelevisionPairingError(
        "Could not reach the Android TV to start pairing."
    )
    response = client.post(
        "/api/mobile/tv-pairing/start",
        json={"tv_ip": "192.168.1.40"},
        headers=headers,
    )
    assert response.status_code == 502
    assert response.get_json()["error_code"] == "unreachable"
    FakeAndroidTVTelevision.next_start_error = None

    print("✓ An unreachable TV is refused with error_code unreachable")

    # --- start: success ---

    response = client.post(
        "/api/mobile/tv-pairing/start",
        json={"tv_ip": "192.168.1.40"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.get_json() == {
        "requires_code": True,
        "tv_name": "Living Room TV",
    }

    print("✓ Starting pairing against a reachable TV returns its name")

    # --- complete: wrong PIN ---

    FakeAndroidTVTelevision.next_finish_error = TelevisionPairingError(
        "That pairing code was not accepted."
    )
    response = client.post(
        "/api/mobile/tv-pairing/complete", json={"pin": "000000"}, headers=headers
    )
    assert response.status_code == 502
    assert response.get_json()["error_code"] == "invalid_pin"
    FakeAndroidTVTelevision.next_finish_error = None

    print("✓ A wrong PIN is refused with error_code invalid_pin, distinct from other failures")

    # --- complete: nothing pending (the wrong-PIN attempt above consumed it) ---

    response = client.post(
        "/api/mobile/tv-pairing/complete", json={"pin": "123456"}, headers=headers
    )
    assert response.status_code == 409
    assert response.get_json()["error_code"] == "not_started"

    print("✓ Completing with nothing pending is refused with error_code not_started")

    # --- start again, then complete successfully ---

    response = client.post(
        "/api/mobile/tv-pairing/start",
        json={"tv_ip": "192.168.1.40"},
        headers=headers,
    )
    assert response.status_code == 200

    response = client.post(
        "/api/mobile/tv-pairing/complete", json={"pin": "123456"}, headers=headers
    )
    assert response.status_code == 200
    assert response.get_json() == {"paired": True, "tv_ip": "192.168.1.40"}

    assert (
        fake_television_secure_settings.saved[
            FakeAndroidTVTelevision.SECURE_SETTINGS_KEY
        ]
        == '{"cert": "PEM", "key": "PEM"}'
    )
    saved_profile = fake_profile_manager.saved[-1]
    assert saved_profile["media"]["display"]["television_adapter"] == "android_tv"
    assert saved_profile["media"]["display"]["television_host"] == "192.168.1.40"

    print(
        "✓ Completing successfully stores the credentials via "
        "TelevisionManager's own store and saves the TV into the profile"
    )

    # --- starting again while one is already pending cancels the old one ---

    response = client.post(
        "/api/mobile/tv-pairing/start",
        json={"tv_ip": "192.168.1.40"},
        headers=headers,
    )
    assert response.status_code == 200
    first_adapter = FakeAndroidTVTelevision.instances[-1]

    response = client.post(
        "/api/mobile/tv-pairing/start",
        json={"tv_ip": "192.168.1.41"},
        headers=headers,
    )
    assert response.status_code == 200
    assert first_adapter in FakeAndroidTVTelevision.cancel_calls

    print(
        "✓ Starting a new pairing while one is pending cancels the "
        "previous attempt instead of leaving it dangling"
    )

    # --- unsupported tv_type ---

    response = client.post(
        "/api/mobile/tv-pairing/start",
        json={"tv_ip": "192.168.1.40", "tv_type": "roku"},
        headers=headers,
    )
    assert response.status_code == 400
    assert response.get_json()["error_code"] == "unsupported_tv_type"

    print(
        "✓ A tv_type the mobile relay doesn't offer (e.g. Roku, desktop "
        "Setup-only for now) is refused with error_code unsupported_tv_type"
    )

    # --- LG webOS: one blocking call, no /complete step ---

    response = client.post(
        "/api/mobile/tv-pairing/start",
        json={"tv_ip": "192.168.1.50", "tv_type": "lg_webos"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.get_json() == {
        "requires_code": False,
        "paired": True,
        "tv_ip": "192.168.1.50",
    }
    assert (
        fake_television_secure_settings.saved[
            FakeLGWebOSTelevision.SECURE_SETTINGS_KEY
        ]
        == "client-key-abc123"
    )
    saved_profile = fake_profile_manager.saved[-1]
    assert saved_profile["media"]["display"]["television_adapter"] == "lg_webos"
    assert saved_profile["media"]["display"]["television_host"] == "192.168.1.50"

    print(
        "✓ LG webOS pairing completes in a single /start call - no typed "
        "code, requires_code reports false, and the TV is saved into the "
        "profile immediately"
    )

    # --- LG webOS: declined on the TV itself ---

    FakeLGWebOSTelevision.next_pair_error = TelevisionPairingError(
        "The LG television did not approve StreamGaffer's read-only monitor."
    )
    response = client.post(
        "/api/mobile/tv-pairing/start",
        json={"tv_ip": "192.168.1.50", "tv_type": "lg_webos"},
        headers=headers,
    )
    assert response.status_code == 502
    assert response.get_json()["error_code"] == "declined"
    FakeLGWebOSTelevision.next_pair_error = None

    print(
        "✓ Declining the LG pairing prompt on the TV is refused with "
        "error_code declined, distinct from unreachable"
    )

    # --- Samsung Tizen: same one-call shape, its own token format ---

    response = client.post(
        "/api/mobile/tv-pairing/start",
        json={"tv_ip": "192.168.1.60", "tv_type": "samsung_tizen"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.get_json() == {
        "requires_code": False,
        "paired": True,
        "tv_ip": "192.168.1.60",
    }
    assert (
        fake_television_secure_settings.saved[
            FakeSamsungTizenTelevision.SECURE_SETTINGS_KEY
        ]
        == "94447234"
    )
    saved_profile = fake_profile_manager.saved[-1]
    assert (
        saved_profile["media"]["display"]["television_adapter"]
        == "samsung_tizen"
    )
    assert saved_profile["media"]["display"]["television_host"] == "192.168.1.60"

    print(
        "✓ Samsung Tizen pairing follows the same one-call shape as LG, "
        "confirmed live (24 September 2026) as a real on-screen Allow/Deny "
        "prompt with an 8-digit token, not a typed code"
    )

    # --- Samsung Tizen: TV unreachable ---

    FakeSamsungTizenTelevision.next_pair_error = TelevisionPairingError(
        "The Samsung television did not answer StreamGaffer's read-only "
        "connection."
    )
    response = client.post(
        "/api/mobile/tv-pairing/start",
        json={"tv_ip": "192.168.1.60", "tv_type": "samsung_tizen"},
        headers=headers,
    )
    assert response.status_code == 502
    assert response.get_json()["error_code"] == "unreachable"
    FakeSamsungTizenTelevision.next_pair_error = None

    print(
        "✓ An unreachable Samsung TV is refused with error_code "
        "unreachable, the same stable code Android TV and LG both use"
    )

    # --- tv_type omitted still defaults to Android TV, unchanged ---

    response = client.post(
        "/api/mobile/tv-pairing/start",
        json={"tv_ip": "192.168.1.40"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.get_json()["requires_code"] is True

    print(
        "✓ Omitting tv_type still defaults to Android TV's existing "
        "two-step flow, so the already-built Android app keeps working "
        "unchanged"
    )

finally:

    routes.secure_settings_store = original_store
    routes.setup_profile_manager.snapshot = original_snapshot
    routes.setup_profile_manager.save = original_save
    routes.setup_profile_manager.completed = original_completed
    routes.AndroidTVTelevision = original_android_tv
    routes.LGWebOSTelevision = original_lg_webos
    routes.SamsungTizenTelevision = original_samsung_tizen
    routes.television_manager.secure_settings = original_television_secure_settings
    routes._mobile_tv_pairing_adapter = None

print()
print("✓ Mobile TV pairing route test passed")
