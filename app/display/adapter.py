import ctypes
from ctypes import wintypes

from app.display.constants import ENUM_CURRENT_SETTINGS
from app.display.devmode import DEVMODE
from app.display.mode import DisplayMode


class DisplayAdapter:

    def __init__(self, device_name=None):

        self.user32 = ctypes.windll.user32
        self.device_name = device_name

    def current_mode(self):

        devmode = DEVMODE()
        devmode.dmSize = ctypes.sizeof(DEVMODE)

        success = self.user32.EnumDisplaySettingsW(
            self.device_name,
            ENUM_CURRENT_SETTINGS,
            ctypes.byref(devmode)
        )

        if not success:
            return None

        return DisplayMode(
            width=devmode.dmPelsWidth,
            height=devmode.dmPelsHeight,
            refresh=devmode.dmDisplayFrequency,
            bits=devmode.dmBitsPerPel,
        )

    def available_modes(self):

        modes = []
        index = 0

        while True:

            devmode = DEVMODE()
            devmode.dmSize = ctypes.sizeof(DEVMODE)

            success = self.user32.EnumDisplaySettingsW(
                self.device_name,
                index,
                ctypes.byref(devmode)
            )

            if not success:
                break

            mode = DisplayMode(
                width=devmode.dmPelsWidth,
                height=devmode.dmPelsHeight,
                refresh=devmode.dmDisplayFrequency,
                bits=devmode.dmBitsPerPel,
            )

            if mode not in modes:
                modes.append(mode)

            index += 1

        return modes

    def cinema_modes(self):

        modes = []

        for mode in self.available_modes():

            if mode.width != 3840:
                continue

            if mode.height != 2160:
                continue

            if mode not in modes:
                modes.append(mode)

        return sorted(
            modes,
            key=lambda mode: mode.refresh
        )