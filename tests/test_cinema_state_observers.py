import json
from types import SimpleNamespace

from app.audio.spatial_control import SpatialAudioController
from app.cinema.state_observers import (
    AudioStateObserver,
    ComponentObserver,
    DisplayStateObserver,
    ReceiverStateObserver,
    TelevisionStateObserver,
)


print("=" * 60)
print("ORION ISOLATED CINEMA STATE OBSERVER TEST")
print("=" * 60)
print()


class FakeDisplay:

    def __init__(self, refresh=24):
        self.mode = SimpleNamespace(
            width=3840,
            height=2160,
            refresh=refresh,
            bits=32,
        )

    def current_mode(self):
        return self.mode


display = DisplayStateObserver(FakeDisplay())
expected_display = {
    "width": 3840,
    "height": 2160,
    "refresh": 24,
    "bits": 32,
}

assert isinstance(display, ComponentObserver)
assert display.observe(expected_display)["status"] == "healthy"
display.display.mode.refresh = 60
assert display.observe(expected_display)["status"] == "mismatch"

print("✓ Display observation is isolated and remains read-only")


class FakeAudioOutput:

    def default_endpoint(self):
        return SimpleNamespace(
            name="DENON-AVR HDMI",
            active=True,
            form_factor="HDMI/display audio",
        )


class FakeSpatialTools:

    def default_multimedia_endpoint(self):
        return {
            "device_id": "private-audio-device-id",
            "spatial_guid": SpatialAudioController.FORMAT_GUIDS[
                "Dolby Atmos"
            ],
        }


audio = AudioStateObserver(
    FakeAudioOutput(),
    SimpleNamespace(tools=FakeSpatialTools()),
)
audio_state = audio.observe(
    {
        "audio_name": "DENON-AVR HDMI",
        "spatial_name": "Dolby Atmos",
        "spatial_guid": SpatialAudioController.FORMAT_GUIDS[
            "Dolby Atmos"
        ],
    }
)

assert isinstance(audio, ComponentObserver)
assert audio_state["status"] == "healthy"
assert "private-audio-device-id" not in json.dumps(audio_state)

print("✓ Windows audio observation is isolated and privacy-safe")


class FakeReceiverManager:

    def observe(self):
        return {
            "available": True,
            "name": "Living room AVR",
            "host": "192.168.1.50",
            "error": "private receiver error",
            "power": "on",
            "selected_input": "GAME",
            "muted": False,
            "sound_mode": "DOLBY ATMOS",
        }


receiver = ReceiverStateObserver(FakeReceiverManager())
receiver_state = receiver.observe(
    {
        "power": "on",
        "selected_input": "GAME",
        "muted": False,
    }
)
receiver_text = json.dumps(receiver_state)

assert isinstance(receiver, ComponentObserver)
assert receiver_state["status"] == "healthy"
assert "192.168.1.50" not in receiver_text
assert "private receiver error" not in receiver_text

print("✓ Receiver observation is isolated and privacy-safe")


class FakeTelevisionManager:

    def observe(self):
        return {
            "available": True,
            "model": "LG C3",
            "power": "on",
            "picture_mode": "Cinema",
            "foreground_app": "HDMI 2",
        }


television = TelevisionStateObserver(FakeTelevisionManager())
television_state = television.observe()

assert isinstance(television, ComponentObserver)
assert television_state["status"] == "healthy"
assert television_state["observed"] == (
    "LG C3 · on · Picture Cinema · TV app/input HDMI 2"
)

print("✓ Television observation is isolated and remains read-only")
print()
print("✓ Isolated cinema state observer test passed")
