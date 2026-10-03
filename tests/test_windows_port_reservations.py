import socket

from app.windows_port_reservations import (
    PORT_DENIED,
    PORT_FREE,
    PORT_IN_USE,
    PORT_RESERVED,
    PORT_UNKNOWN,
    WindowsPortReservations,
    loopback_port,
    parse_excluded_port_ranges,
)


print("=" * 60)
print("WINDOWS PORT RESERVATIONS TEST")
print("=" * 60)
print()

# The real output from Richard's PC on 2026-10-03, the morning MPC-HC
# stopped being detected.
REAL_NETSH = """
Protocol tcp Port Exclusion Ranges

Start Port    End Port
----------    --------
      2869        2869
      3500        3500     *
      3938        4037
      8096        8096     *
     13433       13532
     13533       13632
     32400       32400     *
     50000       50059     *

* - Administered port exclusions.
"""

ranges = parse_excluded_port_ranges(REAL_NETSH)

assert ranges == (
    (2869, 2869, False),
    (3500, 3500, True),
    (3938, 4037, False),
    (8096, 8096, True),
    (13433, 13532, False),
    (13533, 13632, False),
    (32400, 32400, True),
    (50000, 50059, True),
)

print(
    "✓ netsh's reserved ranges are read from the number rows alone, "
    "with the administered (*) ones marked"
)

GERMAN = """
Portausschlussbereiche für Protokoll "tcp"

Startport    Endport
----------    --------
     13533       13632
      8096        8096     *

* - Verwaltete Portausschlüsse.
"""

assert parse_excluded_port_ranges(GERMAN) == (
    (13533, 13632, False),
    (8096, 8096, True),
)
assert parse_excluded_port_ranges("") == ()
assert parse_excluded_port_ranges(None) == ()
assert parse_excluded_port_ranges("70000 70001\n500 400\n0 5") == ()

print(
    "✓ The reading does not depend on the Windows display language, "
    "and nonsense rows are ignored"
)


class FakeSocket:

    def __init__(self, outcomes, binds):
        self.outcomes = outcomes
        self.binds = binds
        self.closed = False

    def bind(self, address):
        self.binds.append(address)
        outcome = self.outcomes.get(address[1])

        if outcome is not None:
            raise outcome

    def close(self):
        self.closed = True


def windows_error(code):
    error = OSError(code, "refused")
    error.winerror = code
    return error


def build(outcomes=None, netsh=REAL_NETSH, clock=None):

    binds = []
    runs = []

    def run():
        runs.append(1)

        if isinstance(netsh, Exception):
            raise netsh

        return netsh

    reservations = WindowsPortReservations(
        socket_factory=lambda *_: FakeSocket(outcomes or {}, binds),
        run=run,
        clock=clock,
    )

    return reservations, binds, runs


reservations, binds, runs = build()

assert reservations.probe(24680) == PORT_FREE
assert binds == [("127.0.0.1", 24680)]
assert runs == []

print(
    "✓ A port that opens is free - and netsh is never run for it, so "
    "the check costs almost nothing on every status poll"
)

reservations, _binds, runs = build({13579: windows_error(10013)})

assert reservations.probe(13579) == PORT_RESERVED
assert reservations.is_reserved(13579) is True
assert len(runs) == 1

print(
    "✓ A port Windows refuses AND lists in one of its own ranges is "
    "reported as reserved by Windows - Richard's real case, MPC-HC's "
    "13579 inside 13533-13632"
)

reservations, _binds, _runs = build({9999: windows_error(10013)})

assert reservations.probe(9999) == PORT_DENIED
assert reservations.is_reserved(9999) is False

print(
    "✓ A refusal for a port Windows has NOT listed is not blamed on "
    "Windows"
)

reservations, _binds, _runs = build({8096: windows_error(10013)})

assert reservations.probe(8096) == PORT_DENIED

print(
    "✓ An administered (*) range is never called reserved-by-Windows "
    "- checked on Richard's PC, ordinary programs can still open "
    "those"
)

reservations, _binds, runs = build({13579: windows_error(10048)})

assert reservations.probe(13579) == PORT_IN_USE
assert reservations.is_reserved(13579) is False
assert runs == []

print(
    "✓ A port another program already has open is 'in use', not "
    "reserved - that is the player itself, working"
)

reservations, _binds, _runs = build({13579: OSError(99999, "odd")})

assert reservations.probe(13579) == PORT_UNKNOWN

reservations, _binds, _runs = build(
    {13579: windows_error(10013)}, netsh=OSError("no netsh")
)

assert reservations.probe(13579) == PORT_DENIED

print(
    "✓ An unrecognised error, or netsh itself failing, is never "
    "reported as reserved"
)

now = [100.0]
reservations, _binds, runs = build(
    {13579: windows_error(10013), 13580: windows_error(10013)},
    clock=lambda: now[0],
)

reservations.probe(13579)
reservations.probe(13580)
assert len(runs) == 1

now[0] += WindowsPortReservations.CACHE_SECONDS + 1
reservations.probe(13579)
assert len(runs) == 2

print(
    "✓ netsh's answer is reused for a minute, then refreshed - "
    "Windows only changes these at boot"
)

reservations, _binds, _runs = build()

assert reservations.suggest_port() == 24680
assert reservations.suggest_port(avoid=(24680,)) == 24681
assert reservations.suggest_port(avoid=(24680, None, "24681")) == 24682

print(
    "✓ A free port is suggested, skipping any the caller is already "
    "using for another player"
)

reservations, _binds, _runs = build(
    {24680: windows_error(10048), 24681: windows_error(10013)}
)

assert reservations.suggest_port() == 24682

reservations, _binds, _runs = build(netsh="     24680       24689\n")

assert reservations.suggest_port() == 24690

print(
    "✓ A suggestion is never a port that is in use, refused, or "
    "inside any range Windows lists"
)

reservations, _binds, _runs = build(netsh="     24000       25000\n")

assert reservations.suggest_port() is None

print("✓ With nothing free to suggest, None - never a guess")

# One real check against this machine, no fakes: a port held open by
# this test is 'in use', and a fresh one the system just handed out is
# free once released.
real = WindowsPortReservations()
holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
holder.bind(("127.0.0.1", 0))
holder.listen(1)
held_port = holder.getsockname()[1]

try:
    assert real.probe(held_port) == PORT_IN_USE
finally:
    holder.close()

assert real.probe(held_port) == PORT_FREE

print(
    "✓ Against the real network stack: a port held open reads as in "
    "use, and as free again once released"
)

assert loopback_port("http://localhost:8080") == 8080
assert loopback_port("http://127.0.0.1:8081") == 8081
assert loopback_port("http://LOCALHOST:8080/") == 8080
assert loopback_port("http://[::1]:8080") == 8080
assert loopback_port("http://localhost") == 80
assert loopback_port("https://localhost") == 443

for elsewhere in (
    "http://192.168.1.60:8080",
    "http://htpc.local:8080",
    "",
    None,
    "http://localhost:notaport",
):
    assert loopback_port(elsewhere) is None

print(
    "✓ Only an address on this PC itself yields a port to check - a "
    "player on another device, or a malformed address, yields none"
)

print()
print("✓ Windows port reservations test passed")
