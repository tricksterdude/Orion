"""Manual probe: read the real, configured Denon/Marantz receiver's
current volume, nudge it up by 1dB, confirm the change landed, then
put it back exactly where it started.

Not an automated test - requires a real Denon/Marantz receiver already
configured in Setup and reachable on the network. Run by hand while
verifying the mobile app's new volume control, same as
scripts/potplayer_protocol_probe.py.
"""

from app.receivers.manager import ReceiverManager


manager = ReceiverManager()
receiver = manager.configured()

if receiver is None:
    raise RuntimeError(
        "No receiver is configured in Setup - configure one first."
    )

print("=" * 60)
print("DENON/MARANTZ VOLUME CONTROL PROBE")
print("=" * 60)
print()

status = receiver.status()

print("Adapter:", status.adapter)
print("Current volume:", status.volume_db, "dB")
print()

if status.volume_db is None:
    raise RuntimeError(
        "The receiver did not report a current volume - can't safely "
        "nudge it without knowing the starting point."
    )

original = status.volume_db
target = round(original + 1.0, 1)

print(f"Setting volume to {target} dB...")
receiver.set_volume(target)

confirmed = receiver.status()
print("Receiver now reports:", confirmed.volume_db, "dB")
print()

if confirmed.volume_db == target:
    print("Change confirmed - volume control is working.")
else:
    print(
        "WARNING: the receiver's reported volume doesn't match what "
        "was requested - something's off."
    )

print()
print(f"Restoring original volume ({original} dB)...")
receiver.set_volume(original)

restored = receiver.status()
print("Receiver now reports:", restored.volume_db, "dB")
