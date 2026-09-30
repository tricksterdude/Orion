from app.televisions import manager as manager_module
from app.televisions.base import TelevisionPairingError
from app.televisions.manager import TelevisionManager


print("=" * 60)
print("TELEVISION PAIRING ACCESS TOKEN TEST")
print("=" * 60)
print()


class FakeConfiguration:

    def read(self, key):
        assert key == "media"
        return {
            "display": {
                # Must be a real key in TelevisionManager.ADAPTERS -
                # validate_configuration() checks against that class
                # attribute directly, not against adapter_factories.
                "television_adapter": "android_tv",
                "television_host": "192.168.1.50",
            }
        }


class FakeSecureSettings:

    def __init__(self):
        self.values = {}

    def set(self, key, value):
        self.values[key] = value

    def get(self, key):
        return self.values[key]

    def configured(self, key):
        return key in self.values


class FakeAdapter:

    adapter_name = "Fake"
    adapter_id = "fake"
    PAIRING_REQUIRES_CODE = True
    SECURE_SETTINGS_KEY = "FAKE_CLIENT_KEY"

    def __init__(self, host):
        self.host = host
        self.reject_code = False
        self.cancel_calls = 0

    @classmethod
    def validate_host(cls, host):
        return host

    def start_pairing(self):
        return "Fake TV", "aa:bb:cc:dd:ee:ff"

    def finish_pairing(self, code):
        if self.reject_code:
            raise TelevisionPairingError("That pairing code was not accepted.")
        return "fake-credentials"

    def cancel_pairing(self):
        self.cancel_calls += 1


fake_adapter = FakeAdapter("192.168.1.50")
fake_clock = [1000.0]

# time.monotonic() is a single process-wide object - patching it without
# restoring it would leak into every test file that runs after this one
# in the same process (confirmed the hard way: it broke an unrelated
# CI test's timing logic further down the regression run).
original_monotonic = manager_module.time.monotonic
manager_module.time.monotonic = lambda: fake_clock[0]

try:
    manager = TelevisionManager(
        configuration=FakeConfiguration(),
        secure_settings=FakeSecureSettings(),
        adapter_factories={"android_tv": lambda host: fake_adapter},
    )

    assert manager.access_token() is None
    assert manager.access_token_seconds_remaining() == 0
    assert manager.verify_access_token("anything") is False

    print("✓ No access token exists before pairing is ever started")

    name, _mac = manager.start_pairing()
    assert name == "Fake TV"
    token = manager.access_token()
    assert token is not None
    assert len(token) > 20
    assert manager.access_token_seconds_remaining() == (
        TelevisionManager.PAIRING_ACCESS_WINDOW_SECONDS
    )
    assert manager.pairing_tv_name() == "Fake TV"

    print("✓ Starting pairing generates a real access token and remembers the TV's name")

    assert manager.verify_access_token(token) is True
    assert manager.verify_access_token("wrong-token") is False
    assert manager.verify_access_token("") is False

    print("✓ Only the exact current token verifies")

    fake_clock[0] += 60
    assert manager.access_token_seconds_remaining() == (
        TelevisionManager.PAIRING_ACCESS_WINDOW_SECONDS - 60
    )
    assert manager.verify_access_token(token) is True

    print("✓ The token stays valid and its remaining time counts down correctly")

    fake_clock[0] += TelevisionManager.PAIRING_ACCESS_WINDOW_SECONDS
    assert manager.access_token() is None
    assert manager.access_token_seconds_remaining() == 0
    assert manager.verify_access_token(token) is False

    print("✓ The token stops working once its 5-minute window has passed")

    fake_clock[0] = 1000.0
    manager.start_pairing()
    token = manager.access_token()
    assert token is not None

    manager.finish_pairing("7CB34E")
    assert manager.access_token() is None
    assert manager.verify_access_token(token) is False

    print("✓ A successful pairing invalidates the access token immediately")

    fake_clock[0] = 1000.0
    manager.start_pairing()
    token = manager.access_token()
    fake_adapter.reject_code = True

    try:
        manager.finish_pairing("000000")
        raise AssertionError("expected TelevisionPairingError")
    except TelevisionPairingError:
        pass

    assert manager.access_token() is None
    assert manager.verify_access_token(token) is False

    print(
        "✓ A rejected code invalidates the access token too, not just a "
        "successful one - the second-device link cannot be reused to guess "
        "again after a wrong code"
    )

    fake_adapter.reject_code = False
    fake_clock[0] = 1000.0
    manager.start_pairing()
    first_token = manager.access_token()

    manager.start_pairing()
    second_token = manager.access_token()

    assert first_token != second_token
    assert manager.verify_access_token(first_token) is False
    assert manager.verify_access_token(second_token) is True

    print("✓ Starting pairing again replaces the old token, invalidating any earlier link")

    fake_clock[0] = 1000.0
    manager.start_pairing()
    token = manager.access_token()
    manager.cancel_pairing()
    assert manager.access_token() is None
    assert manager.verify_access_token(token) is False

    print("✓ Explicitly cancelling pairing also invalidates the access token")
finally:
    manager_module.time.monotonic = original_monotonic

print()
print("✓ Television pairing access token test passed")
