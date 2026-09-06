from pathlib import Path
from tempfile import TemporaryDirectory

from app.receivers.base import ReceiverControlError
from app.receivers.coordinator import ReceiverCoordinator
from app.receivers.models import (
    ReceiverCapabilities,
    ReceiverStatus,
)


print("=" * 60)
print("AV RECEIVER COORDINATOR TEST")
print("=" * 60)
print()


class FakeConfiguration:

    def __init__(self, mode="automatic"):

        self.mode = mode

    def read(self, kind):

        assert kind == "media"

        return {
            "audio": {
                "receiver_adapter": "denon_marantz",
                "receiver_host": "192.168.1.50",
                "receiver_control": self.mode,
                "receiver_power_control": True,
                "receiver_input_control": True,
                "receiver_input": "AUX1",
                "receiver_unmute_control": True,
            }
        }


class FakeAdapter:

    def __init__(self):

        self.power = "standby"
        self.selected_input = "TV"
        self.muted = True
        self.actions = []
        self.fail_input = False
        self.supports_input = True

    def status(self):

        return ReceiverStatus(
            adapter="denon_marantz",
            name="Fake Denon",
            host="192.168.1.50",
            available=True,
            capabilities=ReceiverCapabilities(
                power=True,
                selected_input=self.supports_input,
                mute=True,
                control=True,
            ),
            power=self.power,
            selected_input=self.selected_input,
            muted=self.muted,
        )

    def set_power(self, enabled):

        self.actions.append(("power", bool(enabled)))
        self.power = "on" if enabled else "standby"
        return True

    def select_input(self, source):

        self.actions.append(("input", source))

        if self.fail_input:

            raise ReceiverControlError("Input failed")

        self.selected_input = source
        return True

    def set_muted(self, muted):

        self.actions.append(("mute", bool(muted)))
        self.muted = bool(muted)
        return True


class FakeManager:

    def __init__(self, adapter):

        self.receiver = adapter

    def configured(self):

        return self.receiver

    def adapter(self, adapter_id, host):

        assert adapter_id == "denon_marantz"
        assert host == "192.168.1.50"
        return self.receiver


with TemporaryDirectory() as directory:

    checkpoint = Path(directory) / "receiver.json"
    adapter = FakeAdapter()
    coordinator = ReceiverCoordinator(
        configuration=FakeConfiguration(),
        manager=FakeManager(adapter),
        checkpoint_path=checkpoint,
        sleeper=lambda seconds: None,
    )

    prepared = coordinator.begin()

    assert prepared["status"] == "prepared"
    assert prepared["actions"] == [
        "power",
        "input",
        "unmute",
    ]
    assert adapter.power == "on"
    assert adapter.selected_input == "AUX1"
    assert adapter.muted is False
    assert checkpoint.is_file()

    resumed = ReceiverCoordinator(
        configuration=FakeConfiguration(),
        manager=FakeManager(adapter),
        checkpoint_path=checkpoint,
        sleeper=lambda seconds: None,
    ).begin()

    assert resumed["status"] == "prepared"
    assert resumed["actions"] == [
        "power",
        "input",
        "unmute",
    ]

    assert coordinator.restore() is True
    assert adapter.power == "on"
    assert adapter.selected_input == "TV"
    assert adapter.muted is True
    assert adapter.actions == [
        ("power", True),
        ("input", "AUX1"),
        ("mute", False),
        ("input", "TV"),
        ("mute", True),
    ]
    assert not checkpoint.exists()

    print("✓ Receiver prepared and reversible input/mute state restored")
    print("✓ Prepared state is shared safely with the playback runtime")
    print("✓ Receiver remains powered on for the next title")

    adapter.power = "on"
    adapter.selected_input = "TV"
    adapter.muted = False
    adapter.actions.clear()

    prepared = coordinator.begin()

    assert prepared["actions"] == ["input"]
    adapter.selected_input = "GAME"

    assert coordinator.restore() is True
    assert adapter.selected_input == "GAME"
    assert adapter.actions == [("input", "AUX1")]

    print("✓ Manual receiver changes are never overwritten on restoration")

    adapter.power = "standby"
    adapter.selected_input = "TV"
    adapter.muted = True
    adapter.actions.clear()
    adapter.fail_input = True

    failed = coordinator.begin()

    assert failed["status"] == "failed"
    assert failed["restored"] is True
    assert adapter.power == "on"
    assert not checkpoint.exists()

    print("✓ Partial preparation failures roll back safely")

    adapter.fail_input = False
    observed = ReceiverCoordinator(
        configuration=FakeConfiguration(mode="observe"),
        manager=FakeManager(adapter),
        checkpoint_path=checkpoint,
    ).begin()

    assert observed["status"] == "observe"
    assert observed["changed"] is False

    print("✓ Read-only observation remains the default mode")

    adapter.supports_input = False
    unsupported = coordinator.begin()

    assert unsupported["status"] == "failed"
    assert "does not support input" in unsupported["message"]
    assert not checkpoint.exists()

    adapter.supports_input = True

    print("✓ Unsupported receiver actions fail before any change")

    checkpoint.write_text("not json", encoding="utf-8")
    recovery = coordinator.recover_pending()

    assert recovery["status"] == "failed"
    assert checkpoint.is_file()

    print("✓ Invalid recovery data fails closed and is retained")

print()
print("✓ AV receiver coordinator test passed")
