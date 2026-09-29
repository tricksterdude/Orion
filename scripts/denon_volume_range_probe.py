"""Manual probe: ask the real, configured Denon/Marantz receiver for
its own reported volume range - the exact raw MV?/MVMAX lines it sends
back, unfiltered.

DenonMarantzReceiver's own status() already discards the MVMAX line
(it only validates plain-digit "MV" values, so "MVMAX 98" is silently
skipped) - this talks to the receiver directly over the raw socket to
see it. For working out the real min/max this specific receiver
supports, since the protocol's documented ceiling (raw 99 / 19.0dB)
may not be what any individual unit actually allows.

Not an automated test - requires a real Denon/Marantz receiver already
configured in Setup and reachable on the network. Run by hand, same as
scripts/denon_volume_probe.py.
"""

import socket

from app.receivers.manager import ReceiverManager


manager = ReceiverManager()
receiver = manager.configured()

if receiver is None:
    raise RuntimeError(
        "No receiver is configured in Setup - configure one first."
    )

print("=" * 60)
print("DENON/MARANTZ VOLUME RANGE PROBE")
print("=" * 60)
print()
print(f"Connecting to {receiver.host}:{receiver.port}...")
print()

with socket.create_connection(
    (receiver.host, receiver.port), timeout=2
) as connection:

    connection.settimeout(2)
    connection.sendall(b"MV?\r")

    chunks = []

    while True:
        try:
            chunk = connection.recv(4096)
        except socket.timeout:
            break
        if not chunk:
            break
        chunks.append(chunk)

payload = b"".join(chunks).decode("ascii", errors="ignore")

print("Raw response:")
print(repr(payload))
print()

for line in payload.replace("\n", "\r").split("\r"):
    line = line.strip()
    if line:
        print(" -", line)
