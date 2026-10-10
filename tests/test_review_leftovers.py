"""Small fixes from the 10 October code review: a Rotel input cannot be a
command word, a dead legacy push token stays gone, the cinema state monitor
names the real player, and the mpv helper asks Windows which file it is."""

from pathlib import Path
from types import SimpleNamespace

from app.push_notifications import (
    PushNotifier,
    PushSendError,
)
from app.receivers.base import ReceiverConfigurationError
from app.receivers.rotel import RotelReceiver
from app.secure_settings import SecureSettingsStore


# ---- B8: Rotel ----------------------------------------------------------

for good in ("cd", "video3", "usb", "bluetooth", "bal_xlr", "phono", "coax1"):
    assert RotelReceiver.validate_input(good) == good, good

for bad in (
    "power_off", "power_on", "mute_on", "volume_down", "vol_up",
    "bass_up", "treble_down", "dimmer_toggle", "get_status", "POWER_OFF",
):
    try:
        RotelReceiver.validate_input(bad)
        raise AssertionError(f"{bad} was accepted as an input")
    except ReceiverConfigurationError:
        pass

print("✓ A Rotel input name cannot be a power, mute, volume or other "
      "command word")


# ---- B6: dead legacy push token ----------------------------------------

class MemoryStore:

    def __init__(self):
        self.values = {}

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value

    def delete(self, key):
        return self.values.pop(key, None) is not None


store = MemoryStore()
store.values[SecureSettingsStore.MOBILE_PUSH_TOKEN] = "legacy-dead-token"
notifier = PushNotifier(secure_settings=store)

assert [d["fcm_token"] for d in notifier._load_devices()] == [
    "legacy-dead-token"
]

# While it is alive the old slot is still left alone.
assert store.get(SecureSettingsStore.MOBILE_PUSH_TOKEN) == "legacy-dead-token"


def dead_send(token, title, body, platform="android", data=None):
    raise PushSendError("gone", fcm_status="UNREGISTERED")


notifier.send = dead_send

try:
    notifier.broadcast("t", "b")
except Exception:
    pass

assert store.get(SecureSettingsStore.MOBILE_PUSH_TOKEN) is None
assert notifier._load_devices() == []

print("✓ A legacy push token FCM reports as dead is forgotten and does "
      "not come back on the next load")

store = MemoryStore()
store.values[SecureSettingsStore.MOBILE_PUSH_TOKEN] = "legacy-flaky-token"
notifier = PushNotifier(secure_settings=store)


def flaky_send(token, title, body, platform="android", data=None):
    raise PushSendError("network", fcm_status=None)


notifier.send = flaky_send

try:
    notifier.broadcast("t", "b")
except Exception:
    pass

assert store.get(SecureSettingsStore.MOBILE_PUSH_TOKEN) == "legacy-flaky-token"

print("✓ A temporary failure keeps the legacy token")


# ---- B10: state monitor label -------------------------------------------

source = Path("app/cinema/state_monitor.py").read_text(encoding="utf-8")
assert 'player = "Emby" if player == "Emby" else "Kodi"' not in source
assert 'player = str(player or "").strip() or "Kodi"' in source

print("✓ The state monitor shows the real player name, not Kodi")


# ---- A3: mpv helper identifies its own file ------------------------------

helper = Path("scripts/mpv_elevation_helper.py").read_text(encoding="utf-8")
assert "current_executable_path()" in helper
assert "ensure_protected_copy(\n                sys.executable" not in helper
assert "sys.executable, HELPER_EXECUTABLE_NAME" not in helper

print("✓ The mpv helper asks Windows which file it is, not sys.executable")

print()
print("✓ Review leftovers test passed")
