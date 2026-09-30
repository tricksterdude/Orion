from app.cinema.engine import CinemaEngine
from app.display.mode import DisplayMode


print("=" * 60)
print("LG C3 NATIVE REFRESH AND QMS-AWARE SWITCHING TEST")
print("=" * 60)
print()


class FakeAdapter:

    def __init__(self, refresh):
        self.mode = DisplayMode(3840, 2160, refresh, 32)

    def current_mode(self):
        return self.mode


class FakeSwitcher:

    def __init__(self):
        self.events = []

    def can_switch(self, target):
        self.events.append(("supported", target.refresh))
        return target.refresh in {23, 24, 25, 29, 30, 50, 59, 60}

    def test_switch(self, target):
        self.events.append(("tested", target.refresh))
        return True

    def switch(self, target):
        self.events.append(("switched", target.refresh))
        return True


for fps, expected in (
    (23.976, 23),
    (24.0, 24),
    (25.0, 25),
    (29.97, 29),
    (30.0, 30),
    (50.0, 50),
    (59.94, 59),
    (60.0, 60),
):
    switcher = FakeSwitcher()
    engine = CinemaEngine(
        adapter=FakeAdapter(120),
        switcher=switcher,
    )
    result = engine.analyse(fps)

    assert result["target"].refresh == expected
    assert result["native_rate"] is True
    assert result["refresh_only"] is True
    assert result["qms_candidate"] is True
    assert switcher.events == [
        ("supported", expected),
        ("tested", expected),
    ]
    assert engine.activate(result) is True
    assert switcher.events[-1] == ("switched", expected)

print("✓ Every recognised stream leaves 120 Hz for its native rate")
print("✓ Resolution and bit depth remain unchanged for possible QMS")

switcher = FakeSwitcher()
engine = CinemaEngine(
    adapter=FakeAdapter(23),
    switcher=switcher,
)
already_native = engine.analyse(23.976)

assert already_native["target"].refresh == 23
assert already_native["supported"] is True
assert already_native["switch_verified"] is True
assert already_native["refresh_only"] is False
assert already_native["qms_candidate"] is False
assert switcher.events == []

print("✓ Same-rate episode handovers do not request another mode test")

switcher = FakeSwitcher()
engine = CinemaEngine(
    adapter=FakeAdapter(120),
    switcher=switcher,
)
unknown = engine.analyse(47.952)

assert unknown["target"] is None
assert unknown["supported"] is False
assert unknown["switch_verified"] is False
assert unknown["reason"] == "unsupported_fps"
assert unknown["qms_candidate"] is False
assert switcher.events == []

print("✓ Unclear frame rates cannot trigger an unsafe guessed switch")
print()
print("✓ LG C3 native refresh and QMS-aware switching test passed")
