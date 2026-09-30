from app.api import routes
from app.api.server import OrionAPIServer


print("=" * 60)
print("READ-ONLY TELEVISION ROUTE TEST")
print("=" * 60)
print()


class FakeAdapter:

    adapter_name = "Fake"


class FakeTelevisionManager:

    def __init__(self):
        self.pair_calls = 0

    def pairing_requires_code(self):
        return False

    def pair(self):
        self.pair_calls += 1
        return True

    def configured(self):
        return FakeAdapter()


original = routes.television_manager
fake = FakeTelevisionManager()

try:
    routes.television_manager = fake
    client = OrionAPIServer().app.test_client()

    denied = client.post(
        "/setup/television/pair",
        data={"token": "wrong"},
    )
    assert denied.status_code == 403
    assert fake.pair_calls == 0

    paired = client.post(
        "/setup/television/pair",
        data={"token": routes.settings_management_token},
    )
    assert paired.status_code == 302
    assert fake.pair_calls == 1
    assert "setup_status=updated" in paired.location

    print("✓ Television pairing requires Orion's protected form token")
finally:
    routes.television_manager = original


class FakeCodePairingTelevisionManager:

    TOKEN = "test-access-token-123"

    def __init__(self):
        self.start_pairing_calls = 0
        self.finish_pairing_calls = []
        self.cancel_pairing_calls = 0
        self.fail_finish = False
        self.pending = False
        self.token_active = False

    def pairing_requires_code(self):
        return True

    def start_pairing(self):
        self.start_pairing_calls += 1
        self.pending = True
        self.token_active = True
        return "Living Room TV", "aa:bb:cc:dd:ee:ff"

    def finish_pairing(self, code):
        self.finish_pairing_calls.append(code)
        self.pending = False
        self.token_active = False
        if self.fail_finish:
            from app.televisions.base import TelevisionPairingError

            raise TelevisionPairingError("That pairing code was not accepted.")
        return True

    def cancel_pairing(self):
        self.cancel_pairing_calls += 1
        self.pending = False
        self.token_active = False

    def pairing_pending(self):
        return self.pending

    def paired(self):
        return False

    def pairing_tv_name(self):
        return "Living Room TV" if self.pending else None

    def access_token(self):
        return self.TOKEN if self.token_active else None

    def access_token_seconds_remaining(self):
        return 300 if self.token_active else 0

    def verify_access_token(self, token):
        return bool(self.token_active) and token == self.TOKEN


original = routes.television_manager
original_local_network_address = routes.local_network_address
fake_code = FakeCodePairingTelevisionManager()

try:
    routes.television_manager = fake_code
    routes.local_network_address = lambda: "192.168.1.85"
    client = OrionAPIServer().app.test_client()

    started = client.post(
        "/setup/television/pair",
        data={"token": routes.settings_management_token},
    )
    assert started.status_code == 302
    assert fake_code.start_pairing_calls == 1
    assert "setup_status=pairing_code" in started.location

    denied_code = client.post(
        "/setup/television/pair/code",
        data={"token": "wrong", "code": "7CB34E"},
    )
    assert denied_code.status_code == 403
    assert fake_code.finish_pairing_calls == []

    finished = client.post(
        "/setup/television/pair/code",
        data={"token": routes.settings_management_token, "code": "7CB34E"},
    )
    assert finished.status_code == 302
    assert fake_code.finish_pairing_calls == ["7CB34E"]
    assert "setup_status=updated" in finished.location

    print("✓ A television needing a code gets a two-step pairing flow")

    fake_code.fail_finish = True
    failed = client.post(
        "/setup/television/pair/code",
        data={"token": routes.settings_management_token, "code": "000000"},
    )
    assert failed.status_code == 302
    assert "setup_status=failed" in failed.location
    assert fake_code.cancel_pairing_calls == 1

    print("✓ A rejected pairing code cancels the in-progress attempt")

    fake_code.cancel_pairing_calls = 0
    started_again = client.post(
        "/setup/television/pair",
        data={"token": routes.settings_management_token},
    )
    assert started_again.status_code == 302

    fresh_page = client.get("/setup")
    assert fresh_page.status_code == 200
    fresh_page_text = fresh_page.get_data(as_text=True)
    assert "television-pairing-code" in fresh_page_text

    print(
        "✓ A plain reload of Setup (no setup_status in the URL) still "
        "shows the pending code box while a pairing is genuinely still "
        "waiting - not just right after the one redirect that started "
        "it, so a link to this page opened later, or from a different "
        "device (e.g. a phone, while the television itself covers the "
        "screen this window is on), lands on the right box"
    )

    assert (
        f"/pair?token={FakeCodePairingTelevisionManager.TOKEN}"
        in fresh_page_text
    )

    print(
        "✓ Setup's own page shows the real, live pairing link (with its "
        "actual token) once a code-requiring pairing attempt is pending, "
        "not a placeholder address"
    )

    fake_code.cancel_pairing_calls = 0
    rejected_code = client.post(
        "/setup/television/pair/code",
        data={"token": routes.settings_management_token, "code": "000000"},
    )
    assert rejected_code.status_code == 302
    assert fake_code.pending is False

    idle_page = client.get("/setup")
    assert idle_page.status_code == 200
    assert 'id="television-pairing-code"' not in idle_page.get_data(
        as_text=True
    )

    print(
        "✓ Once a pairing attempt is no longer live (rejected, finished, "
        "or cancelled), a plain reload of Setup stops showing the code "
        "box too - it isn't stuck showing forever"
    )

finally:
    routes.television_manager = original
    routes.local_network_address = original_local_network_address


print("=" * 60)
print("MINIMAL /pair PAGE TEST")
print("=" * 60)
print()

original = routes.television_manager
fake_pair = FakeCodePairingTelevisionManager()

try:
    routes.television_manager = fake_pair
    client = OrionAPIServer().app.test_client()

    no_token = client.get("/pair")
    assert no_token.status_code == 200
    no_token_text = no_token.get_data(as_text=True)
    assert "This link has expired" in no_token_text
    assert "Living Room TV" not in no_token_text

    print(
        "✓ Opening /pair with no token (or before any pairing has ever "
        "started) shows only the expired state - no television name or "
        "pairing form"
    )

    wrong_token = client.get("/pair?token=not-the-real-token")
    assert wrong_token.status_code == 200
    assert "This link has expired" in wrong_token.get_data(as_text=True)

    print("✓ A wrong token also gets only the expired state")

    fake_pair.start_pairing()
    real_page = client.get(f"/pair?token={fake_pair.TOKEN}")
    assert real_page.status_code == 200
    real_page_text = real_page.get_data(as_text=True)
    assert "Living Room TV" in real_page_text
    assert 'name="code"' in real_page_text
    assert fake_pair.TOKEN in real_page_text

    print(
        "✓ A valid, live token shows the real code-entry page with the "
        "television's name"
    )

    denied_submit = client.post(
        "/pair/code",
        data={"token": "wrong", "code": "7CB34E"},
    )
    assert denied_submit.status_code == 200
    assert "This link has expired" in denied_submit.get_data(as_text=True)
    assert fake_pair.finish_pairing_calls == []

    print("✓ Submitting a code with a wrong token never reaches pairing at all")

    success = client.post(
        "/pair/code",
        data={"token": fake_pair.TOKEN, "code": "7CB34E"},
    )
    assert success.status_code == 200
    success_text = success.get_data(as_text=True)
    assert "Living Room TV paired" in success_text
    assert fake_pair.finish_pairing_calls == ["7CB34E"]

    print("✓ A correct code on the minimal page pairs the television and shows success")

    fake_pair.start_pairing()
    fake_pair.fail_finish = True
    rejected = client.post(
        "/pair/code",
        data={"token": fake_pair.TOKEN, "code": "000000"},
    )
    assert rejected.status_code == 200
    rejected_text = rejected.get_data(as_text=True)
    assert "wasn't accepted" in rejected_text
    assert "press \"Pair read-only monitor\" again" in rejected_text
    assert fake_pair.cancel_pairing_calls == 1

    stale_retry = client.get(f"/pair?token={fake_pair.TOKEN}")
    assert "This link has expired" in stale_retry.get_data(as_text=True)

    print(
        "✓ A wrong code on the minimal page ends that link outright - it "
        "cannot be reused to keep guessing, matching how a rejected code "
        "already cancels the whole attempt on Setup's own page"
    )
finally:
    routes.television_manager = original

print()
print("✓ Minimal /pair page test passed")


print("=" * 60)
print("/pair SUCCESS PAGE NEVER LEAKS THE MOBILE TOKEN TEST")
print("=" * 60)
print()

import copy

from app.secure_settings import SecureSettingsStore


class FakeMobileSecureSettingsStore:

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


original = routes.television_manager
original_snapshot = routes.setup_profile_manager.snapshot
original_store = routes.secure_settings_store
original_address = routes.local_network_address


def _profile_with(mobile_enabled, network_enabled=True):
    profile = copy.deepcopy(original_snapshot())
    profile["media"]["playback"]["mobile_api_enabled"] = mobile_enabled
    profile["media"]["playback"]["network_access_enabled"] = network_enabled
    return profile


# This page's own secret is a short-lived, single-purpose TV-pairing
# token - it must never also hand over the mobile app's own bearer
# token (a separate, longer-lived credential) to whoever holds the
# /pair link, regardless of the mobile API's own state. Flagged by a
# security review 2026-09-30; the offer that used to appear here was
# removed rather than made conditional, so there is no state in which
# a token or QR encoding one can appear on this page.

try:
    routes.local_network_address = lambda: "192.168.1.85"
    client = OrionAPIServer().app.test_client()

    for mobile_enabled, token, connected in (
        (True, None, False),
        (True, "a-real-token-value-1234567890ab", True),
        (False, None, False),
    ):
        fake_pair = FakeCodePairingTelevisionManager()
        routes.television_manager = fake_pair
        routes.setup_profile_manager.snapshot = (
            lambda mobile_enabled=mobile_enabled: _profile_with(
                mobile_enabled=mobile_enabled
            )
        )
        fake_store = FakeMobileSecureSettingsStore(
            token=token, connected=connected
        )
        routes.secure_settings_store = fake_store

        fake_pair.start_pairing()
        success = client.post(
            "/pair/code",
            data={"token": fake_pair.TOKEN, "code": "7CB34E"},
        )
        success_text = success.get_data(as_text=True)

        assert "Living Room TV paired" in success_text
        assert "data:image/png;base64" not in success_text
        assert "streamgaffer app" not in success_text.lower()
        if token:
            assert token not in success_text

    print(
        "✓ The /pair success page never shows the mobile app's QR code "
        "or bearer token, in any mobile-API state"
    )
finally:
    routes.television_manager = original
    routes.setup_profile_manager.snapshot = original_snapshot
    routes.secure_settings_store = original_store
    routes.local_network_address = original_address

print()
print("✓ /pair success page never leaks the mobile token test passed")

print()
print("✓ Read-only television route test passed")

