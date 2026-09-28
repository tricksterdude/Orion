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

    def __init__(self):
        self.start_pairing_calls = 0
        self.finish_pairing_calls = []
        self.cancel_pairing_calls = 0
        self.fail_finish = False
        self.pending = False

    def pairing_requires_code(self):
        return True

    def start_pairing(self):
        self.start_pairing_calls += 1
        self.pending = True
        return "Living Room TV", "aa:bb:cc:dd:ee:ff"

    def finish_pairing(self, code):
        self.finish_pairing_calls.append(code)
        self.pending = False
        if self.fail_finish:
            from app.televisions.base import TelevisionPairingError

            raise TelevisionPairingError("That pairing code was not accepted.")
        return True

    def cancel_pairing(self):
        self.cancel_pairing_calls += 1
        self.pending = False

    def pairing_pending(self):
        return self.pending

    def paired(self):
        return False


original = routes.television_manager
fake_code = FakeCodePairingTelevisionManager()

try:
    routes.television_manager = fake_code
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
    assert "television-pairing-code" in fresh_page.get_data(as_text=True)

    print(
        "✓ A plain reload of Setup (no setup_status in the URL) still "
        "shows the pending code box while a pairing is genuinely still "
        "waiting - not just right after the one redirect that started "
        "it, so a link to this page opened later, or from a different "
        "device (e.g. a phone, while the television itself covers the "
        "screen this window is on), lands on the right box"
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

print()
print("✓ Read-only television route test passed")

