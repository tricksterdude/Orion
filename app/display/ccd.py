import ctypes
from ctypes import wintypes


QDC_ONLY_ACTIVE_PATHS = 0x00000002
DISPLAYCONFIG_PATH_ACTIVE = 0x00000001
DISPLAYCONFIG_MODE_INFO_TYPE_SOURCE = 1
DISPLAYCONFIG_PATH_MODE_IDX_INVALID = 0xFFFFFFFF
DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME = 1
DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME = 2

OUTPUT_TECHNOLOGY_LABELS = {
    4: "DVI",
    5: "HDMI",
    10: "DisplayPort",
    11: "DisplayPort",
    15: "Miracast",
    16: "Indirect",
    0x80000000: "Internal",
}


class LUID(ctypes.Structure):

    _fields_ = [
        ("LowPart", wintypes.DWORD),
        ("HighPart", wintypes.LONG),
    ]


class DISPLAYCONFIG_RATIONAL(ctypes.Structure):

    _fields_ = [
        ("Numerator", wintypes.UINT),
        ("Denominator", wintypes.UINT),
    ]


class DISPLAYCONFIG_PATH_SOURCE_INFO(ctypes.Structure):

    _fields_ = [
        ("adapterId", LUID),
        ("id", wintypes.UINT),
        ("modeInfoIdx", wintypes.UINT),
        ("statusFlags", wintypes.UINT),
    ]


class DISPLAYCONFIG_PATH_TARGET_INFO(ctypes.Structure):

    _fields_ = [
        ("adapterId", LUID),
        ("id", wintypes.UINT),
        ("modeInfoIdx", wintypes.UINT),
        ("outputTechnology", wintypes.UINT),
        ("rotation", wintypes.UINT),
        ("scaling", wintypes.UINT),
        ("refreshRate", DISPLAYCONFIG_RATIONAL),
        ("scanLineOrdering", wintypes.UINT),
        ("targetAvailable", wintypes.BOOL),
        ("statusFlags", wintypes.UINT),
    ]


class DISPLAYCONFIG_PATH_INFO(ctypes.Structure):

    _fields_ = [
        ("sourceInfo", DISPLAYCONFIG_PATH_SOURCE_INFO),
        ("targetInfo", DISPLAYCONFIG_PATH_TARGET_INFO),
        ("flags", wintypes.UINT),
    ]


class DISPLAYCONFIG_SOURCE_MODE(ctypes.Structure):

    _fields_ = [
        ("width", wintypes.UINT),
        ("height", wintypes.UINT),
        ("pixelFormat", wintypes.UINT),
        ("x", wintypes.LONG),
        ("y", wintypes.LONG),
    ]


class DISPLAYCONFIG_MODE_INFO(ctypes.Structure):

    class _Mode(ctypes.Union):

        _fields_ = [
            ("sourceMode", DISPLAYCONFIG_SOURCE_MODE),
            ("raw", ctypes.c_ubyte * 48),
        ]

    _fields_ = [
        ("infoType", wintypes.UINT),
        ("id", wintypes.UINT),
        ("adapterId", LUID),
        ("mode", _Mode),
    ]


class DISPLAYCONFIG_DEVICE_INFO_HEADER(ctypes.Structure):

    _fields_ = [
        ("type", wintypes.UINT),
        ("size", wintypes.UINT),
        ("adapterId", LUID),
        ("id", wintypes.UINT),
    ]


class DISPLAYCONFIG_SOURCE_DEVICE_NAME(ctypes.Structure):

    _fields_ = [
        ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
        ("viewGdiDeviceName", ctypes.c_wchar * 32),
    ]


class DISPLAYCONFIG_TARGET_DEVICE_NAME(ctypes.Structure):

    _fields_ = [
        ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
        ("flags", wintypes.UINT),
        ("outputTechnology", wintypes.UINT),
        ("edidManufactureId", wintypes.USHORT),
        ("edidProductCodeId", wintypes.USHORT),
        ("connectorInstance", wintypes.UINT),
        ("monitorFriendlyDeviceName", ctypes.c_wchar * 64),
        ("monitorDevicePath", ctypes.c_wchar * 128),
    ]


def connection_label(technology):

    return OUTPUT_TECHNOLOGY_LABELS.get(int(technology or 0), "")


def source_mode_index(raw_index):

    if raw_index == DISPLAYCONFIG_PATH_MODE_IDX_INVALID:
        return None

    split = (int(raw_index) >> 16) & 0xFFFF
    if split:
        return split

    return int(raw_index)


def refresh_hz(rational):

    denominator = int(getattr(rational, "Denominator", 0) or 0)

    if denominator <= 0:
        return 0

    value = int(rational.Numerator) / denominator

    if value.is_integer():
        return int(value)

    return round(value, 3)


def _source_name(user32, adapter_id, source_id):

    request = DISPLAYCONFIG_SOURCE_DEVICE_NAME()
    request.header.type = DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME
    request.header.size = ctypes.sizeof(DISPLAYCONFIG_SOURCE_DEVICE_NAME)
    request.header.adapterId = adapter_id
    request.header.id = source_id

    if user32.DisplayConfigGetDeviceInfo(ctypes.byref(request)) != 0:
        return ""

    return request.viewGdiDeviceName


def _target_name(user32, adapter_id, target_id):

    request = DISPLAYCONFIG_TARGET_DEVICE_NAME()
    request.header.type = DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME
    request.header.size = ctypes.sizeof(DISPLAYCONFIG_TARGET_DEVICE_NAME)
    request.header.adapterId = adapter_id
    request.header.id = target_id

    if user32.DisplayConfigGetDeviceInfo(ctypes.byref(request)) != 0:
        return "", "", 0

    return (
        request.monitorFriendlyDeviceName,
        request.monitorDevicePath,
        request.outputTechnology,
    )


def query_active_targets(user32):

    user32.GetDisplayConfigBufferSizes.restype = ctypes.c_long
    user32.QueryDisplayConfig.restype = ctypes.c_long
    user32.DisplayConfigGetDeviceInfo.restype = ctypes.c_long

    path_count = wintypes.UINT(0)
    mode_count = wintypes.UINT(0)
    status = user32.GetDisplayConfigBufferSizes(
        QDC_ONLY_ACTIVE_PATHS,
        ctypes.byref(path_count),
        ctypes.byref(mode_count),
    )

    if status != 0 or path_count.value <= 0 or mode_count.value <= 0:
        return []

    paths = (DISPLAYCONFIG_PATH_INFO * path_count.value)()
    modes = (DISPLAYCONFIG_MODE_INFO * mode_count.value)()
    status = user32.QueryDisplayConfig(
        QDC_ONLY_ACTIVE_PATHS,
        ctypes.byref(path_count),
        paths,
        ctypes.byref(mode_count),
        modes,
        None,
    )

    if status != 0:
        return []

    targets = []

    for index in range(path_count.value):

        path = paths[index]

        if not (path.flags & DISPLAYCONFIG_PATH_ACTIVE):
            continue

        device_name = _source_name(
            user32,
            path.sourceInfo.adapterId,
            path.sourceInfo.id,
        )
        friendly_name, monitor_id, technology = _target_name(
            user32,
            path.targetInfo.adapterId,
            path.targetInfo.id,
        )
        width = 0
        height = 0
        mode_index = source_mode_index(path.sourceInfo.modeInfoIdx)

        if mode_index is not None and mode_index < mode_count.value:
            mode = modes[mode_index]

            if mode.infoType == DISPLAYCONFIG_MODE_INFO_TYPE_SOURCE:
                width = int(mode.mode.sourceMode.width)
                height = int(mode.mode.sourceMode.height)

        refresh = refresh_hz(path.targetInfo.refreshRate)
        connection = connection_label(
            technology or path.targetInfo.outputTechnology
        )
        resolution = ""

        if width and height:
            resolution = f"{width}x{height}"

            if refresh:
                resolution += f" @ {refresh}Hz"

        targets.append(
            {
                "device_name": device_name,
                "friendly_name": friendly_name or device_name,
                "monitor_id": monitor_id,
                "connection": connection,
                "width": width,
                "height": height,
                "refresh": refresh,
                "resolution": resolution,
            }
        )

    return targets
