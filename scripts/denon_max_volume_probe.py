"""Manual probe: set the real, configured Denon/Marantz receiver to
19.0dB (the top of the range set_volume() allows) and report exactly
what the receiver reports back afterward, then restore the original
level.

Not an automated test - requires a real Denon/Marantz receiver already
configured in Setup and reachable on the network. Run by hand while
debugging the reported "jumps to 0.5dB near max volume" issue, same as
scripts/denon_volume_probe.py.
"""

from app.receivers.manager import ReceiverManager


manager = ReceiverManager()
receiver = manager.configured()

if receiver is None:
    raise RuntimeError(
        "No receiver is configured in Setup - configure one first."
    )

print("=" * 60)
print("DENON/MARANTZ MAX VOLUME PROBE")
print("=" * 60)
print()

status = receiver.status()
original = status.volume_db

print("Current volume:", original, "dB")

if original is None:
    raise RuntimeError(
        "The receiver did not report a current volume - can't safely "
        "test without knowing the starting point."
    )

print()
print("Setting volume to 19.0 dB...")
receiver.set_volume(19.0)

confirmed = receiver.status()
print("Receiver now reports:", confirmed.volume_db, "dB")
print()

if confirmed.volume_db == 19.0:
    print("Matches exactly - the receiver accepted 19.0dB cleanly.")
else:
    print(
        f"MISMATCH: requested 19.0dB, receiver reports "
        f"{confirmed.volume_db}dB instead."
    )

print()
print(f"Restoring original volume ({original} dB)...")
receiver.set_volume(original)

restored = receiver.status()
print("Receiver now reports:", restored.volume_db, "dB")
