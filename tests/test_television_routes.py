from app.api import routes
from app.api.server import OrionAPIServer


print("=" * 60)
print("READ-ONLY TELEVISION ROUTE TEST")
print("=" * 60)
print()


class FakeTelevisionManager:

    def __init__(self):
        self.pair_calls = 0

    def pair(self):
        self.pair_calls += 1
        return True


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

print()
print("✓ Read-only television route test passed")

