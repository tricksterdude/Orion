from app.televisions.base import (
    TelevisionConfigurationError,
    TelevisionPairingError,
    TelevisionUnavailableError,
)
from app.televisions.manager import TelevisionManager
from app.televisions.roku import RokuTelevision


print("=" * 60)
print("ROKU TV READ-ONLY TELEVISION TEST")
print("=" * 60)
print()


class FakeResponse:

    def __init__(self, status_code=200, text=""):
        self.status_code = status_code
        self.text = text


class FakeRequestGet:

    def __init__(self, by_path):
        self.by_path = by_path
        self.calls = []

    def __call__(self, url, timeout=None):
        self.calls.append({"url": url, "timeout": timeout})

        for path, outcome in self.by_path.items():
            if path in url:
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome

        raise AssertionError(f"Unexpected Roku request: {url}")


DEVICE_INFO_TV = (
    "<device-info><model-name>Roku TV 4K</model-name>"
    "<power-mode>PowerOn</power-mode><is-tv>true</is-tv></device-info>"
)
DEVICE_INFO_STANDBY = (
    "<device-info><model-name>Roku TV 4K</model-name>"
    "<power-mode>Headless</power-mode><is-tv>true</is-tv></device-info>"
)
DEVICE_INFO_STICK = (
    "<device-info><model-name>Roku Streaming Stick</model-name>"
    "<power-mode>PowerOn</power-mode><is-tv>false</is-tv></device-info>"
)
ACTIVE_APP = '<active-app><app id="12">YouTube</app></active-app>'


pair_adapter = RokuTelevision(
    "192.168.1.40",
    request_get=FakeRequestGet(
        {"/query/device-info": FakeResponse(text=DEVICE_INFO_TV)}
    ),
)
assert pair_adapter.pair() == RokuTelevision.CONFIRMED_VALUE

print(
    "✓ Pairing confirms a reachable Roku TV via a real device-info "
    "check, with no credential to exchange"
)


stick_adapter = RokuTelevision(
    "192.168.1.40",
    request_get=FakeRequestGet(
        {"/query/device-info": FakeResponse(text=DEVICE_INFO_STICK)}
    ),
)
try:
    stick_adapter.pair()
    raise AssertionError("A non-TV Roku device was accepted as a TV")
except TelevisionPairingError:
    pass

print(
    "✓ A Roku device that reports is-tv=false (a streaming stick/box) "
    "is refused rather than silently treated as a television"
)


on_adapter = RokuTelevision(
    "192.168.1.40",
    request_get=FakeRequestGet(
        {
            "/query/device-info": FakeResponse(text=DEVICE_INFO_TV),
            "/query/active-app": FakeResponse(text=ACTIVE_APP),
        }
    ),
)
on_status = on_adapter.status("confirmed").as_dict()

assert on_status["available"] is True
assert on_status["model"] == "Roku TV 4K"
assert on_status["power"] == "on"
assert on_status["foreground_app"] == "YouTube"
assert on_status["capabilities"]["power_state"] is True
assert on_status["capabilities"]["foreground_app"] is True
assert on_status["capabilities"]["control"] is False

print(
    "✓ A reachable, powered-on Roku TV reports its real model, power "
    "state and foreground app"
)


standby_adapter = RokuTelevision(
    "192.168.1.40",
    request_get=FakeRequestGet(
        {
            "/query/device-info": FakeResponse(text=DEVICE_INFO_STANDBY),
            "/query/active-app": FakeResponse(text=ACTIVE_APP),
        }
    ),
)
standby_status = standby_adapter.status("confirmed").as_dict()
assert standby_status["power"] == "standby"

print(
    "✓ Any power-mode value other than Roku's own documented "
    "\"PowerOn\" is reported as standby, matching rokuecp's own logic "
    "rather than inventing named in-between states Roku doesn't "
    "publish"
)


no_app_adapter = RokuTelevision(
    "192.168.1.40",
    request_get=FakeRequestGet(
        {
            "/query/device-info": FakeResponse(text=DEVICE_INFO_TV),
            "/query/active-app": OSError("connection refused"),
        }
    ),
)
no_app_status = no_app_adapter.status("confirmed").as_dict()
assert no_app_status["available"] is True
assert no_app_status["foreground_app"] is None

print(
    "✓ A television that answers device-info but not active-app is "
    "still reported as available, with foreground_app left unknown "
    "rather than failing the whole status check"
)


unpaired_adapter = RokuTelevision("192.168.1.40")
try:
    unpaired_adapter.status(None)
    raise AssertionError("Status was read without pairing first")
except TelevisionUnavailableError:
    pass

print("✓ Status refuses to run before the television is paired")


echo_adapter = RokuTelevision(
    "192.168.1.40",
    request_get=FakeRequestGet(
        {"/query/device-info": FakeResponse(text=ACTIVE_APP)}
    ),
)
try:
    echo_adapter.status("confirmed")
    raise AssertionError("A mismatched response body was accepted")
except TelevisionUnavailableError:
    pass

print(
    "✓ A response whose root tag doesn't match the endpoint that was "
    "called (e.g. a wrong/echoed body) is treated as a genuine "
    "monitoring failure, not parsed as if it were real device-info"
)


malformed_adapter = RokuTelevision(
    "192.168.1.40",
    request_get=FakeRequestGet(
        {"/query/device-info": FakeResponse(text="<not-xml")}
    ),
)
try:
    malformed_adapter.status("confirmed")
    raise AssertionError("Malformed XML was accepted as a valid status")
except TelevisionUnavailableError:
    pass

print("✓ Malformed XML is treated as a genuine monitoring failure")


unreachable_adapter = RokuTelevision(
    "192.168.1.40",
    request_get=FakeRequestGet(
        {"/query/device-info": OSError("connection refused")}
    ),
)
try:
    unreachable_adapter.status("confirmed")
    raise AssertionError("An unreachable television was treated as valid")
except TelevisionUnavailableError:
    pass

print("✓ An unreachable television is a genuine monitoring failure")


try:
    RokuTelevision("192.168.1.40", port="not-a-port")
    raise AssertionError("An invalid port was accepted")
except TelevisionConfigurationError:
    pass

print("✓ An invalid port is rejected at construction time")


for unsafe in (
    "https://192.168.1.40",
    "8.8.8.8",
    "roku.example.com",
):
    try:
        RokuTelevision.validate_host(unsafe)
        raise AssertionError("Unsafe television address was accepted")
    except TelevisionConfigurationError:
        pass

print("✓ Monitoring is restricted to local television addresses")


assert TelevisionManager.ADAPTERS[RokuTelevision.adapter_id] is RokuTelevision

print("✓ Roku TV is registered with the television manager")
print()
print("✓ Roku TV read-only television test passed")
