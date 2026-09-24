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

    def pairing_requires_code(self):
        return True

    def start_pairing(self):
        self.start_pairing_calls += 1
        return "Living Room TV", "aa:bb:cc:dd:ee:ff"

    def finish_pairing(self, code):
        self.finish_pairing_calls.append(code)
        if self.fail_finish:
            from app.televisions.base import TelevisionPairingError

            raise TelevisionPairingError("That pairing code was not accepted.")
        return True

    def cancel_pairing(self):
        self.cancel_pairing_calls += 1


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
finally:
    routes.television_manager = original

print()
print("✓ Read-only television route test passed")

