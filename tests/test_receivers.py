from types import SimpleNamespace

import requests

from app.receivers.base import (
    ReceiverConfigurationError,
    ReceiverControlError,
    ReceiverUnavailableError,
)
from app.receivers.denon_marantz import DenonMarantzReceiver
from app.receivers.manager import ReceiverManager
from app.receivers.sony import SonyReceiver
from app.receivers.yamaha import YamahaReceiver


print("=" * 60)
print("AV RECEIVER OBSERVATION TEST")
print("=" * 60)
print()


class FakeConnection:

    def __init__(self, response):

        self.response = response
        self.sent = []

    def __enter__(self):

        return self

    def __exit__(self, *arguments):

        return False

    def settimeout(self, timeout):

        self.timeout = timeout

    def sendall(self, payload):

        self.sent.append(payload)

    def recv(self, size):

        if self.response is None:

            return b""

        response = self.response
        self.response = None
        return response


connection = FakeConnection(
    b"PWON\rSIGAME\rMV405\rMVMAX 98\rMUOFF\rMSDOLBY ATMOS\r"
)
addresses = []


def connect(address, timeout):

    addresses.append((address, timeout))
    return connection


receiver = DenonMarantzReceiver(
    "192.168.1.50",
    connection_factory=connect,
    sleeper=lambda seconds: None,
)
status = receiver.status()

assert addresses == [(("192.168.1.50", 23), 0.75)]
assert connection.sent == [
    b"PW?\r",
    b"SI?\r",
    b"MV?\r",
    b"MU?\r",
    b"MS?\r",
]
assert status.available is True
assert status.power == "on"
assert status.selected_input == "GAME"
assert status.volume_db == -39.5
assert status.muted is False
assert status.sound_mode == "DOLBY ATMOS"
assert status.capabilities.control is True

print("✓ Denon/Marantz status read through the documented protocol")

receiver.set_power(True)
receiver.select_input("aux1")
receiver.set_muted(False)

assert connection.sent[-3:] == [
    b"PWON\r",
    b"SIAUX1\r",
    b"MUOFF\r",
]

try:
    receiver.select_input("AUX1\rPWSTANDBY")
    raise AssertionError("Unsafe receiver input was accepted")
except ReceiverConfigurationError:
    pass

try:
    receiver.set_power("yes")
    raise AssertionError("Invalid receiver power request was accepted")
except ReceiverControlError:
    pass

print("✓ Denon/Marantz control commands are explicit and validated")


yamaha_connection = FakeConnection(
    b"@MAIN:PWR=On\r\n@MAIN:INP=HDMI1\r\n@MAIN:VOL=-30.5\r\n"
    b"@MAIN:MUTE=Off\r\n@MAIN:SOUNDPRG=Straight\r\n"
)
yamaha_addresses = []


def yamaha_connect(address, timeout):

    yamaha_addresses.append((address, timeout))
    return yamaha_connection


yamaha_receiver = YamahaReceiver(
    "192.168.1.60",
    connection_factory=yamaha_connect,
    sleeper=lambda seconds: None,
)
yamaha_status = yamaha_receiver.status()

assert yamaha_addresses == [(("192.168.1.60", 50000), 0.75)]
assert yamaha_connection.sent == [
    b"@MAIN:PWR=?\r\n",
    b"@MAIN:INP=?\r\n",
    b"@MAIN:VOL=?\r\n",
    b"@MAIN:MUTE=?\r\n",
    b"@MAIN:SOUNDPRG=?\r\n",
]
assert yamaha_status.available is True
assert yamaha_status.power == "on"
assert yamaha_status.selected_input == "HDMI1"
assert yamaha_status.volume_db == -30.5
assert yamaha_status.muted is False
assert yamaha_status.sound_mode == "Straight"
assert yamaha_status.capabilities.control is True

print("✓ Yamaha status read through the documented YNCA protocol")

yamaha_receiver.set_power(True)
yamaha_receiver.select_input("hdmi2")
yamaha_receiver.set_muted(True)

assert yamaha_connection.sent[-3:] == [
    b"@MAIN:PWR=On\r\n",
    b"@MAIN:INP=hdmi2\r\n",
    b"@MAIN:MUTE=On\r\n",
]

try:
    yamaha_receiver.select_input("HDMI1\r\n@MAIN:PWR=Standby")
    raise AssertionError("Unsafe receiver input was accepted")
except ReceiverConfigurationError:
    pass

try:
    yamaha_receiver.set_power("yes")
    raise AssertionError("Invalid receiver power request was accepted")
except ReceiverControlError:
    pass

print("✓ Yamaha control commands are explicit and validated")

for invalid_host in (
    "",
    "http://receiver.local",
    "receiver.local/path",
    "bad host",
    "example.com",
    "8.8.8.8",
):

    try:

        YamahaReceiver(invalid_host)

    except ReceiverConfigurationError:

        pass

    else:

        raise AssertionError(
            f"Invalid Yamaha receiver host accepted: {invalid_host}"
        )

# An echoed, unanswered query ("=?" reflected back) must never be
# mistaken for a real value. Without filtering it, all five parameters
# would appear "present" as soon as the echo arrives, ending the read
# loop before the real answer - arriving in a later chunk - is ever
# read at all. Denon/Marantz already guards against this explicitly;
# Yamaha's own free-form fields (input name, sound program) had no
# other validation to catch it.
class ChunkedConnection:

    def __init__(self, chunks):

        self.chunks = list(chunks)
        self.sent = []

    def __enter__(self):

        return self

    def __exit__(self, *arguments):

        return False

    def settimeout(self, timeout):

        self.timeout = timeout

    def sendall(self, payload):

        self.sent.append(payload)

    def recv(self, size):

        if not self.chunks:

            return b""

        return self.chunks.pop(0)


echoed_query_connection = ChunkedConnection(
    [
        b"@MAIN:PWR=On\r\n@MAIN:INP=?\r\n@MAIN:SOUNDPRG=?\r\n"
        b"@MAIN:VOL=-30.5\r\n@MAIN:MUTE=Off\r\n",
        b"@MAIN:INP=HDMI2\r\n@MAIN:SOUNDPRG=Straight\r\n",
    ]
)
echoed_query_receiver = YamahaReceiver(
    "192.168.1.60",
    connection_factory=lambda address, timeout: echoed_query_connection,
    sleeper=lambda seconds: None,
)
echoed_status = echoed_query_receiver.status()

assert echoed_status.selected_input == "HDMI2"
assert echoed_status.sound_mode == "Straight"

print("✓ An echoed, unanswered Yamaha query is never mistaken for real data")


def yamaha_unavailable(address, timeout):

    raise OSError("Receiver offline")


try:

    YamahaReceiver(
        "192.168.1.60",
        connection_factory=yamaha_unavailable,
    ).status()

except ReceiverUnavailableError as error:

    assert "read-only status request" in str(error)

else:

    raise AssertionError(
        "An offline Yamaha receiver did not fail safely"
    )

print("✓ Unsafe Yamaha receiver addresses rejected")
print("✓ Yamaha network failures remain harmless")

assert any(
    option["id"] == "yamaha"
    for option in ReceiverManager.options()
)

print("✓ Yamaha is offered as a receiver family alongside Denon/Marantz")


class FakeSonyResponse:

    def __init__(self, payload):

        self.payload = payload

    def json(self):

        return self.payload


class FakeSonyTransport:

    def __init__(self, responses):

        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, json, timeout):

        self.calls.append((url, json, timeout))

        return FakeSonyResponse(self.responses.pop(0))


sony_transport = FakeSonyTransport(
    [
        {"result": [{"status": "active", "standbyDetail": {}}]},
        {
            "result": [
                {
                    "maxVolume": 100,
                    "minVolume": 0,
                    "volume": "25",
                    "mute": "off",
                    "output": "",
                    "step": 1,
                }
            ]
        },
        {
            "result": [
                [
                    {"uri": "extInput:hdmi?port=1", "active": "inactive"},
                    {"uri": "extInput:hdmi?port=2", "active": "active"},
                ]
            ]
        },
    ]
)
sony_receiver = SonyReceiver(
    "192.168.1.80",
    request_factory=sony_transport,
)
sony_status = sony_receiver.status()

assert sony_transport.calls[0][0] == "http://192.168.1.80:10000/sony/system"
assert sony_transport.calls[0][1] == {
    "method": "getPowerStatus",
    "params": [],
    "version": "1.0",
    "id": 1,
}
assert sony_transport.calls[1][0] == "http://192.168.1.80:10000/sony/audio"
assert sony_transport.calls[1][1]["method"] == "getVolumeInformation"
assert sony_transport.calls[1][1]["params"] == [{}]
assert (
    sony_transport.calls[2][0]
    == "http://192.168.1.80:10000/sony/avContent"
)
assert (
    sony_transport.calls[2][1]["method"]
    == "getCurrentExternalTerminalsStatus"
)

assert sony_status.available is True
assert sony_status.power == "on"
assert sony_status.selected_input == "extInput:hdmi?port=2"
assert sony_status.volume_db == 25.0
assert sony_status.muted is False
assert sony_status.capabilities.control is True
assert sony_status.capabilities.sound_mode is False

print(
    "✓ Sony status read through the documented Songpal/Audio Control API"
)

sony_control_transport = FakeSonyTransport(
    [
        {"result": [{}]},
        {"result": [{}]},
        {"result": [{}]},
    ]
)
sony_control_receiver = SonyReceiver(
    "192.168.1.80",
    request_factory=sony_control_transport,
)
sony_control_receiver.set_power(True)
sony_control_receiver.select_input("extInput:hdmi?port=1")
sony_control_receiver.set_muted(False)

assert sony_control_transport.calls[0][1] == {
    "method": "setPowerStatus",
    "params": [{"status": "active"}],
    "version": "1.0",
    "id": 1,
}
assert sony_control_transport.calls[1][1]["params"] == [
    {"uri": "extInput:hdmi?port=1", "output": ""}
]
assert sony_control_transport.calls[2][1]["params"] == [
    {"mute": "off", "output": ""}
]

try:
    sony_control_receiver.select_input("not a valid uri!!")
    raise AssertionError("Unsafe receiver input was accepted")
except ReceiverConfigurationError:
    pass

try:
    sony_control_receiver.set_power("yes")
    raise AssertionError("Invalid receiver power request was accepted")
except ReceiverControlError:
    pass

print("✓ Sony control commands are explicit and validated")

sony_error_transport = FakeSonyTransport(
    [{"error": [7, "Illegal State"]}]
)

try:

    SonyReceiver(
        "192.168.1.80",
        request_factory=sony_error_transport,
    ).status()

except ReceiverUnavailableError:

    pass

else:

    raise AssertionError(
        "A device-reported Sony error was not surfaced safely"
    )

print("✓ A device-reported Sony error is never mistaken for real data")

for invalid_host in (
    "",
    "http://receiver.local",
    "receiver.local/path",
    "bad host",
    "example.com",
    "8.8.8.8",
):

    try:

        SonyReceiver(invalid_host)

    except ReceiverConfigurationError:

        pass

    else:

        raise AssertionError(
            f"Invalid Sony receiver host accepted: {invalid_host}"
        )


def sony_unavailable(url, json, timeout):

    raise requests.exceptions.ConnectionError("Receiver offline")


try:

    SonyReceiver(
        "192.168.1.80",
        request_factory=sony_unavailable,
    ).status()

except ReceiverUnavailableError as error:

    assert "read-only status request" in str(error)

else:

    raise AssertionError(
        "An offline Sony receiver did not fail safely"
    )

print("✓ Unsafe Sony receiver addresses rejected")
print("✓ Sony network failures remain harmless")

assert any(
    option["id"] == "sony"
    for option in ReceiverManager.options()
)

print("✓ Sony (mainstream/Songpal) is offered as a receiver family too")


for invalid_host in (
    "",
    "http://receiver.local",
    "receiver.local/path",
    "bad host",
    "example.com",
    "8.8.8.8",
):

    try:

        DenonMarantzReceiver(invalid_host)

    except ReceiverConfigurationError:

        pass

    else:

        raise AssertionError(
            f"Invalid receiver host accepted: {invalid_host}"
        )

print("✓ Unsafe receiver addresses rejected")


def unavailable(address, timeout):

    raise OSError("Receiver offline")


try:

    DenonMarantzReceiver(
        "192.168.1.50",
        connection_factory=unavailable,
    ).status()

except ReceiverUnavailableError as error:

    assert "read-only status request" in str(error)

else:

    raise AssertionError("An offline receiver did not fail safely")

print("✓ Network failures remain harmless")


class FakeConfiguration:

    def __init__(self, adapter="denon_marantz", host="receiver.local"):

        self.adapter = adapter
        self.host = host

    def read(self, kind):

        assert kind == "media"

        return {
            "audio": {
                "receiver_adapter": self.adapter,
                "receiver_host": self.host,
            }
        }


class FakeAdapter:

    adapter_name = "Fake receiver"

    def __init__(self, host):

        self.host = host

    @staticmethod
    def validate_host(host):

        return str(host)

    def status(self):

        return SimpleNamespace(
            as_dict=lambda: {
                "adapter": "denon_marantz",
                "name": self.adapter_name,
                "host": self.host,
                "available": True,
                "sound_mode": "DTS:X",
            }
        )


manager = ReceiverManager(
    configuration=FakeConfiguration(),
    adapter_factories={"denon_marantz": FakeAdapter},
)
matching = manager.observe(
    SimpleNamespace(immersive_audio="DTS:X")
)
mismatch = manager.observe(
    SimpleNamespace(immersive_audio="Dolby Atmos")
)

assert matching["listening_mode_matches_source"] is True
assert mismatch["listening_mode_matches_source"] is False
assert matching["listening_mode_match_quality"] == "exact"
assert mismatch["listening_mode_match_quality"] == "mismatch"


class DolbyCompatibleAdapter(FakeAdapter):

    def status(self):

        return SimpleNamespace(
            as_dict=lambda: {
                "adapter": "denon_marantz",
                "name": self.adapter_name,
                "host": self.host,
                "available": True,
                "sound_mode": "DOLBY AUDIO-DSUR",
            }
        )


compatible = ReceiverManager(
    configuration=FakeConfiguration(),
    adapter_factories={
        "denon_marantz": DolbyCompatibleAdapter,
    },
).observe(
    SimpleNamespace(immersive_audio="Dolby Atmos")
)

assert compatible["listening_mode_matches_source"] is True
assert compatible["listening_mode_match_quality"] == "compatible"

disabled = ReceiverManager(
    configuration=FakeConfiguration(adapter="none", host=""),
).observe()

assert disabled is None

print("✓ Expected immersive audio compared with receiver sound mode")
print("✓ Dolby family recognised without assuming Atmos speakers")
print("✓ Unconfigured receiver monitoring remains disabled")
print()
print("✓ AV receiver observation test passed")
