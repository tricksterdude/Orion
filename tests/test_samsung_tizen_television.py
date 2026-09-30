import json

from app.televisions.base import (
    TelevisionConfigurationError,
    TelevisionPairingError,
    TelevisionUnavailableError,
)
from app.televisions.samsung_tizen import SamsungTizenTelevision


print("=" * 60)
print("SAMSUNG TIZEN READ-ONLY TELEVISION TEST")
print("=" * 60)
print()


class FakeConnection:

    def __init__(self, responses):
        self.responses = [json.dumps(response) for response in responses]
        self.timeout = None
        self.closed = False

    def settimeout(self, timeout):
        self.timeout = timeout

    def recv(self):
        return self.responses.pop(0)

    def close(self):
        self.closed = True


class FakeResponse:

    def __init__(self, status_code=200, document=None):
        self.status_code = status_code
        self._document = document

    def json(self):
        return self._document


class FakeRequestGet:

    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def __call__(self, url, timeout=None):
        self.calls.append({"url": url, "timeout": timeout})

        if self.error is not None:
            raise self.error

        return self.response


pair_connection = FakeConnection(
    [
        {"event": "ms.channel.connect", "data": {"token": "12345678"}},
    ]
)
pair_adapter = SamsungTizenTelevision(
    "192.168.1.50",
    connection_factory=lambda *_args, **_kwargs: pair_connection,
)

assert pair_adapter.pair() == "12345678"
assert pair_connection.closed is True

print(
    "✓ Pairing extracts the TV-generated 8-digit token from its own "
    "ms.channel.connect event"
)


ignored_first_connection = FakeConnection(
    [
        {"event": "ms.channel.clientConnect", "data": {}},
        {"event": "ms.channel.connect", "data": {"token": "87654321"}},
    ]
)
ignored_first_adapter = SamsungTizenTelevision(
    "192.168.1.50",
    connection_factory=lambda *_args, **_kwargs: ignored_first_connection,
)

assert ignored_first_adapter.pair() == "87654321"

print(
    "✓ Unrelated channel events (e.g. another client connecting) are "
    "skipped while waiting for our own connect event"
)


denied_connection = FakeConnection(
    [
        {"event": "ms.channel.unauthorized"},
    ]
)
denied_adapter = SamsungTizenTelevision(
    "192.168.1.50",
    connection_factory=lambda *_args, **_kwargs: denied_connection,
)

try:
    denied_adapter.pair()
    raise AssertionError("A denied pairing request was accepted")
except TelevisionPairingError:
    pass

assert denied_connection.closed is True

print(
    "✓ A denied on-screen prompt (ms.channel.unauthorized) is a real "
    "pairing failure, not silently accepted"
)


bad_token_connection = FakeConnection(
    [
        {"event": "ms.channel.connect", "data": {"token": "not-a-token"}},
    ]
)
bad_token_adapter = SamsungTizenTelevision(
    "192.168.1.50",
    connection_factory=lambda *_args, **_kwargs: bad_token_connection,
)

try:
    bad_token_adapter.pair()
    raise AssertionError("A malformed token was accepted")
except TelevisionPairingError:
    pass

print(
    "✓ A token that isn't the TV's own numeric format is never accepted"
)


unconfigured_adapter = SamsungTizenTelevision("192.168.1.50")

try:
    unconfigured_adapter.status(None)
    raise AssertionError("Status was read without pairing first")
except TelevisionUnavailableError:
    pass

print("✓ Status refuses to run before the television is paired")


accepted_token_connection = FakeConnection(
    [
        {"event": "ms.channel.connect", "data": {"token": "12345678"}},
    ]
)
on_adapter = SamsungTizenTelevision(
    "192.168.1.50",
    connection_factory=(
        lambda *_args, **_kwargs: accepted_token_connection
    ),
    request_get=FakeRequestGet(
        response=FakeResponse(
            document={
                "device": {
                    "modelName": "QN70H",
                    "name": "[TV] Living Room",
                }
            }
        )
    ),
)
on_status = on_adapter.status("12345678").as_dict()

assert on_status["power"] is None
assert on_status["model"] == "QN70H"
assert on_status["available"] is True
assert on_status["capabilities"]["power_state"] is False
assert on_status["capabilities"]["foreground_app"] is False
assert on_status["capabilities"]["control"] is False
assert "host" not in on_status
assert accepted_token_connection.closed is True

print(
    "✓ A reachable television reports its real model, with no power-state "
    "claim (confirmed live: this TV stays network-reachable even when "
    "genuinely off, so reachability can't be trusted as a power signal) "
    "and no control or foreground-app claim Samsung can't back up either"
)


unreachable_adapter = SamsungTizenTelevision(
    "192.168.1.50",
    connection_factory=(
        lambda *_args, **_kwargs: FakeConnection(
            [{"event": "ms.channel.connect", "data": {"token": "12345678"}}]
        )
    ),
    request_get=FakeRequestGet(error=OSError("connection refused")),
)

try:
    unreachable_adapter.status("12345678")
    raise AssertionError(
        "An unreachable television was treated as a valid status"
    )
except TelevisionUnavailableError:
    pass

print(
    "✓ An unreachable television is a genuine monitoring failure - "
    "confirmed live that reachability doesn't indicate power state here, "
    "so it's no longer read as a safe 'off' state"
)


malformed_adapter = SamsungTizenTelevision(
    "192.168.1.50",
    connection_factory=(
        lambda *_args, **_kwargs: FakeConnection(
            [{"event": "ms.channel.connect", "data": {"token": "12345678"}}]
        )
    ),
    request_get=FakeRequestGet(
        response=FakeResponse(status_code=500, document=None)
    ),
)

try:
    malformed_adapter.status("12345678")
    raise AssertionError("A non-200 response was treated as a valid status")
except TelevisionUnavailableError:
    pass

print("✓ A non-200 response is treated the same way as unreachable")


rejected_token_connection = FakeConnection(
    [
        {"event": "ms.channel.unauthorized"},
    ]
)
rejected_token_adapter = SamsungTizenTelevision(
    "192.168.1.50",
    connection_factory=(
        lambda *_args, **_kwargs: rejected_token_connection
    ),
    request_get=FakeRequestGet(
        response=FakeResponse(
            document={"device": {"modelName": "QN70H"}}
        )
    ),
)

try:
    rejected_token_adapter.status("12345678")
    raise AssertionError(
        "A token the television no longer accepts was treated as a "
        "valid status"
    )
except TelevisionUnavailableError as error:
    assert "pair it again" in str(error)

assert rejected_token_connection.closed is True

print(
    "✓ status() actually re-verifies the saved token against the "
    "television instead of just checking one was ever saved - a "
    "token the TV has since forgotten (re-paired with something "
    "else, factory reset) is reported plainly rather than silently "
    "treated as still paired"
)


for unsafe in (
    "https://192.168.1.50",
    "8.8.8.8",
    "television.example.com",
):
    try:
        SamsungTizenTelevision.validate_host(unsafe)
        raise AssertionError("Unsafe television address was accepted")
    except TelevisionConfigurationError:
        pass

print("✓ Monitoring is restricted to local television addresses")
print()
print("✓ Samsung Tizen read-only television test passed")
