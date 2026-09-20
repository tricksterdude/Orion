from pathlib import Path
from tempfile import TemporaryDirectory

from app.display.mode import DisplayMode
from app.display.restore import DisplayRestore


print("=" * 60)
print("DISPLAY HANDOVER TEST")
print("=" * 60)
print()


desktop = DisplayMode(3840, 2160, 120, 32)
cinema = DisplayMode(3840, 2160, 23, 32)


class FakeAdapter:

    def __init__(self):

        self.mode = cinema

    def current_mode(self):

        return self.mode


class FakeSwitcher:

    def __init__(
        self,
        adapter,
        fail_on=None,
        supported=True,
    ):

        self.adapter = adapter
        self.fail_on = fail_on
        self.supported = supported
        self.switches = []

    def can_switch(self, target):

        return self.supported

    def switch(self, target):

        self.switches.append(target)

        if target == self.fail_on:

            return False

        self.adapter.mode = target
        return True


with TemporaryDirectory() as directory:

    adapter = FakeAdapter()
    switcher = FakeSwitcher(adapter)
    delays = []
    checkpoint = Path(directory) / "display_recovery.json"
    restore = DisplayRestore(
        checkpoint_path=checkpoint,
        adapter=adapter,
        switcher=switcher,
        desktop_refresh=120,
        sleeper=delays.append,
    )
    restore.original = desktop
    restore._write_checkpoint(desktop)

    assert restore.reconnect() is True
    assert switcher.switches == [desktop, cinema]
    assert adapter.mode == cinema
    assert delays == [1.0]
    assert checkpoint.is_file()
    assert restore.original == desktop

    print("✓ HDMI handover returns through the saved desktop mode")
    print("✓ Recovery checkpoint remains available after reconnection")

    resumed = DisplayRestore(
        checkpoint_path=checkpoint,
        adapter=adapter,
        switcher=switcher,
        desktop_refresh=120,
        sleeper=lambda _: None,
    )
    retained = resumed.retain_pending()

    assert retained["status"] == "retained"
    assert retained["mode"]["refresh"] == 120
    assert resumed.original == desktop
    assert checkpoint.is_file()

    print("✓ Startup can retain a valid active-playback checkpoint")

    unsupported = DisplayRestore(
        checkpoint_path=checkpoint,
        adapter=adapter,
        switcher=FakeSwitcher(
            adapter,
            supported=False,
        ),
        desktop_refresh=120,
        sleeper=lambda _: None,
    )

    assert unsupported.retain_pending()[
        "status"
    ] == "failed"
    assert unsupported.original is None
    assert checkpoint.is_file()

    print("✓ Unsupported recovery modes fail closed")

    adapter.mode = cinema
    failed_switcher = FakeSwitcher(adapter, fail_on=cinema)
    failed = DisplayRestore(
        checkpoint_path=checkpoint,
        adapter=adapter,
        switcher=failed_switcher,
        desktop_refresh=120,
        sleeper=lambda _: None,
    )
    failed.original = desktop

    assert failed.reconnect() is False
    assert adapter.mode == desktop
    assert checkpoint.is_file()

    print("✓ Failed cinema return leaves the safe desktop mode active")

    owner_adapter = FakeAdapter()
    owner_switcher = FakeSwitcher(owner_adapter)
    owner_checkpoint = Path(directory) / "player_owned_display.json"
    player_owned = DisplayRestore(
        checkpoint_path=owner_checkpoint,
        adapter=owner_adapter,
        switcher=owner_switcher,
        desktop_refresh=120,
        sleeper=lambda _: None,
    )
    player_owned.original = desktop
    player_owned._write_checkpoint(desktop)

    assert player_owned.release() is True
    assert player_owned.original is None
    assert not owner_checkpoint.exists()
    assert owner_switcher.switches == []

    print(
        "✓ A player-owned display lifecycle releases the checkpoint "
        "without switching Windows"
    )

print()
print("✓ Display handover test passed")
