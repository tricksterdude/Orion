"""The phone's D-pad and pointer for this PC (app/pc_input.py). The
sender is a fake - no key is pressed and the real pointer never
moves."""

from app.kodi_controller import KodiController
from app.pc_input import (
    DIRECTIONS,
    KEYS,
    MAX_MOVE,
    MAX_SCROLL,
    MediaKeyPauser,
    PcInput,
    StremioNavigator,
)


sent = []


def record(events):
    sent.append(list(events))
    return True


pc = PcInput(send=record)

# ---- Keys ---------------------------------------------------------------

assert set(KEYS) == {"up", "down", "left", "right", "select", "back"}

for direction, code, flags in (
    ("up", 0x26, 1),
    ("down", 0x28, 1),
    ("left", 0x25, 1),
    ("right", 0x27, 1),
    ("select", 0x0D, 0),
    ("back", 0x1B, 0),
):
    sent.clear()

    assert pc.key(direction) is True
    # Pressed, then released (0x2 is "key up").
    assert sent == [[("key", code, flags), ("key", code, flags | 2)]]

sent.clear()

for unknown in ("home", "a", "", None, "UP", 38):
    assert pc.key(unknown) is False

assert sent == []
assert pc.navigate("up") is True

print(
    "✓ Six keys only - the arrows, Enter and Escape - each pressed "
    "and released; nothing else, so no text can ever be typed"
)

# ---- Stremio's own Back key -----------------------------------------------

assert DIRECTIONS == {"up", "down", "left", "right", "select", "back"}

sent.clear()
stremio = StremioNavigator(pc)

assert stremio.navigate("back") is True
# Backspace (0x08), pressed and released - Stremio's go-back key.
assert sent == [[("key", 0x08, 0), ("key", 0x08, 2)]]

sent.clear()

assert stremio.navigate("select") is True
assert stremio.navigate("up") is True
assert sent == [
    [("key", 0x0D, 0), ("key", 0x0D, 2)],
    [("key", 0x26, 1), ("key", 0x26, 3)],
]

sent.clear()

for unknown in ("backspace", "home", "", None, 8, ["back"]):
    assert stremio.navigate(unknown) is False

# The plain keyboard and the phone's own route never get Backspace.
assert pc.key("backspace") is False
assert pc.navigate("backspace") is False
assert pc.press(["up"]) is False
assert sent == []

print(
    "✓ In Stremio, Back presses Backspace (its own go-back key) and "
    "OK presses Enter; Backspace cannot be asked for by name"
)

# ---- Pointer ------------------------------------------------------------

sent.clear()

assert pc.move(12, -7) is True
assert sent == [[("mouse", 12, -7, 0, 0x0001)]]

sent.clear()

assert pc.move(99999, -99999) is True
assert sent == [[("mouse", MAX_MOVE, -MAX_MOVE, 0, 0x0001)]]

sent.clear()

assert pc.move(0, 0) is True
assert pc.move(3.9, -3.9) is True
assert sent == [[("mouse", 3, -3, 0, 0x0001)]]

sent.clear()

for dx, dy in (("5", 1), (None, 1), (1, None), (True, 1), (float("nan"), 1)):
    assert pc.move(dx, dy) is False

assert sent == []

print(
    "✓ The pointer moves by the amount asked, never further than "
    "one request allows, and refuses anything that is not a number"
)

# ---- OK follows whatever was used last ------------------------------------

follow = PcInput(send=record)
enter = [("key", 0x0D, 0), ("key", 0x0D, 2)]
left_click = [("mouse", 0, 0, 0, 0x0002), ("mouse", 0, 0, 0, 0x0004)]
sent.clear()

assert follow.key("select") is True
assert sent == [enter]

sent.clear()
follow.move(40, 0)
sent.clear()

assert follow.key("select") is True
assert follow.key("select") is True
assert sent == [left_click, left_click]

sent.clear()
follow.move(0, 0)
follow.key("back")

assert follow.key("select") is True
assert sent[-1] == left_click

sent.clear()
follow.key("down")
sent.clear()

assert follow.key("select") is True
assert sent == [enter]

sent.clear()
follow.move(5, 5)
sent.clear()

assert StremioNavigator(follow).navigate("select") is True
assert sent == [left_click]

sent.clear()

print(
    "✓ OK clicks the tile under the pointer after the touchpad was "
    "used, and presses Enter on the highlighted one after the arrows"
)

assert pc.click() is True
assert pc.click("right") is True
assert sent == [
    [("mouse", 0, 0, 0, 0x0002), ("mouse", 0, 0, 0, 0x0004)],
    [("mouse", 0, 0, 0, 0x0008), ("mouse", 0, 0, 0, 0x0010)],
]

sent.clear()

assert pc.click("middle") is False
assert pc.click(None) is False
assert sent == []

print("✓ Left and right click press and release; no other button")

assert pc.scroll(2) is True
assert pc.scroll(-1) is True
assert pc.scroll(500) is True
assert sent == [
    [("mouse", 0, 0, 240, 0x0800)],
    [("mouse", 0, 0, (-120) & 0xFFFFFFFF, 0x0800)],
    [("mouse", 0, 0, MAX_SCROLL * 120, 0x0800)],
]

sent.clear()

assert pc.scroll(0) is True
assert pc.scroll(None) is False
assert pc.scroll("2") is False
assert sent == []

print("✓ Scrolling works both ways and is capped per request")

refused = PcInput(send=lambda events: False)

assert refused.key("up") is False
assert refused.move(1, 1) is False
assert refused.click() is False
assert refused.scroll(1) is False

print("✓ Windows refusing the input is reported, never hidden")

# ---- Kodi's own navigation ----------------------------------------------


class KodiCalls(KodiController):

    def __init__(self, answer):
        self.answer = answer
        self.methods = []

    def _call(self, method, params=None, timeout=None):
        self.methods.append(method)
        return self.answer


kodi = KodiCalls("OK")

for direction in ("up", "down", "left", "right", "select", "back"):
    assert kodi.navigate(direction) is True

assert kodi.methods == [
    "Input.Up", "Input.Down", "Input.Left", "Input.Right",
    "Input.Select", "Input.Back",
]
assert kodi.navigate("home") is False
assert len(kodi.methods) == 6
assert KodiCalls(None).navigate("up") is False

print(
    "✓ Kodi is driven through its own menu commands, and an "
    "unreachable Kodi reports failure"
)

sent.clear()

# Plex has no remote interface: Pause and Stop are the keyboard's
# media keys (0xB3 and 0xB2), which the phone cannot ask for by name.
assert MediaKeyPauser(pc).toggle_pause() is True
assert sent == [[("key", 0xB3, 0), ("key", 0xB3, 2)]]
sent.clear()
assert MediaKeyPauser(pc).stop_playback()["ok"] is True
assert sent == [[("key", 0xB2, 0), ("key", 0xB2, 2)]]
assert pc.key("media_play_pause") is False
assert pc.key("media_stop") is False

print("✓ Plex Pause and Stop press the media keys and nothing else")

print()
print("✓ PC input test passed")
