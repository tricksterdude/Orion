from app.display.adapter import DisplayAdapter
from app.display.mode import DisplayMode
from app.display.registry import DisplayInfo
from app.display.selection import (
    resolve_device_name,
    resolve_saved_display_target,
)
from app.display.switcher import DisplaySwitcher


print("=" * 60)
print("DISPLAY SELECTION TEST")
print("=" * 60)
print()


class FakeRegistry:

    def __init__(self, displays):

        self._displays = displays

    def find_by_monitor_id(self, monitor_id):

        matches = [
            display
            for display in self._displays
            if display.monitor_id == monitor_id
        ]

        if len(matches) != 1:
            return None

        return matches[0]


living_room = DisplayInfo(
    device_name="\\\\.\\DISPLAY1",
    friendly_name="Living room TV",
    monitor_id="MONITOR-LIVING-ROOM",
    primary=True,
)
duplicate_a = DisplayInfo(
    device_name="\\\\.\\DISPLAY2",
    friendly_name="Office monitor A",
    monitor_id="MONITOR-DUPLICATE",
    primary=False,
)
duplicate_b = DisplayInfo(
    device_name="\\\\.\\DISPLAY3",
    friendly_name="Office monitor B",
    monitor_id="MONITOR-DUPLICATE",
    primary=False,
)
cloned_target = DisplayInfo(
    device_name="\\\\.\\DISPLAY1",
    friendly_name="DENON-AVR",
    monitor_id="MONITOR-CLONED",
    primary=True,
    active_target=True,
    ambiguous=True,
)

assert resolve_device_name("") is None
assert resolve_device_name(None) is None

print("✓ A blank or missing saved monitor keeps today's default behaviour")

assert resolve_device_name(
    "MONITOR-LIVING-ROOM",
    registry=FakeRegistry([living_room]),
) == "\\\\.\\DISPLAY1"

print("✓ A uniquely saved monitor resolves to its device name")

assert resolve_device_name(
    "MONITOR-DUPLICATE",
    registry=FakeRegistry([duplicate_a, duplicate_b]),
) is None

assert resolve_device_name(
    "MONITOR-NOT-CONNECTED",
    registry=FakeRegistry([living_room]),
) is None

assert resolve_device_name(
    "MONITOR-CLONED",
    registry=FakeRegistry([cloned_target]),
) is None

print("✓ A missing or ambiguous saved monitor never guesses")

unavailable_adapter = DisplayAdapter(None, unavailable=True)

assert unavailable_adapter.current_mode() is None
assert unavailable_adapter.available_modes() == []
assert unavailable_adapter.cinema_modes() == []

unavailable_switcher = DisplaySwitcher(None, unavailable=True)
sample_mode = DisplayMode(width=3840, height=2160, refresh=24, bits=32)

assert unavailable_switcher.can_switch(sample_mode) is False
assert unavailable_switcher.test_switch(sample_mode) is False
assert unavailable_switcher.apply_switch(sample_mode) is False
assert unavailable_switcher.switch(sample_mode) is False

print(
    "✓ An unavailable target refuses every read and switch instead of "
    "acting on Windows' default display"
)


def fail_to_read_saved_monitor():

    raise OSError("Saved display could not be read")


device_name, unavailable = resolve_saved_display_target(
    fail_to_read_saved_monitor
)

assert device_name is None
assert unavailable is True

print(
    "✓ A display-selection error fails safely instead of falling back "
    "to Windows' primary display"
)
