"""Lets the phone apps steer what is on this PC's screen: a D-pad for
menus (arrow keys, Enter, Escape) and a pointer (move, click, scroll).

Asked for by the Android session via Richard, 2026-10-03: Play/Pause
already works, but nothing could move around Stremio's or any other
app's own menus from the sofa.

Deliberately narrow. The keys are a fixed list of six - there is no
way to type text - and pointer movement is relative and clamped per
request. Windows itself adds one limit: an ordinary program cannot
send input to a window running as administrator, so nothing here can
click through a permission prompt.
"""

import ctypes
from ctypes import wintypes


_INPUT_MOUSE = 0
_INPUT_KEYBOARD = 1

_KEYEVENTF_EXTENDEDKEY = 0x0001
_KEYEVENTF_KEYUP = 0x0002

_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_RIGHTDOWN = 0x0008
_MOUSEEVENTF_RIGHTUP = 0x0010
_MOUSEEVENTF_WHEEL = 0x0800

_WHEEL_DELTA = 120

# direction -> (virtual-key code, is an "extended" key). The arrow
# keys are extended keys; without the flag Windows treats them as the
# number pad's.
KEYS = {
    "up": (0x26, True),
    "down": (0x28, True),
    "left": (0x25, True),
    "right": (0x27, True),
    "select": (0x0D, False),
    "back": (0x1B, False),
}

BUTTONS = {
    "left": (_MOUSEEVENTF_LEFTDOWN, _MOUSEEVENTF_LEFTUP),
    "right": (_MOUSEEVENTF_RIGHTDOWN, _MOUSEEVENTF_RIGHTUP),
}

# One request can move the pointer at most this far, and scroll at
# most this many notches - a bad or hostile request cannot fling it.
MAX_MOVE = 500
MAX_SCROLL = 10


class _MouseInput(ctypes.Structure):

    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


class _KeyboardInput(ctypes.Structure):

    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


class _InputUnion(ctypes.Union):

    _fields_ = [("mi", _MouseInput), ("ki", _KeyboardInput)]


class _Input(ctypes.Structure):

    _fields_ = [("type", wintypes.DWORD), ("union", _InputUnion)]


def _send_inputs(events):
    """events: ("key", vk, flags) or ("mouse", dx, dy, data, flags).
    True when Windows accepted every one."""

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
    except (AttributeError, OSError):
        return False

    inputs = (_Input * len(events))()

    for slot, event in zip(inputs, events):
        if event[0] == "key":
            slot.type = _INPUT_KEYBOARD
            slot.union.ki = _KeyboardInput(event[1], 0, event[2], 0, None)
        else:
            slot.type = _INPUT_MOUSE
            slot.union.mi = _MouseInput(
                event[1], event[2], event[3], event[4], 0, None
            )

    user32.SendInput.argtypes = [
        wintypes.UINT,
        ctypes.POINTER(_Input),
        ctypes.c_int,
    ]
    user32.SendInput.restype = wintypes.UINT

    sent = user32.SendInput(
        len(events), inputs, ctypes.sizeof(_Input)
    )

    return sent == len(events)


def _whole_number(value):
    """value as an int, or None. True/False and 1.5 are not whole
    numbers; "3" is not a number at all."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None

    if value != value or value in (float("inf"), float("-inf")):
        return None

    return int(value)


def _clamp(value, limit):

    return max(-limit, min(limit, value))


class PcInput:

    def __init__(self, send=None):

        self.send = send or _send_inputs

    def key(self, direction):

        entry = KEYS.get(direction)

        if entry is None:
            return False

        code, extended = entry
        flags = _KEYEVENTF_EXTENDEDKEY if extended else 0

        return bool(
            self.send(
                [
                    ("key", code, flags),
                    ("key", code, flags | _KEYEVENTF_KEYUP),
                ]
            )
        )

    # Same name the players' own controllers use, so the navigate
    # route can treat "this PC's keyboard" as one more controller.
    navigate = key

    def move(self, dx, dy):

        dx, dy = _whole_number(dx), _whole_number(dy)

        if dx is None or dy is None:
            return False

        dx, dy = _clamp(dx, MAX_MOVE), _clamp(dy, MAX_MOVE)

        if dx == 0 and dy == 0:
            return True

        return bool(
            self.send([("mouse", dx, dy, 0, _MOUSEEVENTF_MOVE)])
        )

    def click(self, button="left"):

        flags = BUTTONS.get(button)

        if flags is None:
            return False

        down, up = flags

        return bool(
            self.send(
                [("mouse", 0, 0, 0, down), ("mouse", 0, 0, 0, up)]
            )
        )

    def scroll(self, amount):
        """Positive scrolls up, negative down, in wheel notches."""

        amount = _whole_number(amount)

        if amount is None:
            return False

        amount = _clamp(amount, MAX_SCROLL)

        if amount == 0:
            return True

        # mouseData is an unsigned field carrying a signed amount.
        data = (amount * _WHEEL_DELTA) & 0xFFFFFFFF

        return bool(
            self.send([("mouse", 0, 0, data, _MOUSEEVENTF_WHEEL)])
        )


pc_input = PcInput()
