"""Manual probe: confirm StreamGaffer now reads the real, configured
Denon/Marantz receiver's own maximum volume (MVMAX) and refuses a
request above it cleanly, instead of silently sending a command the
receiver just ignores (the "bounces back near max" bug).

Not an automated test - requires a real Denon/Marantz receiver already
configured in Setup and reachable on the network. Run by hand to
confirm the fix, same as scripts/denon_volume_probe.py.
"""

from app.receivers.base import ReceiverControlError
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
print("Receiver's own configured maximum:", status.volume_max_db, "dB")

if original is None:
    raise RuntimeError(
        "The receiver did not report a current volume - can't safely "
        "test without knowing the starting point."
    )

if status.volume_max_db is None:
    print()
    print(
        "The receiver did not report a usable maximum - nothing "
        "further to confirm here."
    )
else:
    print()
    print("Requesting 19.0 dB (above the receiver's own maximum)...")

    try:
        receiver.set_volume(19.0)
        print(
            "UNEXPECTED: StreamGaffer sent the command instead of "
            "refusing it."
        )
    except ReceiverControlError as error:
        print("Refused, as expected:", error)

    unchanged = receiver.status()
    print("Receiver still reports:", unchanged.volume_db, "dB")

    if unchanged.volume_db != original:
        print(
            "UNEXPECTED: the volume moved even though the request "
            "was refused."
        )

    print()
    print(
        f"Requesting {status.volume_max_db} dB (exactly the "
        "receiver's own maximum)..."
    )
    receiver.set_volume(status.volume_max_db)

    confirmed = receiver.status()
    print("Receiver now reports:", confirmed.volume_db, "dB")

    if confirmed.volume_db == status.volume_max_db:
        print("Matches exactly - the receiver's own maximum works.")
    else:
        print(
            f"MISMATCH: requested {status.volume_max_db}dB, receiver "
            f"reports {confirmed.volume_db}dB instead."
        )

print()
print(f"Restoring original volume ({original} dB)...")
receiver.set_volume(original)

restored = receiver.status()
print("Receiver now reports:", restored.volume_db, "dB")
