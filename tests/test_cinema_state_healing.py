import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from app.audio.spatial_control import SpatialAudioController
from app.cinema.state_monitor import CinemaStateMonitor
from app.display.mode import DisplayMode
from app.display.restore import DisplayRestore
from app.receivers.coordinator import ReceiverCoordinator
from app.receivers.models import ReceiverCapabilities, ReceiverStatus


print("=" * 60)
print("ORION BOUNDED CINEMA STATE SELF-HEALING TEST")
print("=" * 60)
print()


class FakeDisplay:

    def __init__(self, refresh=60):
        self.mode = DisplayMode(3840, 2160, refresh, 32)
        self.available = True

    def current_mode(self):
        if not self.available:
            raise RuntimeError("private display observer error")
        return self.mode


class FakeAudioOutput:

    def default_endpoint(self):
        return SimpleNamespace(
            name="DENON-AVR HDMI",
            active=True,
            form_factor="HDMI/display audio",
        )


class RecordingDisplayHealer:

    def __init__(self, display, status="corrected"):
        self.display = display
        self.status = status
        self.calls = 0

    def heal_active_target(self, target):
        self.calls += 1
        if self.status == "corrected":
            self.display.mode = DisplayMode(**target)
        return {
            "status": self.status,
            "attempted": self.status in {"corrected", "failed"},
            "message": "private-device-id 192.168.1.50 raw adapter error",
        }


class NoTelevisionManager:

    def observe(self):
        return None


def build_monitor(
    display,
    healer,
    clock=lambda: 0.0,
    threshold=3,
    attempts=2,
    cooldown=30,
):
    return CinemaStateMonitor(
        display=display,
        audio_output=FakeAudioOutput(),
        receiver_manager=SimpleNamespace(observe=lambda: None),
        television_manager=NoTelevisionManager(),
        healing_enabled=True,
        display_restore=healer,
        clock=clock,
        mismatch_observations=threshold,
        max_attempts=attempts,
        cooldown=cooldown,
    )


target_24 = DisplayMode(3840, 2160, 24, 32)
display = FakeDisplay()
healer = RecordingDisplayHealer(display)
monitor = build_monitor(display, healer)
monitor.begin(background=False)
monitor.update_intent(
    cinema={"switched": True, "target": target_24}
)

first = monitor.observe_once()
second = monitor.observe_once()
assert healer.calls == 0
assert first["components"]["display"]["healing"]["observations"] == 1
assert second["components"]["display"]["healing"]["observations"] == 2

third = monitor.observe_once()
assert healer.calls == 1
assert third["components"]["display"]["healing"]["status"] == "corrected"
assert monitor.observe_once()["status"] == "healthy"

print("✓ Three identical observations are required before one correction")


now = [0.0]
retry_display = FakeDisplay()
retry_healer = RecordingDisplayHealer(retry_display, status="failed")
retry_monitor = build_monitor(
    retry_display,
    retry_healer,
    clock=lambda: now[0],
    threshold=2,
    attempts=2,
    cooldown=10,
)
retry_monitor.begin(background=False)
retry_monitor.update_intent(
    cinema={"switched": True, "target": target_24}
)
retry_monitor.observe_once()
retry_monitor.observe_once()
assert retry_healer.calls == 1
retry_monitor.update_intent(
    cinema={"switched": True, "target": target_24},
    handover=True,
)

retry_monitor.observe_once()
cooldown_state = retry_monitor.observe_once()
assert retry_healer.calls == 1
assert cooldown_state["components"]["display"]["healing"]["attempts"] == 1
assert cooldown_state["components"]["display"]["healing"]["status"] == "cooldown"

now[0] = 10.0
limited = retry_monitor.observe_once()
assert retry_healer.calls == 2
assert limited["components"]["display"]["healing"]["status"] == "limited"
for _ in range(5):
    retry_monitor.observe_once()
assert retry_healer.calls == 2

print("✓ Retry limits and cooldowns are strict per session")


manual_display = FakeDisplay()
manual_healer = RecordingDisplayHealer(manual_display)
manual_monitor = build_monitor(
    manual_display,
    manual_healer,
    threshold=2,
)
manual_monitor.begin(background=False)
manual_monitor.update_intent(
    cinema={"switched": True, "target": target_24}
)
manual_display.mode = target_24
manual_monitor.observe_once()
manual_display.mode = DisplayMode(3840, 2160, 60, 32)
manual_monitor.observe_once()
manual_state = manual_monitor.observe_once()
assert manual_healer.calls == 0
assert manual_state["components"]["display"]["healing"]["status"] == "manual"

print("✓ Changes after a stable target are treated as authoritative manual choices")


handover_display = FakeDisplay()
handover_healer = RecordingDisplayHealer(handover_display)
handover_monitor = build_monitor(handover_display, handover_healer)
handover_monitor.begin(background=False)
handover_monitor.update_intent(
    cinema={"switched": True, "target": target_24}
)
handover_monitor.observe_once()
handover_monitor.observe_once()
handover_monitor.update_intent(
    cinema={"switched": True, "target": target_24},
    handover=True,
)
after_handover = handover_monitor.observe_once()
assert handover_healer.calls == 0
assert after_handover["components"]["display"]["healing"]["observations"] == 1

print("✓ Provider handovers reset debounce without resetting session limits")


failed_display = FakeDisplay()
failed_healer = RecordingDisplayHealer(failed_display)
failed_monitor = build_monitor(failed_display, failed_healer, threshold=1)
failed_monitor.begin(background=False)
failed_monitor.update_intent(
    cinema={"switched": True, "target": target_24}
)
failed_display.available = False
failed_state = failed_monitor.observe_once()
assert failed_healer.calls == 0
assert failed_state["status"] == "unavailable"
assert failed_state["components"]["display"]["healing"]["status"] == "observation_failed"

disabled_healer = RecordingDisplayHealer(FakeDisplay())
disabled_monitor = CinemaStateMonitor(
    display=disabled_healer.display,
    audio_output=FakeAudioOutput(),
    healing_enabled=False,
    display_restore=disabled_healer,
    television_manager=NoTelevisionManager(),
    mismatch_observations=1,
)
disabled_monitor.begin(background=False)
disabled_monitor.update_intent(
    cinema={"switched": True, "target": target_24}
)
disabled_state = disabled_monitor.observe_once()
assert disabled_healer.calls == 0
assert disabled_state["healing"]["enabled"] is False
assert "No changes were made" in disabled_state["summary"]

print("✓ Observation failures and disabled healing always fail closed")


class FakeDisplaySwitcher:

    def __init__(self, adapter, verified=True):
        self.adapter = adapter
        self.verified = verified
        self.switches = []

    def can_switch(self, target):
        return self.verified

    def test_switch(self, target):
        return self.verified

    def switch(self, target):
        self.switches.append(target)
        self.adapter.mode = target
        return True


with TemporaryDirectory() as directory:
    checkpoint = Path(directory) / "display.json"
    adapter = FakeDisplay()
    switcher = FakeDisplaySwitcher(adapter)
    restore = DisplayRestore(
        checkpoint_path=checkpoint,
        adapter=adapter,
        switcher=switcher,
    )
    restore._write_checkpoint(adapter.mode)
    display_checkpoint = checkpoint.read_bytes()
    display_result = restore.heal_active_target(
        {
            "width": 3840,
            "height": 2160,
            "refresh": 24,
            "bits": 32,
        }
    )
    assert display_result["status"] == "corrected"
    assert checkpoint.read_bytes() == display_checkpoint

    adapter.mode = DisplayMode(3840, 2160, 50, 32)
    switch_count = len(switcher.switches)
    assert restore.heal_active_target(
        {
            "width": 3840,
            "height": 2160,
            "refresh": 24,
            "bits": 32,
        }
    )["status"] == "manual"
    assert len(switcher.switches) == switch_count

    unverified = DisplayRestore(
        checkpoint_path=checkpoint,
        adapter=adapter,
        switcher=FakeDisplaySwitcher(adapter, verified=False),
    )
    assert unverified.heal_active_target(
        {
            "width": 3840,
            "height": 2160,
            "refresh": 24,
            "bits": 32,
        }
    )["status"] == "unsupported"

print("✓ Display healing requires verified hardware and preserves its checkpoint")


class FakeConfiguration:

    def __init__(self, media):
        self.media = media

    def read(self, kind):
        assert kind == "media"
        return self.media


class FakeSpatialTools:

    def __init__(self):
        self.device_id = "private-audio-device-id"
        self.guid = ""
        self.usable = True
        self.changes = []

    def available(self):
        return self.usable

    def default_multimedia_endpoint(self):
        return {
            "name": "DENON-AVR HDMI",
            "device_id": self.device_id,
            "spatial_guid": self.guid,
        }

    def set_spatial(self, device_id, guid):
        self.changes.append((device_id, guid))
        self.guid = guid
        return True

    def wait_for_guid(self, guid, device_id=None):
        return device_id == self.device_id and self.guid == guid


with TemporaryDirectory() as directory:
    checkpoint = Path(directory) / "audio.json"
    tools = FakeSpatialTools()
    spatial = SpatialAudioController(
        configuration=FakeConfiguration(
            {"audio": {"spatial_control": "automatic"}}
        ),
        tools=tools,
        checkpoint_path=checkpoint,
    )
    atmos = SpatialAudioController.FORMAT_GUIDS["Dolby Atmos"]
    spatial._write_checkpoint(
        tools.default_multimedia_endpoint(),
        atmos,
    )
    audio_checkpoint = checkpoint.read_bytes()
    assert spatial.heal_active_target(atmos)["status"] == "corrected"
    assert checkpoint.read_bytes() == audio_checkpoint

    tools.guid = SpatialAudioController.FORMAT_GUIDS["DTS:X"]
    change_count = len(tools.changes)
    assert spatial.heal_active_target(atmos)["status"] == "manual"
    assert len(tools.changes) == change_count

    tools.device_id = "manually-selected-device"
    tools.guid = ""
    assert spatial.heal_active_target(atmos)["status"] == "manual"
    tools.usable = False
    assert spatial.heal_active_target(atmos)["status"] == "unsupported"

print("✓ Windows audio healing is endpoint-specific and never rewrites recovery")


class FakeReceiverAdapter:

    adapter_id = "denon_marantz"

    def __init__(self):
        self.host = "192.168.1.50"
        self.power = "standby"
        self.selected_input = "TV"
        self.muted = True
        self.volume_db = -32.0
        self.sound_mode = "DOLBY ATMOS"
        self.capabilities = ReceiverCapabilities(
            power=True,
            selected_input=True,
            volume=True,
            mute=True,
            sound_mode=True,
            control=True,
        )
        self.commands = []

    def status(self):
        return ReceiverStatus(
            adapter=self.adapter_id,
            name="Living room AVR",
            host=self.host,
            available=True,
            capabilities=self.capabilities,
            power=self.power,
            selected_input=self.selected_input,
            volume_db=self.volume_db,
            muted=self.muted,
            sound_mode=self.sound_mode,
        )

    def set_power(self, enabled):
        self.commands.append(("power", enabled))
        self.power = "on" if enabled else "standby"

    def select_input(self, source):
        self.commands.append(("input", source))
        self.selected_input = source

    def set_muted(self, muted):
        self.commands.append(("mute", muted))
        self.muted = muted


class FakeReceiverManager:

    def __init__(self, adapter):
        self.configured_adapter = adapter

    def configured(self):
        return self.configured_adapter


receiver_media = {
    "audio": {
        "receiver_control": "automatic",
        "receiver_power_control": True,
        "receiver_input_control": True,
        "receiver_input": "GAME",
        "receiver_unmute_control": True,
    }
}

with TemporaryDirectory() as directory:
    checkpoint = Path(directory) / "receiver.json"
    adapter = FakeReceiverAdapter()
    coordinator = ReceiverCoordinator(
        configuration=FakeConfiguration(receiver_media),
        manager=FakeReceiverManager(adapter),
        checkpoint_path=checkpoint,
        sleeper=lambda _delay: None,
    )
    coordinator._write_checkpoint(
        adapter.status(),
        {
            "power": "on",
            "selected_input": "GAME",
            "muted": False,
        },
    )
    receiver_checkpoint = checkpoint.read_bytes()
    receiver_result = coordinator.heal_active_target(
        {
            "power": "on",
            "selected_input": "GAME",
            "muted": False,
        }
    )
    assert receiver_result["status"] == "corrected"
    assert adapter.commands == [
        ("power", True),
        ("input", "GAME"),
        ("mute", False),
    ]
    assert adapter.volume_db == -32.0
    assert adapter.sound_mode == "DOLBY ATMOS"
    assert checkpoint.read_bytes() == receiver_checkpoint

    adapter.selected_input = "AUX2"
    command_count = len(adapter.commands)
    manual_receiver = coordinator.heal_active_target(
        {"selected_input": "GAME"}
    )
    assert manual_receiver["status"] == "manual"
    assert len(adapter.commands) == command_count

    adapter.capabilities = ReceiverCapabilities(control=False)
    assert coordinator.heal_active_target(
        {"power": "on"}
    )["status"] == "unsupported"

print("✓ AVR healing is capability-gated and never changes volume or mode")


public_text = json.dumps(third)
assert "private-device-id" not in public_text
assert "192.168.1.50" not in public_text
assert "raw adapter error" not in public_text

print("✓ Healing status remains privacy-safe")
print()
print("✓ Bounded cinema state self-healing test passed")
