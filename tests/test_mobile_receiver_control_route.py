from app.api import routes
from app.api.server import OrionAPIServer
from app.receivers.base import ReceiverControlError, ReceiverUnavailableError
from app.receivers.models import ReceiverCapabilities, ReceiverStatus
from app.secure_settings import SecureSettingsStore
from app.mobile_tls import allow_plain_mobile_for_tests

# The running app only answers the mobile API over its encrypted port.
# This test drives those routes through Flask's plain test client, so
# it uses the tests-only opt-in (see app/mobile_tls.py).
allow_plain_mobile_for_tests()


print("=" * 60)
print("MOBILE RECEIVER CONTROL ROUTE TEST")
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

    def __init__(self):

        self.calls = []
        self.power_state = "standby"
        self.muted_state = False
        self.volume_state = None
        self.selected_input_state = "GAME"
        self.raise_on_next = None

    def set_power(self, enabled):

        self.calls.append(("set_power", enabled))
        if self.raise_on_next:
            raise self.raise_on_next
        self.power_state = "on" if enabled else "standby"

    def set_muted(self, muted):

        self.calls.append(("set_muted", muted))
        if self.raise_on_next:
            raise self.raise_on_next
        self.muted_state = muted

    def select_input(self, source):

        self.calls.append(("select_input", source))
        if self.raise_on_next:
            raise self.raise_on_next
        self.selected_input_state = source

    def set_volume(self, level_db):

        self.calls.append(("set_volume", level_db))
        if self.raise_on_next:
            raise self.raise_on_next
        self.volume_state = level_db

    def status(self):

        return ReceiverStatus(
            adapter="denon_marantz",
            name="Fake receiver",
            host="192.0.2.1",
            available=True,
            capabilities=CAPABILITIES,
            power=self.power_state,
            selected_input=self.selected_input_state,
            muted=self.muted_state,
            volume_db=self.volume_state,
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


def profile_with(receiver_input=""):

    return {
        "media": {
            "playback": {
                "player": "Stremio",
                "network_access_enabled": True,
                "mobile_api_enabled": True,
            },
            "audio": {
                "receiver_input": receiver_input,
            },
        }
    }


original_receiver_manager = routes.receiver_manager
original_snapshot = routes.setup_profile_manager.snapshot
original_store = routes.secure_settings_store

fake_store = FakeSecureSettingsStore(token="a-real-token-value-1234567890ab")
routes.secure_settings_store = fake_store
routes.setup_profile_manager.snapshot = (
    lambda: profile_with(receiver_input="AUX1")
)

try:

    client = OrionAPIServer().app.test_client()
    AUTH = {"Authorization": "Bearer a-real-token-value-1234567890ab"}

    # --- Auth gating ---

    routes.receiver_manager = FakeReceiverManager(FakeAdapter())

    response = client.post(
        "/api/mobile/receiver/control",
        json={"action": "power", "value": True},
    )

    assert response.status_code == 403
    assert routes.receiver_manager.adapter.calls == []

    print("✓ Missing bearer token is refused before any receiver call")

    # --- Invalid action ---

    response = client.post(
        "/api/mobile/receiver/control",
        headers=AUTH,
        json={"action": "eq", "value": 5},
    )

    assert response.status_code == 400
    assert "power, mute, input, volume" in response.get_json()["error"]

    print("✓ An unrecognised action is rejected with a clear error")

    # --- No receiver configured ---

    routes.receiver_manager = FakeReceiverManager(adapter=None)

    response = client.post(
        "/api/mobile/receiver/control",
        headers=AUTH,
        json={"action": "power", "value": True},
    )

    assert response.status_code == 400
    assert "No receiver is configured" in response.get_json()["error"]

    print("✓ No configured receiver is refused with a clear error")

    # --- Power on ---

    adapter = FakeAdapter()
    routes.receiver_manager = FakeReceiverManager(adapter)

    response = client.post(
        "/api/mobile/receiver/control",
        headers=AUTH,
        json={"action": "power", "value": True},
    )

    assert response.status_code == 200
    assert adapter.calls == [("set_power", True)]
    body = response.get_json()
    assert body["power"] == "on"
    assert body["muted"] is False
    assert body["selected_input"] == "GAME"
    assert body["sound_mode"] == "DOLBY ATMOS"
    assert body["capabilities"] == CAPABILITIES.as_dict()
    assert "host" not in body
    assert "adapter" not in body
    assert "name" not in body

    print(
        "✓ Power on calls the adapter and returns fresh, privacy-safe "
        "state"
    )

    # --- Power off is refused, not just omitted from the app's UI ---

    adapter = FakeAdapter()
    routes.receiver_manager = FakeReceiverManager(adapter)

    response = client.post(
        "/api/mobile/receiver/control",
        headers=AUTH,
        json={"action": "power", "value": False},
    )

    assert response.status_code == 400
    assert "not supported" in response.get_json()["error"]
    assert adapter.calls == []

    response = client.post(
        "/api/mobile/receiver/control",
        headers=AUTH,
        json={"action": "power"},
    )

    assert response.status_code == 400
    assert adapter.calls == []

    print(
        "✓ Powering off is refused server-side, since a TV wired "
        "through the receiver can be stranded with no way back"
    )

    # --- Mute off ---

    adapter = FakeAdapter()
    adapter.muted_state = True
    routes.receiver_manager = FakeReceiverManager(adapter)

    response = client.post(
        "/api/mobile/receiver/control",
        headers=AUTH,
        json={"action": "mute", "value": False},
    )

    assert response.status_code == 200
    assert adapter.calls == [("set_muted", False)]
    assert response.get_json()["muted"] is False

    print("✓ Mute off calls the adapter with the right value")

    # --- Volume ---

    adapter = FakeAdapter()
    routes.receiver_manager = FakeReceiverManager(adapter)

    response = client.post(
        "/api/mobile/receiver/control",
        headers=AUTH,
        json={"action": "volume", "value": -30.0},
    )

    assert response.status_code == 200
    assert adapter.calls == [("set_volume", -30.0)]
    assert response.get_json()["volume_db"] == -30.0

    print("✓ Volume calls the adapter with the requested level")

    # --- Input: switches to the configured cinema input, no value needed ---

    adapter = FakeAdapter()
    routes.receiver_manager = FakeReceiverManager(adapter)

    response = client.post(
        "/api/mobile/receiver/control",
        headers=AUTH,
        json={"action": "input"},
    )

    assert response.status_code == 200
    assert adapter.calls == [("select_input", "AUX1")]
    assert response.get_json()["selected_input"] == "AUX1"

    print(
        "✓ The input action switches to Setup's configured cinema "
        "input, with no value or picker needed"
    )

    # --- Input: nothing configured in Setup ---

    routes.setup_profile_manager.snapshot = (
        lambda: profile_with(receiver_input="")
    )
    adapter = FakeAdapter()
    routes.receiver_manager = FakeReceiverManager(adapter)

    response = client.post(
        "/api/mobile/receiver/control",
        headers=AUTH,
        json={"action": "input"},
    )

    assert response.status_code == 400
    assert "No cinema input is configured" in response.get_json()["error"]
    assert adapter.calls == []

    routes.setup_profile_manager.snapshot = (
        lambda: profile_with(receiver_input="AUX1")
    )

    print(
        "✓ Input is refused plainly when Setup has no cinema input "
        "configured, rather than guessing"
    )

    # --- Adapter refuses the action (e.g. unsupported by this brand) ---

    adapter = FakeAdapter()
    adapter.raise_on_next = ReceiverControlError(
        "This receiver adapter does not support mute control."
    )
    routes.receiver_manager = FakeReceiverManager(adapter)

    response = client.post(
        "/api/mobile/receiver/control",
        headers=AUTH,
        json={"action": "mute", "value": True},
    )

    assert response.status_code == 400
    assert "does not support mute control" in response.get_json()["error"]

    print(
        "✓ An action unsupported by this receiver surfaces as a 400, "
        "not a crash"
    )

    # --- Receiver unreachable ---

    adapter = FakeAdapter()
    adapter.raise_on_next = ReceiverUnavailableError(
        "The receiver returned no readable status."
    )
    routes.receiver_manager = FakeReceiverManager(adapter)

    response = client.post(
        "/api/mobile/receiver/control",
        headers=AUTH,
        json={"action": "power", "value": True},
    )

    assert response.status_code == 400
    assert "no readable status" in response.get_json()["error"]

    print("✓ An unreachable receiver surfaces as a 400, not a crash")

finally:

    routes.receiver_manager = original_receiver_manager
    routes.setup_profile_manager.snapshot = original_snapshot
    routes.secure_settings_store = original_store

print()
print("✓ Mobile receiver control route test passed")
