from types import SimpleNamespace

from app.recovery.manager import PlaybackRecoveryManager


print("=" * 60)
print("PLAYBACK RECOVERY MANAGER TEST")
print("=" * 60)
print()


class FakeClock:

    def __init__(self):

        self.now = 0.0

    def __call__(self):

        return self.now

    def sleep(self, seconds):

        self.now += seconds


clock = FakeClock()
calls = []


def active_request():

    calls.append(clock())

    if len(calls) < 3:

        return None

    return SimpleNamespace(
        source="AIOStreams",
        fps=23.976,
    )


manager = PlaybackRecoveryManager(
    has_pending=lambda: True,
    next_playback=active_request,
    wait_seconds=1.0,
    clock=clock,
    sleeper=clock.sleep,
)

result = manager.recover()

assert result["status"] == "active"
assert result["request"].fps == 23.976
assert clock.now == 0.2

print("✓ Active playback is preferred over premature restoration")


clock = FakeClock()
manager = PlaybackRecoveryManager(
    has_pending=lambda: True,
    next_playback=lambda: None,
    wait_seconds=0.25,
    clock=clock,
    sleeper=clock.sleep,
)

result = manager.recover()

assert result == {
    "status": "restore",
    "request": None,
}
assert clock.now == 0.25

print("✓ Inactive playback falls back to checkpoint restoration")


sleeps = []
manager = PlaybackRecoveryManager(
    has_pending=lambda: False,
    next_playback=lambda: (_ for _ in ()).throw(
        AssertionError("Playback must not be queried without a checkpoint")
    ),
    sleeper=sleeps.append,
)

assert manager.recover() == {
    "status": "none",
    "request": None,
}
assert sleeps == []

print("✓ Ordinary startup remains immediate without recovery work")
print()
print("✓ Playback recovery manager test passed")
