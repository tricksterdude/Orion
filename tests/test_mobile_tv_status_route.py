from app.api import routes
from app.api.server import OrionAPIServer
from app.secure_settings import SecureSettingsStore
from app.mobile_tls import allow_plain_mobile_for_tests

# The running app only answers the mobile API over its encrypted port.
# This test drives those routes through Flask's plain test client, so
# it uses the tests-only opt-in (see app/mobile_tls.py).
allow_plain_mobile_for_tests()


print("=" * 60)
print("MOBILE TV STATUS ROUTE TEST")
print("=" * 60)
print()


class FakeTelevisionManager:

    def __init__(self, result):

        self.result = result

    def observe(self):

        return self.result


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


original_television_manager = routes.television_manager
original_snapshot = routes.setup_profile_manager.snapshot
original_store = routes.secure_settings_store

fake_store = FakeSecureSettingsStore(token="a-real-token-value-1234567890ab")

routes.setup_profile_manager.snapshot = (
    lambda: profile_with(mobile_api_enabled=True)
)
routes.secure_settings_store = fake_store

try:

    client = OrionAPIServer().app.test_client()
    headers = {
        "Authorization": "Bearer a-real-token-value-1234567890ab"
    }

    no_token = client.get("/api/mobile/tv/status")

    assert no_token.status_code == 403

    print("✓ Missing bearer token is refused")

    routes.television_manager = FakeTelevisionManager(None)

    not_configured = client.get(
        "/api/mobile/tv/status", headers=headers
    ).get_json()

    assert not_configured == {"configured": False}

    print("✓ No television configured is reported plainly")

    routes.television_manager = FakeTelevisionManager(
        {"available": False, "error": "The television did not answer."}
    )

    unavailable = client.get(
        "/api/mobile/tv/status", headers=headers
    ).get_json()

    assert unavailable == {
        "configured": True,
        "available": False,
        "error": "The television did not answer.",
    }

    print(
        "✓ A configured but unreachable television is reported without "
        "a crash"
    )

    routes.television_manager = FakeTelevisionManager(
        {"available": True, "power": "Active"}
    )

    lg_on = client.get(
        "/api/mobile/tv/status", headers=headers
    ).get_json()

    assert lg_on == {
        "configured": True,
        "available": True,
        "power": "on",
        "model": None,
    }

    print(
        "✓ LG's real webOS power state (Active) normalises to \"on\", "
        "the same vocabulary the receiver route already uses"
    )

    routes.television_manager = FakeTelevisionManager(
        {"available": True, "power": "Suspend"}
    )

    lg_standby = client.get(
        "/api/mobile/tv/status", headers=headers
    ).get_json()

    assert lg_standby["power"] == "standby"

    print("✓ LG's Suspend state normalises to \"standby\"")

    routes.television_manager = FakeTelevisionManager(
        {"available": True, "power": "off"}
    )

    android_off = client.get(
        "/api/mobile/tv/status", headers=headers
    ).get_json()

    assert android_off["power"] == "standby"

    print(
        "✓ Android TV's plain \"off\" also normalises to \"standby\", "
        "no per-brand parsing needed on the phone"
    )

    routes.television_manager = FakeTelevisionManager(
        {"available": True, "power": None}
    )

    samsung_unknown = client.get(
        "/api/mobile/tv/status", headers=headers
    ).get_json()

    assert samsung_unknown["power"] is None
    assert samsung_unknown["model"] is None
    assert "picture_mode" not in samsung_unknown

    print(
        "✓ A television that doesn't report power (Samsung) reports "
        "power as null rather than guessing, and no other fields "
        "leak through"
    )

    routes.television_manager = FakeTelevisionManager(
        {
            "available": True,
            "power": "Active",
            "model": "OLED65C4PUA",
            "foreground_app": "Netflix",
            "picture_mode": "cinema",
        }
    )

    with_model = client.get(
        "/api/mobile/tv/status", headers=headers
    ).get_json()

    assert with_model == {
        "configured": True,
        "available": True,
        "power": "on",
        "model": "OLED65C4PUA",
    }

    print(
        "✓ A television that reports its model name has it passed "
        "through, for the phone's pairing screen - and still nothing "
        "else (foreground app, picture mode) leaks"
    )

    for blank in ("", "   ", None):
        routes.television_manager = FakeTelevisionManager(
            {"available": True, "power": "Active", "model": blank}
        )

        blank_model = client.get(
            "/api/mobile/tv/status", headers=headers
        ).get_json()

        assert blank_model["model"] is None

    print(
        "✓ A blank or missing model comes back as null, never an "
        "empty string for the phone to display"
    )

    routes.television_manager = FakeTelevisionManager(
        {"available": False, "error": "The television did not answer."}
    )

    still_unavailable = client.get(
        "/api/mobile/tv/status", headers=headers
    ).get_json()

    assert "model" not in still_unavailable

    print(
        "✓ An unreachable television still reports only the error, "
        "no model"
    )

finally:

    routes.television_manager = original_television_manager
    routes.setup_profile_manager.snapshot = original_snapshot
    routes.secure_settings_store = original_store

print()
print("✓ Mobile TV status route test passed")
