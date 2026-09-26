from app.televisions.base import (
    TelevisionConfigurationError,
    TelevisionPairingError,
    TelevisionUnavailableError,
)
from app.televisions.manager import TelevisionManager
from app.televisions.pjlink import PJLinkProjector


print("=" * 60)
print("PJLINK PROJECTOR READ-ONLY TELEVISION TEST")
print("=" * 60)
print()


class FakeConnection:
    """A fake PJLink TCP socket. `script` is a list of raw bytes chunks
    that recv() hands back in order - each entry may itself be split
    into multiple recv() calls to exercise the line reader's partial-
    read handling, since real TCP never guarantees message-sized
    reads."""

    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.sent = []
        self.closed = False
        self.timeout = None

    def settimeout(self, timeout):
        self.timeout = timeout

    def sendall(self, data):
        self.sent.append(data)

    def recv(self, size):
        if not self.chunks:
            return b""
        return self.chunks.pop(0)

    def close(self):
        self.closed = True


def line(text):
    return (text + "\r").encode("ascii")


no_auth_pair = FakeConnection(
    [
        line("PJLINK 0"),
        line("%1POWR=1"),
    ]
)
pair_adapter = PJLinkProjector(
    "192.168.1.80",
    connection_factory=lambda *_args, **_kwargs: no_auth_pair,
)
assert pair_adapter.pair() == PJLinkProjector.CONFIRMED_VALUE
assert no_auth_pair.sent == [b"%1POWR ?\r"]
assert no_auth_pair.closed is True

print(
    "✓ Pairing a no-password projector performs a real greeting + "
    "POWR round trip and stores a fixed, non-secret marker"
)


auth_pair = FakeConnection([line("PJLINK 1 498e4a67")])
auth_pair_adapter = PJLinkProjector(
    "192.168.1.80",
    connection_factory=lambda *_args, **_kwargs: auth_pair,
)
try:
    auth_pair_adapter.pair()
    raise AssertionError("A password-protected projector was paired")
except TelevisionPairingError:
    pass

print(
    "✓ A projector that asks for a PJLink password is refused with a "
    "clear error rather than guessed at - this adapter has no way to "
    "collect a password to prove"
)


split_status = FakeConnection(
    [
        b"PJLINK",
        b" 0\r%1POWR=1\r%1IN",
        b"F1=Epson\r%1INF2=EB-2247U\r%1NAME=Cinema Projector\r",
    ]
)
status_adapter = PJLinkProjector(
    "192.168.1.80",
    connection_factory=lambda *_args, **_kwargs: split_status,
)
status = status_adapter.status("confirmed").as_dict()

assert status["available"] is True
assert status["power"] == "on"
assert status["model"] == "Epson EB-2247U"
assert status["capabilities"]["power_state"] is True
assert status["capabilities"]["control"] is False

print(
    "✓ Status parses POWR/INF1/INF2/NAME correctly even when the "
    "projector's replies (and the greeting itself) arrive split "
    "across several TCP reads, including two replies landing in the "
    "same recv() call"
)


cooling_status = FakeConnection(
    [
        line("PJLINK 0"),
        line("%1POWR=2"),
        line("%1INF1=Epson"),
        line("%1INF2=EB-2247U"),
        line("%1NAME=Cinema Projector"),
    ]
)
cooling_adapter = PJLinkProjector(
    "192.168.1.80",
    connection_factory=lambda *_args, **_kwargs: cooling_status,
)
cooling_result = cooling_adapter.status("confirmed").as_dict()
assert cooling_result["power"] == "cooling"

print(
    "✓ PJLink's own documented POWR values (standby/on/cooling/"
    "warm-up) are mapped exactly, not guessed at"
)


mismatched = FakeConnection(
    [
        line("PJLINK 0"),
        line("%1INPT=11"),  # a reply to a different command than asked
    ]
)
mismatched_adapter = PJLinkProjector(
    "192.168.1.80",
    connection_factory=lambda *_args, **_kwargs: mismatched,
)
try:
    mismatched_adapter.status("confirmed")
    raise AssertionError("A mismatched reply was accepted as real data")
except TelevisionUnavailableError:
    pass

print(
    "✓ A reply whose own command code doesn't match what was just "
    "asked for (PJLink has no request/response ID to check instead) "
    "is treated as a real failure, not accepted positionally"
)


error_status = FakeConnection(
    [
        line("PJLINK 0"),
        line("%1POWR=ERR3"),
        line("%1INF1=Epson"),
        line("%1INF2=EB-2247U"),
        line("%1NAME=Cinema Projector"),
    ]
)
error_adapter = PJLinkProjector(
    "192.168.1.80",
    connection_factory=lambda *_args, **_kwargs: error_status,
)
error_result = error_adapter.status("confirmed").as_dict()
assert error_result["available"] is True
assert error_result["power"] is None

print(
    "✓ A documented ERR response (e.g. ERR3 - unavailable right now) "
    "to one query leaves that one field unknown rather than failing "
    "the whole status check or guessing a value"
)


auth_status = FakeConnection([line("PJLINK 1 498e4a67")])
auth_status_adapter = PJLinkProjector(
    "192.168.1.80",
    connection_factory=lambda *_args, **_kwargs: auth_status,
)
try:
    auth_status_adapter.status("confirmed")
    raise AssertionError("A now-password-protected projector was read")
except TelevisionUnavailableError:
    pass

print(
    "✓ A projector that starts asking for a password after it was "
    "paired is a genuine monitoring failure, not silently skipped"
)


bad_password = FakeConnection(
    [
        line("PJLINK 0"),
        line("PJLINK ERRA"),
    ]
)
bad_password_adapter = PJLinkProjector(
    "192.168.1.80",
    connection_factory=lambda *_args, **_kwargs: bad_password,
)
try:
    bad_password_adapter.pair()
    raise AssertionError("An ERRA authorization error was accepted")
except TelevisionPairingError:
    pass

print(
    "✓ The spec's own PJLINK ERRA authorization-error reply (a "
    "different shape than a normal %1CMD=ERRx reply) is recognized "
    "and refused rather than falling through to a parse failure"
)


unpaired_adapter = PJLinkProjector("192.168.1.80")
try:
    unpaired_adapter.status(None)
    raise AssertionError("Status was read without pairing first")
except TelevisionUnavailableError:
    pass

print("✓ Status refuses to run before the projector is paired")


unreachable_adapter = PJLinkProjector(
    "192.168.1.80",
    connection_factory=lambda *_args, **_kwargs: (_ for _ in ()).throw(
        OSError("connection refused")
    ),
)
try:
    unreachable_adapter.status("confirmed")
    raise AssertionError("An unreachable projector was treated as valid")
except TelevisionUnavailableError:
    pass

print("✓ An unreachable projector is a genuine monitoring failure")


assert (
    PJLinkProjector._digest("498e4a67", "JBMIAProjectorLink")
    == "5d8409bc1c3fa39749434aa3a5c38682"
)

print(
    "✓ The MD5 challenge-response digest matches PJLink specification "
    "1.04's own worked example exactly"
)


try:
    PJLinkProjector("192.168.1.80", port="not-a-port")
    raise AssertionError("An invalid port was accepted")
except TelevisionConfigurationError:
    pass

print("✓ An invalid port is rejected at construction time")


for unsafe in (
    "https://192.168.1.80",
    "8.8.8.8",
    "projector.example.com",
):
    try:
        PJLinkProjector.validate_host(unsafe)
        raise AssertionError("Unsafe projector address was accepted")
    except TelevisionConfigurationError:
        pass

print("✓ Monitoring is restricted to local projector addresses")


assert (
    TelevisionManager.ADAPTERS[PJLinkProjector.adapter_id] is PJLinkProjector
)

print("✓ PJLink projector is registered with the television manager")
print()
print("✓ PJLink projector read-only television test passed")
