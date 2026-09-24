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


on_adapter = SamsungTizenTelevision(
    "192.168.1.50",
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

assert on_status["power"] == "on"
assert on_status["model"] == "QN70H"
assert on_status["available"] is True
assert on_status["capabilities"]["foreground_app"] is False
assert on_status["capabilities"]["control"] is False
assert "host" not in on_status

print(
    "✓ A reachable television reports 'on' and its real model, with no "
    "control capability and no foreground-app claim Samsung can't back up"
)


off_adapter = SamsungTizenTelevision(
    "192.168.1.50",
    request_get=FakeRequestGet(error=OSError("connection refused")),
)
off_status = off_adapter.status("12345678").as_dict()

assert off_status["power"] == "off"
assert off_status["available"] is True
assert off_status["model"] is None

print(
    "✓ An unreachable television is treated as genuinely off (the "
    "expected state for this adapter), not a monitoring failure"
)


malformed_adapter = SamsungTizenTelevision(
    "192.168.1.50",
    request_get=FakeRequestGet(
        response=FakeResponse(status_code=500, document=None)
    ),
)
malformed_status = malformed_adapter.status("12345678").as_dict()
assert malformed_status["power"] == "off"

print("✓ A non-200 response is treated the same safe way as unreachable")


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
