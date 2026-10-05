from app.api import routes
from app.api.server import OrionAPIServer
from app.receivers.base import ReceiverUnavailableError
from app.receivers.models import ReceiverCapabilities, ReceiverStatus
from app.secure_settings import SecureSettingsStore
from app.mobile_tls import allow_plain_mobile_for_tests

# The running app only answers the mobile API over its encrypted port.
# This test drives those routes through Flask's plain test client, so
# it uses the tests-only opt-in (see app/mobile_tls.py).
allow_plain_mobile_for_tests()


print("=" * 60)
print("MOBILE RECEIVER STATUS ROUTE TEST")
print("=" * 60)
print()


CAPABILITIES = ReceiverCapabilities(
    power=True,
    selected_input=True,
    volume=False,
    mute=True,
    sound_mode=True,
    signal_format=False,
    control=True,
)


class FakeAdapter:

    def __init__(self, raise_on_status=None):

        self.raise_on_status = raise_on_status
        self.status_calls = 0

    def status(self):

        self.status_calls += 1

        if self.raise_on_status:
            raise self.raise_on_status

        return ReceiverStatus(
            adapter="denon_marantz",
            name="Fake receiver",
            host="192.0.2.1",
            available=True,
            capabilities=CAPABILITIES,
            power="on",
            selected_input="AUX1",
            muted=False,
            volume_db=-30.0,
            sound_mode="DOLBY ATMOS",
        )


class FakeReceiverManager:

    def __init__(self, adapter=None):

        self.adapter = adapter

    def configured(self):

        return self.adapter


class FakeSecureSettingsStore:

    def __init__(self, token=None):

        self.token = token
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

        if key == SecureSettingsStore.MOBILE_API_CONNECTED:
            self.connected = True


def profile_with():

    return {
        "media": {
            "playback": {
                "player": "Stremio",
                "network_access_enabled": True,
                "mobile_api_enabled": True,
            },
            "audio": {"receiver_input": "AUX1"},
        }
    }


original_receiver_manager = routes.receiver_manager
original_snapshot = routes.setup_profile_manager.snapshot
original_store = routes.secure_settings_store

fake_store = FakeSecureSettingsStore(token="a-real-token-value-1234567890ab")
routes.secure_settings_store = fake_store
routes.setup_profile_manager.snapshot = profile_with

try:

    client = OrionAPIServer().app.test_client()
    AUTH = {"Authorization": "Bearer a-real-token-value-1234567890ab"}

    # --- Auth gating ---

    routes.receiver_manager = FakeReceiverManager(FakeAdapter())

    response = client.get("/api/mobile/receiver/status")

    assert response.status_code == 403

    print("✓ Missing bearer token is refused")

    # --- Nothing configured ---

    routes.receiver_manager = FakeReceiverManager(adapter=None)

    response = client.get(
        "/api/mobile/receiver/status", headers=AUTH
    )

    assert response.status_code == 200
    assert response.get_json() == {"configured": False}

    print(
        "✓ No configured receiver reports configured=false, not an "
        "error"
    )

    # --- Configured and reachable: this is read-only ---

    adapter = FakeAdapter()
    routes.receiver_manager = FakeReceiverManager(adapter)

    response = client.get(
        "/api/mobile/receiver/status", headers=AUTH
    )

    assert response.status_code == 200
    body = response.get_json()
    assert body == {
        "configured": True,
        "available": True,
        "power": "on",
        "muted": False,
        "volume_db": -30.0,
        "volume_max_db": None,
        "selected_input": "AUX1",
        "sound_mode": "DOLBY ATMOS",
        "capabilities": CAPABILITIES.as_dict(),
    }
    assert "host" not in body
    assert "adapter" not in body
    assert "name" not in body

    # A second read must not have caused a second real query beyond
    # what a real request naturally makes - and, crucially, this must
    # never call any control method (set_power/select_input/set_muted
    # don't even exist on the fake, so it would raise if called).
    assert adapter.status_calls == 1

    print(
        "✓ A configured, reachable receiver reports full state without "
        "sending any command"
    )

    # --- Configured but unreachable ---

    adapter = FakeAdapter(
        raise_on_status=ReceiverUnavailableError(
            "The receiver returned no readable status."
        )
    )
    routes.receiver_manager = FakeReceiverManager(adapter)

    response = client.get(
        "/api/mobile/receiver/status", headers=AUTH
    )

    assert response.status_code == 200
    body = response.get_json()
    assert body["configured"] is True
    assert body["available"] is False
    assert "no readable status" in body["error"]

    print(
        "✓ An unreachable receiver still reports 200 with "
        "available=false, not a 400 - this is a status read, not an "
        "action"
    )

finally:

    routes.receiver_manager = original_receiver_manager
    routes.setup_profile_manager.snapshot = original_snapshot
    routes.secure_settings_store = original_store

print()
print("✓ Mobile receiver status route test passed")
