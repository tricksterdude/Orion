import time

from app.player_capabilities import (
    PlayerCapability,
    PlayerCapabilityRegistry,
)


print("=" * 60)
print("PLAYER CAPABILITY REGISTRY TEST")
print("=" * 60)
print()


class Player:

    def __init__(self, status, message):

        self.current_status = status
        self.message = message
        self.launches = 0

    def status(self):

        return dict(self.current_status)

    def launch(self):

        self.launches += 1
        return {"ok": True, "message": self.message}


stremio = Player(
    {
        "state": "unavailable",
        "ready": False,
        "can_launch": False,
    },
    "Stremio launched.",
)
nuvio = Player(
    {
        "state": "stopped",
        "installed": True,
        "running": False,
        "can_launch": True,
    },
    "Nuvio launched.",
)

registry = PlayerCapabilityRegistry.for_controllers(
    stremio=stremio,
    nuvio=nuvio,
)
players = registry.snapshot()

assert registry.profile_names() == (
    "Stremio",
    "Nuvio Desktop",
)
assert players[0]["available"] is False
assert players[1]["available"] is True
assert players[1]["provider"] == "Nuvio"
assert players[1]["launch_endpoint"] == (
    "home.nuvio_launch_route"
)
assert registry.replacement_profile("Stremio") == (
    "Nuvio Desktop"
)

print("✓ Setup choices and installed-player fallback share one catalog")

mpc_hc = Player(
    {
        "state": "setup_required",
        "installed": True,
        "running": False,
        "can_launch": True,
    },
    "MPC-HC launched.",
)
expanded_registry = PlayerCapabilityRegistry.for_controllers(
    stremio=stremio,
    nuvio=nuvio,
    mpc_hc=mpc_hc,
)
mpc_snapshot = expanded_registry.snapshot()[2]

assert mpc_snapshot["id"] == "mpc-hc"
assert mpc_snapshot["profile_name"] == "MPC-HC"
assert mpc_snapshot["provider"] == "MPC-HC"
assert mpc_snapshot["launch_endpoint"] == (
    "home.mpc_hc_launch_route"
)
assert expanded_registry.launch("mpc-hc")["ok"] is True

print("✓ MPC-HC uses the shared setup, homepage and launch catalogue")

mpc_be = Player(
    {
        "state": "not_connected",
        "installed": True,
        "running": False,
        "can_launch": True,
    },
    "MPC-BE launched.",
)
mpc_be_registry = PlayerCapabilityRegistry.for_controllers(
    stremio=stremio,
    nuvio=nuvio,
    mpc_be=mpc_be,
)
mpc_be_snapshot = mpc_be_registry.snapshot()[2]

assert mpc_be_snapshot["id"] == "mpc-be"
assert mpc_be_snapshot["profile_name"] == "MPC-BE"
assert mpc_be_snapshot["provider"] == "MPC-BE"
assert mpc_be_snapshot["launch_endpoint"] == (
    "home.mpc_be_launch_route"
)
assert mpc_be_registry.launch("mpc-be")["ok"] is True
assert mpc_be.launches == 1

print("✓ MPC-BE uses the same shared setup, homepage and launch catalogue")

catalog = registry.public_catalog()
assert catalog == [
    {
        "id": "stremio",
        "name": "Stremio",
        "available": False,
        "can_open": False,
        "running": False,
    },
    {
        "id": "nuvio",
        "name": "Nuvio",
        "available": True,
        "can_open": True,
        "running": False,
    },
]

nuvio.current_status["running"] = True
running_catalog = registry.public_catalog()
assert running_catalog[1]["running"] is True

nuvio.current_status["running"] = False

print("✓ The public catalog reports whether a player is actually running")

print("✓ Homepage and tray receive privacy-safe player capabilities")

# A player that is genuinely running but never sets an explicit "running"
# key in its own status() (Stremio's restart_required branch does exactly
# this) must still be openable - can_open used to read the raw status dict
# key directly instead of the already-computed running value above, so a
# running player with no "running" key reported can_open=False even though
# running=True, hiding its launch button entirely on the mobile app.
# The registry looks again at what is installed before every snapshot, so a
# player installed while StreamGaffer runs is noticed at once. A failing
# refresh must never break the snapshot.
refreshes = []


def refresh_hook():
    refreshes.append(1)


refreshing = PlayerCapabilityRegistry.for_controllers(
    stremio=Player({"state": "stopped", "installed": True}, "ok"),
    nuvio=Player({"state": "stopped", "installed": True}, "ok"),
    refresh=refresh_hook,
)
refreshing.snapshot()
refreshing.public_catalog()
assert len(refreshes) == 2


def broken_refresh():
    raise RuntimeError("detection failed")


survives = PlayerCapabilityRegistry.for_controllers(
    stremio=Player({"state": "stopped", "installed": True}, "ok"),
    nuvio=Player({"state": "stopped", "installed": True}, "ok"),
    refresh=broken_refresh,
)
assert len(survives.snapshot()) == 2
print("? The player list looks at what is installed before every snapshot, "
      "and a failing look never breaks it")

restart_required_running = Player(
    {
        "state": "restart_required",
        "installed": True,
        "ready": False,
        "can_launch": False,
    },
    "Stremio launched.",
)
restart_required_registry = PlayerCapabilityRegistry.for_controllers(
    stremio=restart_required_running,
    nuvio=nuvio,
)
restart_required_snapshot = restart_required_registry.snapshot()[0]

assert restart_required_snapshot["running"] is True
assert restart_required_snapshot["can_open"] is True

print(
    "✓ A running player with no explicit \"running\" key in its status "
    "still reports can_open=True, not hidden by a stale raw-key read"
)

assert registry.launch("nuvio")["ok"] is True
assert nuvio.launches == 1

try:
    registry.launch("unknown")
except KeyError:
    pass
else:
    raise AssertionError("Unknown players must fail closed")

print("✓ Launch dispatch is shared and unknown players fail closed")


def unavailable_status():

    raise OSError("private local failure")


safe_registry = PlayerCapabilityRegistry(
    (
        PlayerCapability(
            identifier="safe",
            name="Safe Player",
            profile_name="Safe Player",
            provider=None,
            launch_endpoint="home.safe",
            status=unavailable_status,
        ),
    )
)
safe_status = safe_registry.snapshot()[0]
assert safe_status["available"] is False
assert "private local failure" not in safe_status["message"]

print("✓ Detection failures remain safe and do not expose local details")


def slow_status(delay):
    def read_status():
        time.sleep(delay)
        return {
            "state": "unavailable",
            "ready": False,
            "can_launch": False,
        }

    return read_status


SLOW_PLAYER_COUNT = 5
SLOW_PLAYER_DELAY = 0.2

slow_registry = PlayerCapabilityRegistry(
    tuple(
        PlayerCapability(
            identifier=f"slow-{index}",
            name=f"Slow Player {index}",
            profile_name=f"Slow Player {index}",
            provider=None,
            launch_endpoint="home.slow",
            status=slow_status(SLOW_PLAYER_DELAY),
        )
        for index in range(SLOW_PLAYER_COUNT)
    )
)

slow_start = time.monotonic()
slow_snapshot = slow_registry.snapshot()
slow_elapsed = time.monotonic() - slow_start

assert len(slow_snapshot) == SLOW_PLAYER_COUNT
assert slow_elapsed < SLOW_PLAYER_COUNT * SLOW_PLAYER_DELAY

print(
    "✓ snapshot() checks every player at once, not one after another "
    f"- {SLOW_PLAYER_COUNT} players each taking {SLOW_PLAYER_DELAY}s "
    f"finished in {slow_elapsed:.3f}s, not "
    f"{SLOW_PLAYER_COUNT * SLOW_PLAYER_DELAY}s+ - found live "
    "2026-10-02 that doing these one after another was a real, "
    "meaningful contributor to the mobile apps' Quick Launch menu "
    "taking several seconds to load"
)

print()
print("✓ Player capability registry test passed")
