from types import SimpleNamespace

from app.receivers.anthem import AnthemReceiver
from app.receivers.arcam import ArcamReceiver
from app.receivers.base import (
    ReceiverConfigurationError,
    ReceiverControlError,
    ReceiverUnavailableError,
)
from app.receivers.denon_marantz import DenonMarantzReceiver
from app.receivers.manager import ReceiverManager
from app.receivers.nad import NADReceiver
from app.receivers.rotel import RotelReceiver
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


nad_connection = FakeConnection(
    b"Main.Power=On\rMain.Source=2\rMain.Volume=-22.5\rMain.Mute=Off\r"
)
nad_addresses = []


def nad_connect(address, timeout):

    nad_addresses.append((address, timeout))
    return nad_connection


nad_receiver = NADReceiver(
    "192.168.1.80",
    connection_factory=nad_connect,
    sleeper=lambda seconds: None,
)
nad_status = nad_receiver.status()

assert nad_addresses == [(("192.168.1.80", 53), 0.75)]
assert nad_connection.sent == [
    b"Main.Power=?\r",
    b"Main.Source=?\r",
    b"Main.Volume=?\r",
    b"Main.Mute=?\r",
]
assert nad_status.available is True
assert nad_status.power == "on"
assert nad_status.selected_input == "2"
assert nad_status.volume_db == -22.5
assert nad_status.muted is False
assert nad_status.sound_mode is None
assert nad_status.capabilities.control is True
assert nad_status.capabilities.sound_mode is False

print("✓ NAD status read through the documented ASCII protocol")

nad_receiver.set_power(True)
nad_receiver.select_input("3")
nad_receiver.set_muted(False)

assert nad_connection.sent[-3:] == [
    b"Main.Power=On\r",
    b"Main.Source=3\r",
    b"Main.Mute=Off\r",
]

try:
    nad_receiver.select_input("3\rMain.Power=Off")
    raise AssertionError("Unsafe receiver input was accepted")
except ReceiverConfigurationError:
    pass

try:
    nad_receiver.set_power("yes")
    raise AssertionError("Invalid receiver power request was accepted")
except ReceiverControlError:
    pass

print("✓ NAD control commands are explicit and validated")

# An unanswered query can be echoed back verbatim ("Main.Power=?")
# before the real reply arrives in a later chunk - the same class of
# bug the Yamaha section above guards against, using NAD's own echo
# shape.
nad_echoed_connection = ChunkedConnection(
    [
        b"Main.Power=On\rMain.Source=?\rMain.Volume=-22.5\r",
        b"Main.Mute=Off\rMain.Source=4\r",
    ]
)
nad_echoed_receiver = NADReceiver(
    "192.168.1.80",
    connection_factory=lambda address, timeout: nad_echoed_connection,
    sleeper=lambda seconds: None,
)
nad_echoed_status = nad_echoed_receiver.status()

assert nad_echoed_status.selected_input == "4"
assert nad_echoed_status.muted is False

print("✓ An echoed, unanswered NAD query is never mistaken for real data")

for invalid_host in (
    "",
    "http://receiver.local",
    "receiver.local/path",
    "bad host",
    "example.com",
    "8.8.8.8",
):

    try:

        NADReceiver(invalid_host)

    except ReceiverConfigurationError:

        pass

    else:

        raise AssertionError(
            f"Invalid NAD receiver host accepted: {invalid_host}"
        )


def nad_unavailable(address, timeout):

    raise OSError("Receiver offline")


try:

    NADReceiver(
        "192.168.1.80",
        connection_factory=nad_unavailable,
    ).status()

except ReceiverUnavailableError as error:

    assert "read-only status request" in str(error)

else:

    raise AssertionError("An offline NAD receiver did not fail safely")

print("✓ Unsafe NAD receiver addresses rejected")
print("✓ NAD network failures remain harmless")

assert any(
    option["id"] == "nad"
    for option in ReceiverManager.options()
)

print("✓ NAD is offered as a receiver family too")


rotel_connection = FakeConnection(
    b"power=on!source=video3!volume=45!mute=off!dsp_mode=dolby_pliix_movie!"
)
rotel_addresses = []


def rotel_connect(address, timeout):

    rotel_addresses.append((address, timeout))
    return rotel_connection


rotel_receiver = RotelReceiver(
    "192.168.1.90",
    connection_factory=rotel_connect,
    sleeper=lambda seconds: None,
)
rotel_status = rotel_receiver.status()

assert rotel_addresses == [(("192.168.1.90", 9596), 0.75)]
assert rotel_connection.sent == [
    b"get_current_power!",
    b"get_current_source!",
    b"get_volume!",
    b"get_mute_status!",
    b"get_dsp_mode!",
]
assert rotel_status.available is True
assert rotel_status.power == "on"
assert rotel_status.selected_input == "video3"
assert rotel_status.volume_db == 45.0
assert rotel_status.muted is False
assert rotel_status.sound_mode == "dolby_pliix_movie"
assert rotel_status.capabilities.control is True

print("✓ Rotel status read through the documented RSP-series ASCII protocol")

rotel_receiver.set_power(True)
rotel_receiver.select_input("bluetooth")
rotel_receiver.set_muted(False)

assert rotel_connection.sent[-3:] == [
    b"power_on!",
    b"bluetooth!",
    b"mute_off!",
]

try:
    rotel_receiver.select_input("video3!power_off")
    raise AssertionError("Unsafe receiver input was accepted")
except ReceiverConfigurationError:
    pass

try:
    rotel_receiver.set_power("yes")
    raise AssertionError("Invalid receiver power request was accepted")
except ReceiverControlError:
    pass

print("✓ Rotel control commands are explicit and validated")

# Rotel query words (e.g. "get_current_power!") never contain "=", while
# every real reply is always "key=value!" - so an unanswered query
# being echoed back verbatim can never be mistaken for a real value.
# This still verifies that a real reply arriving alongside a harmless,
# non-matching echo is parsed correctly.
rotel_echoed_connection = ChunkedConnection(
    [
        b"get_current_source!power=on!volume=45!",
        b"source=usb!mute=off!dsp_mode=stereo!",
    ]
)
rotel_echoed_receiver = RotelReceiver(
    "192.168.1.90",
    connection_factory=lambda address, timeout: rotel_echoed_connection,
    sleeper=lambda seconds: None,
)
rotel_echoed_status = rotel_echoed_receiver.status()

assert rotel_echoed_status.selected_input == "usb"
assert rotel_echoed_status.sound_mode == "stereo"

print("✓ An echoed, unanswered Rotel query is never mistaken for real data")

for invalid_host in (
    "",
    "http://receiver.local",
    "receiver.local/path",
    "bad host",
    "example.com",
    "8.8.8.8",
):

    try:

        RotelReceiver(invalid_host)

    except ReceiverConfigurationError:

        pass

    else:

        raise AssertionError(
            f"Invalid Rotel receiver host accepted: {invalid_host}"
        )


def rotel_unavailable(address, timeout):

    raise OSError("Receiver offline")


try:

    RotelReceiver(
        "192.168.1.90",
        connection_factory=rotel_unavailable,
    ).status()

except ReceiverUnavailableError as error:

    assert "read-only status request" in str(error)

else:

    raise AssertionError("An offline Rotel receiver did not fail safely")

print("✓ Unsafe Rotel receiver addresses rejected")
print("✓ Rotel network failures remain harmless")

assert any(
    option["id"] == "rotel"
    for option in ReceiverManager.options()
)

print("✓ Rotel is offered as a receiver family too")


anthem_connection = FakeConnection(
    b"Z1POW1;Z1INP3;Z1VOL-50;Z1MUT0;Z1ALM07;"
)
anthem_addresses = []


def anthem_connect(address, timeout):

    anthem_addresses.append((address, timeout))
    return anthem_connection


anthem_receiver = AnthemReceiver(
    "192.168.1.100",
    connection_factory=anthem_connect,
    sleeper=lambda seconds: None,
)
anthem_status = anthem_receiver.status()

assert anthem_addresses == [(("192.168.1.100", 14999), 0.75)]
assert anthem_connection.sent == [
    b"Z1POW?;",
    b"Z1INP?;",
    b"Z1VOL?;",
    b"Z1MUT?;",
    b"Z1ALM?;",
]
assert anthem_status.available is True
assert anthem_status.power == "on"
assert anthem_status.selected_input == "3"
assert anthem_status.volume_db == -50.0
assert anthem_status.muted is False
assert anthem_status.sound_mode == "07"
assert anthem_status.capabilities.control is True

print("✓ Anthem status read through the documented ANC protocol")

anthem_receiver.set_power(True)
anthem_receiver.select_input("5")
anthem_receiver.set_muted(False)

assert anthem_connection.sent[-3:] == [
    b"Z1POW1;",
    b"Z1INP5;",
    b"Z1MUT0;",
]

try:
    anthem_receiver.select_input("5;Z1POW0")
    raise AssertionError("Unsafe receiver input was accepted")
except ReceiverConfigurationError:
    pass

try:
    anthem_receiver.set_power("yes")
    raise AssertionError("Invalid receiver power request was accepted")
except ReceiverControlError:
    pass

print("✓ Anthem control commands are explicit and validated")

# An unanswered query can be echoed back verbatim ("Z1POW?", the "?"
# left where a real value would be) before the real reply arrives in
# a later chunk - the same class of bug the Yamaha section above
# guards against, using Anthem's own echo shape. This is a genuine,
# confirmed risk here: the reference anthemav library's own parser
# would otherwise store the literal "?" as if it were real state.
anthem_echoed_connection = ChunkedConnection(
    [
        b"Z1POW1;Z1INP?;Z1VOL-50;",
        b"Z1MUT0;Z1INP6;Z1ALM02;",
    ]
)
anthem_echoed_receiver = AnthemReceiver(
    "192.168.1.100",
    connection_factory=lambda address, timeout: anthem_echoed_connection,
    sleeper=lambda seconds: None,
)
anthem_echoed_status = anthem_echoed_receiver.status()

assert anthem_echoed_status.selected_input == "6"
assert anthem_echoed_status.sound_mode == "02"

print("✓ An echoed, unanswered Anthem query is never mistaken for real data")

for invalid_host in (
    "",
    "http://receiver.local",
    "receiver.local/path",
    "bad host",
    "example.com",
    "8.8.8.8",
):

    try:

        AnthemReceiver(invalid_host)

    except ReceiverConfigurationError:

        pass

    else:

        raise AssertionError(
            f"Invalid Anthem receiver host accepted: {invalid_host}"
        )


def anthem_unavailable(address, timeout):

    raise OSError("Receiver offline")


try:

    AnthemReceiver(
        "192.168.1.100",
        connection_factory=anthem_unavailable,
    ).status()

except ReceiverUnavailableError as error:

    assert "read-only status request" in str(error)

else:

    raise AssertionError("An offline Anthem receiver did not fail safely")

print("✓ Unsafe Anthem receiver addresses rejected")
print("✓ Anthem network failures remain harmless")

assert any(
    option["id"] == "anthem"
    for option in ReceiverManager.options()
)

print("✓ Anthem is offered as a receiver family too")


# _pack() builds the command-shaped frame (STR Zn Cc Dl Data ETR) this
# adapter actually sends - it has no answer-code byte, so it can't be
# reused to fabricate a fake reply. Real replies carry an extra Ac
# byte (STR Zn Cc Ac Dl Data ETR), so tests build those directly here.
def _arcam_reply(cc, data, ac=ArcamReceiver.AC_STATUS_UPDATE):

    return (
        ArcamReceiver.STR
        + bytes([ArcamReceiver.ZONE, cc, ac, len(data)])
        + data
        + ArcamReceiver.ETR
    )


arcam_response = b"".join(
    _arcam_reply(cc, bytes([value]))
    for cc, value in (
        (ArcamReceiver.CC_POWER, 0x01),
        (ArcamReceiver.CC_VOLUME, 0x32),
        (ArcamReceiver.CC_MUTE, 0x01),
        (ArcamReceiver.CC_SOURCE, 0x08),
    )
)
arcam_connection = FakeConnection(arcam_response)
arcam_addresses = []


def arcam_connect(address, timeout):

    arcam_addresses.append((address, timeout))
    return arcam_connection


arcam_receiver = ArcamReceiver(
    "192.168.1.110",
    connection_factory=arcam_connect,
)
arcam_status = arcam_receiver.status()

assert arcam_addresses == [(("192.168.1.110", 50000), 0.75)]
assert arcam_connection.sent == [
    ArcamReceiver._pack(cc, bytes([0xF0]))
    for cc in (
        ArcamReceiver.CC_POWER,
        ArcamReceiver.CC_VOLUME,
        ArcamReceiver.CC_MUTE,
        ArcamReceiver.CC_SOURCE,
    )
]
assert arcam_status.available is True
assert arcam_status.power == "on"
assert arcam_status.selected_input == "08"
assert arcam_status.volume_db == 0x32
# Arcam's MUTE byte is inverted (0x00=muted, 0x01=unmuted) - the fake
# reply above used 0x01, so the receiver should read back unmuted.
assert arcam_status.muted is False
assert arcam_status.capabilities.control is True
assert arcam_status.capabilities.mute is False

print("✓ Arcam status read through the documented binary AVR protocol")

arcam_receiver.set_power(True)
arcam_receiver.select_input("0a")

assert arcam_connection.sent[-2:] == [
    ArcamReceiver._pack(
        ArcamReceiver.CC_SIMULATE_RC5,
        ArcamReceiver.RC5_POWER_ON,
    ),
    ArcamReceiver._pack(ArcamReceiver.CC_SOURCE, bytes([0x0A])),
]

try:
    arcam_receiver.select_input("not-a-code")
    raise AssertionError("Unsafe receiver input was accepted")
except ReceiverConfigurationError:
    pass

try:
    arcam_receiver.set_power("yes")
    raise AssertionError("Invalid receiver power request was accepted")
except ReceiverControlError:
    pass

print(
    "✓ Arcam control commands accept a raw hex input code and reject "
    "anything else, and power uses the documented stable RC5 code"
)

# Arcam's command frames (STR Zn Cc Dl Data ETR) and response frames
# (STR Zn Cc Ac Dl Data ETR) have different byte layouts, so even if a
# query were echoed back unanswered (not something Arcam's own spec
# documents happening, unlike Onkyo/Yamaha's plain-text echoes), the
# declared length byte would be read from the wrong offset and the
# frame could never line up as a plausible status reply. The practical
# risk this protocol does have is TCP splitting one frame across two
# reads - this checks that a response frame arriving in two pieces is
# still assembled and read correctly rather than lost or misread.
power_reply = _arcam_reply(ArcamReceiver.CC_POWER, bytes([0x01]))
arcam_split_connection = ChunkedConnection(
    [
        power_reply[:3],
        power_reply[3:]
        + _arcam_reply(ArcamReceiver.CC_VOLUME, bytes([0x20]))
        + _arcam_reply(ArcamReceiver.CC_MUTE, bytes([0x00]))
        + _arcam_reply(ArcamReceiver.CC_SOURCE, bytes([0x05])),
    ]
)
arcam_split_receiver = ArcamReceiver(
    "192.168.1.110",
    connection_factory=lambda address, timeout: arcam_split_connection,
)
arcam_split_status = arcam_split_receiver.status()

assert arcam_split_status.power == "on"
assert arcam_split_status.selected_input == "05"
assert arcam_split_status.muted is True

print("✓ An Arcam response frame split across two TCP reads is still assembled correctly")

for invalid_host in (
    "",
    "http://receiver.local",
    "receiver.local/path",
    "bad host",
    "example.com",
    "8.8.8.8",
):

    try:

        ArcamReceiver(invalid_host)

    except ReceiverConfigurationError:

        pass

    else:

        raise AssertionError(
            f"Invalid Arcam receiver host accepted: {invalid_host}"
        )


def arcam_unavailable(address, timeout):

    raise OSError("Receiver offline")


try:

    ArcamReceiver(
        "192.168.1.110",
        connection_factory=arcam_unavailable,
    ).status()

except ReceiverUnavailableError as error:

    assert "read-only status request" in str(error)

else:

    raise AssertionError("An offline Arcam receiver did not fail safely")

print("✓ Unsafe Arcam receiver addresses rejected")
print("✓ Arcam network failures remain harmless")

assert any(
    option["id"] == "arcam"
    for option in ReceiverManager.options()
)

print("✓ Arcam is offered as a receiver family too")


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
