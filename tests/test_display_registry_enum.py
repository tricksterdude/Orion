import ctypes

from app.display.ccd import (
    connection_label,
    refresh_hz,
    source_mode_index,
)
from app.display.registry import (
    DISPLAY_DEVICE_ACTIVE,
    DISPLAY_DEVICE_ATTACHED_TO_DESKTOP,
    DISPLAY_DEVICE_PRIMARY_DEVICE,
    DISPLAY_DEVICEW,
    DisplayInfo,
    DisplayRegistry,
)


print("=" * 60)
print("DISPLAY REGISTRY ENUMERATION TEST")
print("=" * 60)
print()


assert connection_label(5) == "HDMI"
assert connection_label(10) == "DisplayPort"
assert connection_label(99) == ""
assert source_mode_index(0xFFFFFFFF) is None
assert source_mode_index(2) == 2
assert source_mode_index((3 << 16) | 1) == 3


class Rate:

    def __init__(self, numerator, denominator):

        self.Numerator = numerator
        self.Denominator = denominator


assert refresh_hz(Rate(120000, 1000)) == 120
assert refresh_hz(Rate(59940, 1000)) == 59.94

print("✓ CCD connection, mode index and refresh helpers are stable")


class FakeUser32:

    def __init__(self, adapters, monitors):

        self.adapters = adapters
        self.monitors = monitors

    def EnumDisplayDevicesW(self, name, index, device_ref, flags):

        device = ctypes.cast(
            device_ref,
            ctypes.POINTER(DISPLAY_DEVICEW),
        ).contents

        if not name:
            if index >= len(self.adapters):
                return 0

            adapter = self.adapters[index]
            device.DeviceName = adapter["name"]
            device.DeviceString = adapter["string"]
            device.StateFlags = adapter["flags"]
            device.DeviceID = ""
            return 1

        attached = self.monitors.get(name, [])

        if index >= len(attached):
            return 0

        monitor = attached[index]
        device.DeviceName = name
        device.DeviceString = monitor["string"]
        device.StateFlags = monitor["flags"]
        device.DeviceID = monitor["id"]
        return 1


dell = {
    "string": "Dell S3422DWG(DisplayPort HDR)",
    "id": r"\\?\DISPLAY#DELA190#1",
    "flags": DISPLAY_DEVICE_ACTIVE,
}
lg = {
    "string": "LG TV SSCR2",
    "id": r"\\?\DISPLAY#LGD123#2",
    "flags": DISPLAY_DEVICE_ACTIVE,
}
adapter = {
    "name": r"\\.\DISPLAY1",
    "string": "NVIDIA GeForce",
    "flags": (
        DISPLAY_DEVICE_ATTACHED_TO_DESKTOP
        | DISPLAY_DEVICE_PRIMARY_DEVICE
    ),
}

registry = DisplayRegistry(
    user32=FakeUser32([adapter], {adapter["name"]: [dell, lg]})
)
registry._list_ccd_displays = lambda: []
displays = registry.list_displays()

assert [item.friendly_name for item in displays] == [
    "Dell S3422DWG(DisplayPort HDR)",
    "LG TV SSCR2",
]
assert displays[0].monitor_id.endswith("#1")
assert displays[1].monitor_id.endswith("#2")
assert displays[0].device_name == displays[1].device_name

print("✓ Every monitor on a Windows adapter is listed, not only index 0")

enum_only = DisplayRegistry(
    user32=FakeUser32([adapter], {adapter["name"]: [dell]})
)
enum_only._list_ccd_displays = lambda: [
    DisplayInfo(
        device_name=r"\\.\DISPLAY1",
        friendly_name="LG C3",
        monitor_id=r"\\?\DISPLAY#LGD123#2",
        primary=False,
        resolution="3840x2160 @ 120Hz",
        width=3840,
        height=2160,
        refresh=120,
        connection="HDMI",
    )
]
merged = enum_only.list_displays()
names = {item.friendly_name: item for item in merged}
assert "Dell S3422DWG(DisplayPort HDR)" in names
assert names["LG C3"].connection == "HDMI"
assert names["LG C3"].monitor_id.endswith("#2")
assert names["LG C3"].ambiguous is False
assert enum_only.find_by_monitor_id(names["LG C3"].monitor_id) is not None

print("✓ Active HDMI targets from display config are merged into the list")

cloned = DisplayRegistry(
    user32=FakeUser32([adapter], {adapter["name"]: [dell, lg]})
)
cloned._list_ccd_displays = lambda: [
    DisplayInfo(
        device_name=r"\\.\DISPLAY1",
        friendly_name="Dell S3422DWG",
        monitor_id=dell["id"],
        primary=True,
        active_target=True,
    ),
    DisplayInfo(
        device_name=r"\\.\DISPLAY1",
        friendly_name="DENON-AVR",
        monitor_id=lg["id"],
        primary=True,
        connection="HDMI",
        active_target=True,
    ),
]
cloned_displays = cloned.list_displays()
assert len(cloned_displays) == 2
assert all(item.ambiguous for item in cloned_displays)
assert cloned.find_by_monitor_id(lg["id"]) is None

cloned._list_ccd_displays = lambda: [
    DisplayInfo(
        device_name=r"\\.\DISPLAY1",
        friendly_name="Unknown target",
        monitor_id="",
        primary=True,
        active_target=True,
    ),
    DisplayInfo(
        device_name=r"\\.\DISPLAY1",
        friendly_name="Unknown target",
        monitor_id="",
        primary=True,
        active_target=True,
    ),
]
collapsed_targets = cloned.list_displays()
assert any(item.ambiguous for item in collapsed_targets)

print("✓ Cloned active targets sharing one Windows source fail closed")

print()
print("✓ Display registry enumeration test passed")
