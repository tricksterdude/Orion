import ctypes
from ctypes import wintypes
from dataclasses import dataclass, replace

from app.display.adapter import DisplayAdapter
from app.display.ccd import query_active_targets

DISPLAY_DEVICE_ATTACHED_TO_DESKTOP = 0x00000001
DISPLAY_DEVICE_PRIMARY_DEVICE = 0x00000004
DISPLAY_DEVICE_MIRRORING_DRIVER = 0x00000008
DISPLAY_DEVICE_ACTIVE = 0x00000001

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
    connection: str = ""
    active_target: bool = False
    ambiguous: bool = False


class DisplayRegistry:

    def __init__(self, user32=None):

        self.user32 = user32 or ctypes.windll.user32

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

    def _enum_monitors(self, adapter_device_name):

        monitors = []
        index = 0

        while True:

            monitor = DISPLAY_DEVICEW()
            monitor.cb = ctypes.sizeof(DISPLAY_DEVICEW)
            success = self.user32.EnumDisplayDevicesW(
                adapter_device_name,
                index,
                ctypes.byref(monitor),
                EDD_GET_DEVICE_INTERFACE_NAME
            )

            if not success:
                break

            index += 1

            if monitor.StateFlags and not (
                monitor.StateFlags & DISPLAY_DEVICE_ACTIVE
            ):
                continue

            monitors.append(monitor)

        return monitors

    def _adapter_mode(self, device_name):

        current_mode = DisplayAdapter(device_name).current_mode()

        if current_mode is None:
            return "", 0, 0, 0

        resolution = (
            f"{current_mode.width}x{current_mode.height} "
            f"@ {current_mode.refresh}Hz"
        )
        return (
            resolution,
            current_mode.width,
            current_mode.height,
            current_mode.refresh,
        )

    def _list_enum_displays(self):

        displays = []
        index = 0

        while True:

            adapter = self._enum_adapter(index)

            if adapter is None:
                break

            index += 1

            if adapter.StateFlags & DISPLAY_DEVICE_MIRRORING_DRIVER:
                continue

            if not (adapter.StateFlags & DISPLAY_DEVICE_ATTACHED_TO_DESKTOP):
                continue

            primary = bool(
                adapter.StateFlags & DISPLAY_DEVICE_PRIMARY_DEVICE
            )
            resolution, width, height, refresh = self._adapter_mode(
                adapter.DeviceName
            )
            monitors = self._enum_monitors(adapter.DeviceName)

            if not monitors:
                displays.append(
                    DisplayInfo(
                        device_name=adapter.DeviceName,
                        friendly_name=adapter.DeviceString,
                        monitor_id="",
                        primary=primary,
                        resolution=resolution,
                        width=width,
                        height=height,
                        refresh=refresh,
                    )
                )
                continue

            for monitor in monitors:

                displays.append(
                    DisplayInfo(
                        device_name=adapter.DeviceName,
                        friendly_name=(
                            monitor.DeviceString
                            or adapter.DeviceString
                        ),
                        monitor_id=monitor.DeviceID,
                        primary=primary,
                        resolution=resolution,
                        width=width,
                        height=height,
                        refresh=refresh,
                    )
                )

        return displays

    def _list_ccd_displays(self):

        try:
            targets = query_active_targets(self.user32)
        except Exception:
            return []

        if not targets:
            return []

        adapters = {}
        index = 0

        while True:

            adapter = self._enum_adapter(index)

            if adapter is None:
                break

            index += 1
            adapters[adapter.DeviceName] = adapter

        displays = []

        for target in targets:

            adapter = adapters.get(target["device_name"])
            primary = bool(
                adapter is not None
                and adapter.StateFlags & DISPLAY_DEVICE_PRIMARY_DEVICE
            )
            width = int(target["width"] or 0)
            height = int(target["height"] or 0)
            refresh = target["refresh"] or 0
            resolution = target["resolution"]

            if not resolution and target["device_name"]:
                resolution, width, height, refresh = self._adapter_mode(
                    target["device_name"]
                )

            displays.append(
                DisplayInfo(
                    device_name=target["device_name"],
                    friendly_name=target["friendly_name"],
                    monitor_id=target["monitor_id"],
                    primary=primary,
                    resolution=resolution,
                    width=width,
                    height=height,
                    refresh=refresh,
                    connection=target["connection"],
                    active_target=True,
                )
            )

        return displays

    def list_displays(self):

        by_id = {}
        ccd_displays = self._list_ccd_displays()
        active_sources = {}

        for display in ccd_displays:

            if not display.device_name:
                continue

            key = display.device_name.casefold()
            active_sources[key] = active_sources.get(key, 0) + 1

        for display in self._list_enum_displays():
            key = display.monitor_id or display.device_name
            by_id[key] = display

        for display in ccd_displays:
            key = display.monitor_id or display.device_name
            previous = by_id.get(key)

            if previous is None:
                by_id[key] = display
                continue

            friendly_name = display.friendly_name or previous.friendly_name
            connection = display.connection or previous.connection
            by_id[key] = DisplayInfo(
                device_name=display.device_name or previous.device_name,
                friendly_name=friendly_name,
                monitor_id=display.monitor_id or previous.monitor_id,
                primary=display.primary or previous.primary,
                resolution=display.resolution or previous.resolution,
                width=display.width or previous.width,
                height=display.height or previous.height,
                refresh=display.refresh or previous.refresh,
                connection=connection,
                active_target=(
                    display.active_target
                    or previous.active_target
                ),
            )

        return [
            replace(
                display,
                ambiguous=(
                    bool(display.device_name)
                    and active_sources.get(
                        display.device_name.casefold(),
                        0,
                    )
                    > 1
                ),
            )
            for display in by_id.values()
        ]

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

        selected = matches[0]

        if selected.ambiguous:
            return None

        return selected
