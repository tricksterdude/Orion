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
_MAPVK_VK_TO_VSC = 0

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

_ARROWS = frozenset(("up", "down", "left", "right"))

# What the phone may ask for. Kept separate from the keys below so
# adding a key for one player never widens what a phone can send.
DIRECTIONS = frozenset(KEYS)

# Keys a player-specific navigator may press on the phone's behalf.
# Not directions: the phone cannot ask for these by name.
_PLAYER_KEYS = {
    "backspace": (0x08, False),
    # VK_MEDIA_PLAY_PAUSE. Windows hands it to whichever app owns the
    # current media session, so it needs no window in front.
    "media_play_pause": (0xB3, False),
    # VK_MEDIA_STOP, same route as the Play/Pause key above.
    "media_stop": (0xB2, False),
}


class StremioNavigator:
    """The D-pad for Stremio, which is the same six keys with one
    difference found in Stremio's own shortcut list
    (src/common/Shortcuts/shortcuts.json in Stremio/stremio-web):
    Backspace is its "go back a page" key. Escape only leaves its
    built-in player, so on the page where you pick a stream Escape
    did not take you back out (Richard, 2026-10-04)."""

    KEY_FOR_DIRECTION = {"back": "backspace"}

    def __init__(self, pc_input):

        self.pc_input = pc_input

    def navigate(self, direction):

        if not isinstance(direction, str) or direction not in DIRECTIONS:
            return False

        return self.pc_input.press(
            self.KEY_FOR_DIRECTION.get(direction, direction)
        )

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
            # The hardware scan code goes with the key, as a real
            # keyboard sends it. Browser-based apps (Stremio is one)
            # read which physical key was pressed from it - with a
            # zero here they see a key press with no key identity.
            try:
                scan = user32.MapVirtualKeyW(event[1], _MAPVK_VK_TO_VSC)
            except (AttributeError, OSError):
                scan = 0

            slot.type = _INPUT_KEYBOARD
            slot.union.ki = _KeyboardInput(
                event[1], scan & 0xFFFF, event[2], 0, None
            )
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
        # Whether the pointer or the arrow keys were used last. OK
        # acts on whatever the person is steering with: the tile under
        # the pointer after the touchpad, the highlighted one after
        # the arrows. Richard, 2026-10-04: he moved the pointer onto a
        # Stremio tile, pressed OK, and nothing happened, because
        # Enter only acts on the keyboard highlight.
        self._pointer_last = False

    def key(self, direction):

        if not isinstance(direction, str) or direction not in KEYS:
            return False

        return self.press(direction)

    def press(self, name):
        """One of the six direction keys or a player-specific key.
        For navigators in this module, not for the phone's own
        requests - those go through key()/navigate()."""

        entry = (
            (KEYS.get(name) or _PLAYER_KEYS.get(name))
            if isinstance(name, str)
            else None
        )

        if entry is None:
            return False

        if name == "select" and self._pointer_last:
            return self.click("left")

        if name in _ARROWS:
            self._pointer_last = False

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

        self._pointer_last = True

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


class MediaKeyPauser:
    """Play/Pause for an app with no remote-control interface of its
    own (the Plex desktop app): the keyboard's Play/Pause media key."""

    def __init__(self, pc_input):

        self.pc_input = pc_input

    def toggle_pause(self):

        return self.pc_input.press("media_play_pause")

    def stop_playback(self):
        """The Stop media key. Same caveat as toggle_pause(): it
        reaches whichever app owns the media session, and Windows
        gives no sign of whether that app did anything with it."""

        if self.pc_input.press("media_stop"):
            return {"ok": True, "message": "Stop was sent to the player."}

        return {
            "ok": False,
            "message": "StreamGaffer could not send the Stop key.",
        }


pc_input = PcInput()
stremio_navigator = StremioNavigator(pc_input)
media_key_pauser = MediaKeyPauser(pc_input)
