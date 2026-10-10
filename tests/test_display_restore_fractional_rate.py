"""A TV link at 59.94 Hz must not stop the display recovery checkpoint
from being saved (it used to fail the exact-match check against
Windows' whole-number mode list and switch display switching off)."""

from pathlib import Path
from tempfile import TemporaryDirectory

from app.display.mode import DisplayMode
from app.display.restore import DisplayRestore


desktop_60 = DisplayMode(3840, 2160, 60, 32)
desktop_59 = DisplayMode(3840, 2160, 59, 32)
other_size = DisplayMode(1920, 1080, 60, 32)
cinema = DisplayMode(3840, 2160, 23, 32)


class FakeAdapter:

    def __init__(self, modes, current):

        self.modes = modes
        self._current = current

    def current_mode(self):

        return self._current

    def available_modes(self):

        return list(self.modes)


class FakeSwitcher:

    def __init__(self, adapter):

        self.adapter = adapter

    def can_switch(self, target):

        return target in self.adapter.available_modes()


def make(directory, modes, refresh):

    adapter = FakeAdapter(modes, DisplayMode(3840, 2160, 23, 32))

    return DisplayRestore(
        checkpoint_path=Path(directory) / "display_recovery.json",
        adapter=adapter,
        switcher=FakeSwitcher(adapter),
        desktop_refresh=refresh,
        sleeper=lambda _: None,
    )


with TemporaryDirectory() as directory:

    restore = make(directory, [cinema, desktop_60, other_size], 59.94)
    assert restore.save() is True
    assert restore.original == desktop_60

    print("✓ 59.94 Hz is remembered as the listed 60 Hz mode")

with TemporaryDirectory() as directory:

    restore = make(directory, [cinema, desktop_59, desktop_60], 59.94)
    assert restore.save() is True
    assert restore.original == desktop_60

    print("✓ With 59 and 60 both listed, the nearer one wins")

with TemporaryDirectory() as directory:

    restore = make(directory, [cinema, desktop_60], 120)
    assert restore.save() is False
    assert restore.original is None

    print("✓ A rate nothing close is listed for still fails closed")

with TemporaryDirectory() as directory:

    restore = make(directory, [cinema, other_size], 59.94)
    assert restore.save() is False

    print("✓ A close rate at a different size is not used")

with TemporaryDirectory() as directory:

    restore = make(directory, [cinema, desktop_60], 60)
    assert restore.save() is True
    assert restore.original == desktop_60

    print("✓ An exact whole-number rate still works as before")

print()
print("✓ Display restore fractional rate test passed")
