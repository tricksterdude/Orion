import ctypes
from ctypes import wintypes
from dataclasses import dataclass

from app.display.adapter import DisplayAdapter

DISPLAY_DEVICE_ATTACHED_TO_DESKTOP = 0x00000001
DISPLAY_DEVICE_PRIMARY_DEVICE = 0x00000004

# Asks Windows for the device interface path instead of the PnP instance
# path. The instance path can be renumbered across reboots; the device
# interface path stays tied to the monitor's EDID and connection point.
EDD_GET_DEVICE_INTERFACE_NAME = 0x00000001


class DISPLAY_DEVICEW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("DeviceName", ctypes.c_wchar * 32),
        ("DeviceString", ctypes.c_wchar * 128),
        ("StateFlags", wintypes.DWORD),
        ("DeviceID", ctypes.c_wchar * 128),
        ("DeviceKey", ctypes.c_wchar * 128),
    ]


@dataclass(frozen=True)
class DisplayInfo:
    device_name: str
    friendly_name: str
    monitor_id: str
    primary: bool
    resolution: str = ""
    width: int = 0
    height: int = 0
    refresh: int = 0


class DisplayRegistry:

    def __init__(self):

        self.user32 = ctypes.windll.user32

    def _enum_adapter(self, index):

        adapter = DISPLAY_DEVICEW()
        adapter.cb = ctypes.sizeof(DISPLAY_DEVICEW)

        success = self.user32.EnumDisplayDevicesW(
            None,
            index,
            ctypes.byref(adapter),
            0
        )

        if not success:
            return None

        return adapter

    def _enum_monitor(self, adapter_device_name):

        monitor = DISPLAY_DEVICEW()
        monitor.cb = ctypes.sizeof(DISPLAY_DEVICEW)

        success = self.user32.EnumDisplayDevicesW(
            adapter_device_name,
            0,
            ctypes.byref(monitor),
            EDD_GET_DEVICE_INTERFACE_NAME
        )

        if not success:
            return None

        return monitor

    def list_displays(self):

        displays = []
        index = 0

        while True:

            adapter = self._enum_adapter(index)

            if adapter is None:
                break

            index += 1

            if not (adapter.StateFlags & DISPLAY_DEVICE_ATTACHED_TO_DESKTOP):
                continue

            monitor = self._enum_monitor(adapter.DeviceName)

            if monitor is not None and monitor.DeviceID:
                friendly_name = monitor.DeviceString or adapter.DeviceString
                monitor_id = monitor.DeviceID
            else:
                friendly_name = adapter.DeviceString
                monitor_id = ""

            current_mode = DisplayAdapter(
                adapter.DeviceName
            ).current_mode()

            if current_mode is not None:
                resolution = (
                    f"{current_mode.width}x{current_mode.height} "
                    f"@ {current_mode.refresh}Hz"
                )
                width = current_mode.width
                height = current_mode.height
                refresh = current_mode.refresh
            else:
                resolution = ""
                width = height = refresh = 0

            displays.append(
                DisplayInfo(
                    device_name=adapter.DeviceName,
                    friendly_name=friendly_name,
                    monitor_id=monitor_id,
                    primary=bool(
                        adapter.StateFlags & DISPLAY_DEVICE_PRIMARY_DEVICE
                    ),
                    resolution=resolution,
                    width=width,
                    height=height,
                    refresh=refresh,
                )
            )

        return displays

    def find_by_monitor_id(self, monitor_id):

        if not monitor_id:
            return None

        matches = [
            display
            for display in self.list_displays()
            if display.monitor_id == monitor_id
        ]

        if len(matches) != 1:
            return None

        return matches[0]
