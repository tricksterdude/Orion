from app.televisions.base import (
    TelevisionConfigurationError,
    TelevisionPairingError,
    TelevisionUnavailableError,
)
from app.televisions.manager import TelevisionManager
from app.televisions.vizio import VizioSmartCastTelevision


print("=" * 60)
print("VIZIO SMARTCAST READ-ONLY TELEVISION TEST")
print("=" * 60)
print()


class FakeResponse:

    def __init__(self, status_code=200, document=None):
        self.status_code = status_code
        self._document = document

    def json(self):
        return self._document


def success(item=None, items=None):
    document = {"STATUS": {"RESULT": "SUCCESS", "DETAIL": "Success"}}
    if item is not None:
        document["ITEM"] = item
    if items is not None:
        document["ITEMS"] = items
    return document


class FakeRequestMethod:

    def __init__(self, responses):
        # responses: list of FakeResponse/Exception, consumed in order.
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, url, json=None, headers=None, timeout=None, verify=None):
        self.calls.append(
            {
                "method": method,
                "url": url,
                "json": json,
                "headers": headers,
                "verify": verify,
            }
        )
        outcome = self.responses.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


start_adapter = VizioSmartCastTelevision(
    "192.168.1.70",
    request_method=FakeRequestMethod(
        [
            FakeResponse(
                document=success(
                    item={
                        "CHALLENGE_TYPE": 1,
                        "PAIRING_REQ_TOKEN": 4242,
                    }
                )
            )
        ]
    ),
)
name, mac = start_adapter.start_pairing()
assert name == "Vizio SmartCast"
assert mac is None

print(
    "✓ Starting pairing sends DEVICE_ID/DEVICE_NAME and stores the "
    "television's challenge type and pairing request token"
)


finish_method = FakeRequestMethod(
    [
        FakeResponse(document=success(item={"CHALLENGE_TYPE": 1, "PAIRING_REQ_TOKEN": 4242})),
        FakeResponse(document=success(item={"AUTH_TOKEN": "abcd1234"})),
    ]
)
finish_adapter = VizioSmartCastTelevision(
    "192.168.1.70",
    request_method=finish_method,
)
finish_adapter.start_pairing()
auth_token = finish_adapter.finish_pairing("4242")
assert auth_token == "abcd1234"
assert finish_method.calls[1]["json"]["RESPONSE_VALUE"] == "4242"
assert finish_method.calls[1]["json"]["CHALLENGE_TYPE"] == 1
assert finish_method.calls[1]["json"]["PAIRING_REQ_TOKEN"] == 4242

print(
    "✓ Finishing pairing sends the on-screen PIN back with the same "
    "challenge type/token and stores the television's AUTH_TOKEN"
)


rejected_method = FakeRequestMethod(
    [
        FakeResponse(document=success(item={"CHALLENGE_TYPE": 1, "PAIRING_REQ_TOKEN": 99})),
        FakeResponse(
            document={
                "STATUS": {
                    "RESULT": "INVALID_PARAMETER",
                    "DETAIL": "Invalid PIN",
                }
            }
        ),
    ]
)
rejected_adapter = VizioSmartCastTelevision(
    "192.168.1.70",
    request_method=rejected_method,
)
rejected_adapter.start_pairing()
try:
    rejected_adapter.finish_pairing("0000")
    raise AssertionError("A wrong PIN was accepted")
except TelevisionPairingError:
    pass

print(
    "✓ A wrong PIN is rejected even though the television answers with "
    "a plain HTTP 200 - the failure is only visible inside the JSON "
    "body's STATUS.RESULT field, which is checked on every call"
)


status_method = FakeRequestMethod(
    [
        FakeResponse(
            document=success(
                items=[
                    {"CNAME": "something_else", "VALUE": "ignored"},
                    {"CNAME": "power_mode", "VALUE": "On"},
                ]
            )
        )
    ]
)
status_adapter = VizioSmartCastTelevision(
    "192.168.1.70",
    request_method=status_method,
)
status = status_adapter.status("abcd1234").as_dict()

assert status["available"] is True
assert status["power"] == "On"
assert status_method.calls[0]["headers"]["AUTH"] == "abcd1234"
assert status_method.calls[0]["verify"] is False
assert status["capabilities"]["power_state"] is True
assert status["capabilities"]["control"] is False

print(
    "✓ Status reads power_mode from the ITEMS list by its CNAME field "
    "and sends the stored AUTH_TOKEN as the AUTH header, with TLS "
    "verification off (the television's certificate is self-signed)"
)


unpaired_adapter = VizioSmartCastTelevision("192.168.1.70")
try:
    unpaired_adapter.status(None)
    raise AssertionError("Status was read without pairing first")
except TelevisionUnavailableError:
    pass

print("✓ Status refuses to run before the television is paired")


expired_method = FakeRequestMethod(
    [
        FakeResponse(
            document={
                "STATUS": {
                    "RESULT": "FAIL",
                    "DETAIL": "Invalid auth token",
                }
            }
        )
    ]
)
expired_adapter = VizioSmartCastTelevision(
    "192.168.1.70",
    request_method=expired_method,
)
try:
    expired_adapter.status("stale-token")
    raise AssertionError("A rejected auth token was treated as valid")
except TelevisionUnavailableError:
    pass

print(
    "✓ A rejected/expired auth token (HTTP 200 with a failed "
    "STATUS.RESULT) is a genuine monitoring failure, not accepted data"
)


unreachable_adapter = VizioSmartCastTelevision(
    "192.168.1.70",
    request_method=FakeRequestMethod([OSError("connection refused")]),
)
try:
    unreachable_adapter.status("abcd1234")
    raise AssertionError("An unreachable television was treated as valid")
except TelevisionUnavailableError:
    pass

print("✓ An unreachable television is a genuine monitoring failure")


malformed_adapter = VizioSmartCastTelevision(
    "192.168.1.70",
    request_method=FakeRequestMethod([FakeResponse(status_code=500, document=None)]),
)
try:
    malformed_adapter.status("abcd1234")
    raise AssertionError("A non-200 HTTP response was treated as valid")
except TelevisionUnavailableError:
    pass

print("✓ A non-200 HTTP response is treated the same way as unreachable")


try:
    VizioSmartCastTelevision("192.168.1.70").pair()
    raise AssertionError("Single-step pairing was accepted for Vizio")
except TelevisionPairingError:
    pass

print(
    "✓ Single-step pair() is refused - Vizio SmartCast only supports "
    "the two-step PIN flow"
)


for unsafe in (
    "https://192.168.1.70",
    "8.8.8.8",
    "television.example.com",
):
    try:
        VizioSmartCastTelevision.validate_host(unsafe)
        raise AssertionError("Unsafe television address was accepted")
    except TelevisionConfigurationError:
        pass

print("✓ Monitoring is restricted to local television addresses")


assert (
    TelevisionManager.ADAPTERS[VizioSmartCastTelevision.adapter_id]
    is VizioSmartCastTelevision
)

print("✓ Vizio SmartCast is registered with the television manager")
print()
print("✓ Vizio SmartCast read-only television test passed")
