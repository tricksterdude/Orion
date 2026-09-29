import json

import websocket

from app.televisions.base import (
    TelevisionConfigurationError,
    TelevisionUnavailableError,
)
from app.televisions.lg_webos import LGWebOSTelevision


print("=" * 60)
print("LG WEBOS READ-ONLY TELEVISION TEST")
print("=" * 60)
print()


class FakeConnection:

    def __init__(self, responses):
        self.responses = [json.dumps(response) for response in responses]
        self.sent = []
        self.timeout = None
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def settimeout(self, timeout):
        self.timeout = timeout

    def send(self, payload):
        self.sent.append(json.loads(payload))

    def recv(self):
        return self.responses.pop(0)

    def close(self):
        self.closed = True


pair_connection = FakeConnection(
    [
        {
            "id": "register_0",
            "type": "registered",
            "payload": {"client-key": "safe-client-key-123"},
        }
    ]
)
pair_adapter = LGWebOSTelevision(
    "192.168.1.40",
    connection_factory=lambda *_args, **_kwargs: pair_connection,
)

assert pair_adapter.pair() == "safe-client-key-123"
assert pair_connection.closed is True
registration = pair_connection.sent[0]
permissions = registration["payload"]["manifest"]["permissions"]
assert permissions
assert all(permission.startswith("READ_") for permission in permissions)
assert not any(
    word in json.dumps(registration)
    for word in ("CONTROL_POWER", "WRITE_SETTINGS", "LAUNCH")
)

print("✓ Pairing requests read-only permissions only")

assert registration["payload"]["forcePairing"] is True

print(
    "✓ pair() forces a fresh on-screen Allow prompt (forcePairing: true) - "
    "confirmed live (2026-09-29) that without this, webOS silently "
    "re-approved a first-time pairing for an app identity it already "
    "trusted from an earlier desktop pairing, instead of genuinely "
    "blocking for a new Allow press"
)


status_connection = FakeConnection(
    [
        {
            "id": "register_0",
            "type": "registered",
            "payload": {"client-key": "safe-client-key-123"},
        },
        {
            "id": "read_power",
            "type": "response",
            "payload": {"state": "Active"},
        },
        {
            "id": "read_app",
            "type": "response",
            "payload": {"appId": "com.webos.app.hdmi2"},
        },
        {
            "id": "read_system",
            "type": "response",
            "payload": {"modelName": "LG OLED C3"},
        },
        {
            "id": "read_picture",
            "type": "response",
            "payload": {"settings": {"pictureMode": "cinema"}},
        },
    ]
)
status_adapter = LGWebOSTelevision(
    "192.168.1.40",
    connection_factory=lambda *_args, **_kwargs: status_connection,
)
status = status_adapter.status("safe-client-key-123").as_dict()
assert status_connection.closed is True

requests = [
    message
    for message in status_connection.sent
    if message.get("type") == "request"
]
assert {request["uri"] for request in requests} == set(
    LGWebOSTelevision.READ_ENDPOINTS.values()
)
assert status["model"] == "LG OLED C3"
assert status["power"] == "Active"
assert status["foreground_app"] == "HDMI 2"
assert status["picture_mode"] == "Cinema"
assert status["capabilities"]["control"] is False
assert status["output_verified"] is False
assert "host" not in status

print("✓ Status is useful, privacy-safe and never claims HDMI verification")

status_registration = status_connection.sent[0]
assert status_registration["payload"]["forcePairing"] is False

print(
    "✓ Routine status polling never forces a re-prompt (forcePairing: "
    "false) - only pair() itself does"
)


class TimeoutConnection:

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def settimeout(self, timeout):
        self.timeout = timeout

    def send(self, payload):
        pass

    def recv(self):
        raise websocket.WebSocketTimeoutException("timed out")

    def close(self):
        self.closed = True


timeout_adapter = LGWebOSTelevision(
    "192.168.1.40",
    connection_factory=lambda *_args, **_kwargs: TimeoutConnection(),
)
try:
    timeout_adapter.status("safe-client-key-123")
    raise AssertionError("Expected a timeout error")
except TelevisionUnavailableError as error:
    assert str(error) == "The LG television did not respond in time."

print("✓ A real network timeout is reported as a timeout, not garbled data")


class GarbledConnection:

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def settimeout(self, timeout):
        self.timeout = timeout

    def send(self, payload):
        pass

    def recv(self):
        return "not valid json"

    def close(self):
        self.closed = True


garbled_adapter = LGWebOSTelevision(
    "192.168.1.40",
    connection_factory=lambda *_args, **_kwargs: GarbledConnection(),
)
try:
    garbled_adapter.status("safe-client-key-123")
    raise AssertionError("Expected an unreadable-response error")
except TelevisionUnavailableError as error:
    assert str(error) == "The LG television returned an unreadable response."

print("✓ A genuinely unparseable response keeps its own distinct message")


for unsafe in (
    "https://192.168.1.40",
    "8.8.8.8",
    "television.example.com",
):
    try:
        LGWebOSTelevision.validate_host(unsafe)
        raise AssertionError("Unsafe television address was accepted")
    except TelevisionConfigurationError:
        pass

print("✓ Monitoring is restricted to local television addresses")
print()
print("✓ LG webOS read-only television test passed")
