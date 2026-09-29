from types import SimpleNamespace

import requests

from app.receivers.anthem import AnthemReceiver
from app.receivers.base import (
    ReceiverConfigurationError,
    ReceiverControlError,
    ReceiverUnavailableError,
)
from app.receivers.denon_marantz import DenonMarantzReceiver
from app.receivers.manager import ReceiverManager
from app.receivers.nad import NADReceiver
from app.receivers.onkyo import OnkyoReceiver
from app.receivers.rotel import RotelReceiver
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

# set_volume() now reads status() first (to check the receiver's own
# reported maximum before sending), so each call below needs its own
# fresh connection - the shared one above has already been drained by
# the status() test near the top of this file.
def _denon_with_volume(mv, mvmax="98"):

    payload = (
        f"PWON\rSIGAME\rMV{mv}\rMVMAX {mvmax}\rMUOFF\r"
        "MSDOLBY ATMOS\r"
    ).encode("ascii")
    fake_connection = FakeConnection(payload)
    fake_receiver = DenonMarantzReceiver(
        "192.168.1.50",
        connection_factory=lambda *_a, **_k: fake_connection,
        sleeper=lambda seconds: None,
    )
    return fake_receiver, fake_connection


whole_db_receiver, whole_db_connection = _denon_with_volume("47")
whole_db_receiver.set_volume(-30.0)

assert whole_db_connection.sent[-1] == b"MV50\r"

half_db_receiver, half_db_connection = _denon_with_volume("47")
half_db_receiver.set_volume(-39.5)

assert half_db_connection.sent[-1] == b"MV405\r"

print(
    "✓ set_volume() sends Denon's own whole-dB two-digit or "
    "half-dB-step three-digit command, the exact reverse of how "
    "status() already parses MV back into dB"
)

max_check_receiver, max_check_connection = _denon_with_volume(
    "47", mvmax="735"
)

try:
    max_check_receiver.set_volume(19.0)
    raise AssertionError(
        "A volume above the receiver's own configured maximum was "
        "accepted"
    )
except ReceiverControlError as error:
    assert "-6.5" in str(error)

# set_volume() reads status() first, so the status queries below are
# expected - the point is that no MV<n> *command* follows them.
assert max_check_connection.sent == [
    b"PW?\r",
    b"SI?\r",
    b"MV?\r",
    b"MU?\r",
    b"MS?\r",
]

print(
    "✓ set_volume() reads the receiver's own reported maximum "
    "(MVMAX) and refuses anything above it with a clear error, "
    "rather than sending a command the receiver would just silently "
    "ignore - confirmed live 2026-09-29 that a real receiver's MVMAX "
    "(735, -6.5dB) sat well below the protocol's own 19.0dB ceiling, "
    "and a request above it left the volume completely unchanged"
)

within_max_receiver, within_max_connection = _denon_with_volume(
    "47", mvmax="735"
)
within_max_receiver.set_volume(-10.0)

assert within_max_connection.sent[-1] == b"MV70\r"

print(
    "✓ A volume at or below the receiver's own reported maximum is "
    "still sent normally"
)

cache_receiver, cache_connection = _denon_with_volume(
    "47", mvmax="735"
)
cache_receiver.set_volume(-20.0)
sent_after_first_call = list(cache_connection.sent)

cache_receiver.set_volume(-15.0)

# The second call on the same receiver instance must not repeat the
# status queries - only the new MV command should be appended. This
# is the actual fix for Richard's live report (2026-09-29) that the
# mobile volume slider "bounced" under fast dragging: the first
# version of the MVMAX check queried full status on every single
# call, and a receiver that only accepts one control connection at a
# time fell further and further behind a burst of rapid requests.
assert cache_connection.sent == sent_after_first_call + [b"MV65\r"]

print(
    "✓ A second set_volume() call reuses the receiver's cached "
    "maximum instead of re-querying it over the network, so a burst "
    "of rapid volume changes (e.g. dragging a slider) doesn't fall "
    "behind the receiver's own connection handling"
)

try:
    receiver.set_volume(40.0)
    raise AssertionError("An out-of-range receiver volume was accepted")
except ReceiverControlError:
    pass

try:
    receiver.set_volume(-90.0)
    raise AssertionError("An out-of-range receiver volume was accepted")
except ReceiverControlError:
    pass

try:
    receiver.set_volume("loud")
    raise AssertionError("A non-numeric receiver volume was accepted")
except ReceiverControlError:
    pass

print(
    "✓ set_volume() refuses anything outside Denon's protocol range "
    "or non-numeric, without needing to check the receiver first"
)

no_max_receiver, no_max_connection = _denon_with_volume(
    "47", mvmax="??"
)

try:
    no_max_receiver.set_volume(-30.3)
    raise AssertionError(
        "A finer-than-half-decibel receiver volume was accepted"
    )
except ReceiverControlError:
    pass

assert no_max_connection.sent == [
    b"PW?\r",
    b"SI?\r",
    b"MV?\r",
    b"MU?\r",
    b"MS?\r",
]

print(
    "✓ A finer-than-half-decibel volume is still refused even when "
    "the receiver reports no usable maximum"
)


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


onkyo_response = b"".join(
    OnkyoReceiver._pack("!1" + message)
    for message in (
        "PWR01",
        "SLI10",
        "AMT00",
        "MVL50",
        "LMD0C",
    )
)
onkyo_connection = FakeConnection(onkyo_response)
onkyo_addresses = []


def onkyo_connect(address, timeout):

    onkyo_addresses.append((address, timeout))
    return onkyo_connection


onkyo_receiver = OnkyoReceiver(
    "192.168.1.70",
    connection_factory=onkyo_connect,
)
onkyo_status = onkyo_receiver.status()

assert onkyo_addresses == [(("192.168.1.70", 60128), 0.75)]
assert onkyo_connection.sent == [
    OnkyoReceiver._pack("!1" + query)
    for query in OnkyoReceiver.QUERIES
]
assert onkyo_status.available is True
assert onkyo_status.power == "on"
assert onkyo_status.selected_input == "10"
assert onkyo_status.volume_db == 0x50
assert onkyo_status.muted is False
assert onkyo_status.sound_mode == "0C"
assert onkyo_status.capabilities.control is True

print("✓ Onkyo/Pioneer/Integra status read through the documented eISCP protocol")

onkyo_receiver.set_power(True)
onkyo_receiver.select_input("bd")
onkyo_receiver.select_input("55")
onkyo_receiver.set_muted(False)

assert onkyo_connection.sent[-4:] == [
    OnkyoReceiver._pack("!1PWR01"),
    OnkyoReceiver._pack("!1SLI10"),
    OnkyoReceiver._pack("!1SLI55"),
    OnkyoReceiver._pack("!1AMT00"),
]

try:
    onkyo_receiver.select_input("not-a-code")
    raise AssertionError("Unsafe receiver input was accepted")
except ReceiverConfigurationError:
    pass

try:
    onkyo_receiver.set_power("yes")
    raise AssertionError("Invalid receiver power request was accepted")
except ReceiverControlError:
    pass

print(
    "✓ Onkyo control commands accept a raw hex input code or a known "
    "alias, and reject anything else"
)

# An unanswered query can be echoed back verbatim ("!1SLIQSTN") before
# the real reply arrives in a later chunk - the same class of bug the
# Yamaha section above guards against, using Onkyo's own echo marker.
onkyo_echoed_connection = ChunkedConnection(
    [
        OnkyoReceiver._pack("!1PWR01")
        + OnkyoReceiver._pack("!1SLIQSTN")
        + OnkyoReceiver._pack("!1AMT00")
        + OnkyoReceiver._pack("!1MVL50")
        + OnkyoReceiver._pack("!1LMDQSTN"),
        OnkyoReceiver._pack("!1SLI23")
        + OnkyoReceiver._pack("!1LMD0C"),
    ]
)
onkyo_echoed_receiver = OnkyoReceiver(
    "192.168.1.70",
    connection_factory=lambda address, timeout: onkyo_echoed_connection,
)
onkyo_echoed_status = onkyo_echoed_receiver.status()

assert onkyo_echoed_status.selected_input == "23"
assert onkyo_echoed_status.sound_mode == "0C"

print("✓ An echoed, unanswered Onkyo query is never mistaken for real data")

for invalid_host in (
    "",
    "http://receiver.local",
    "receiver.local/path",
    "bad host",
    "example.com",
    "8.8.8.8",
):

    try:

        OnkyoReceiver(invalid_host)

    except ReceiverConfigurationError:

        pass

    else:

        raise AssertionError(
            f"Invalid Onkyo receiver host accepted: {invalid_host}"
        )


def onkyo_unavailable(address, timeout):

    raise OSError("Receiver offline")


try:

    OnkyoReceiver(
        "192.168.1.70",
        connection_factory=onkyo_unavailable,
    ).status()

except ReceiverUnavailableError as error:

    assert "read-only status request" in str(error)

else:

    raise AssertionError(
        "An offline Onkyo receiver did not fail safely"
    )

print("✓ Unsafe Onkyo receiver addresses rejected")
print("✓ Onkyo network failures remain harmless")

assert any(
    option["id"] == "onkyo"
    for option in ReceiverManager.options()
)

print("✓ Onkyo/Pioneer/Integra is offered as a receiver family too")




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

reuse_configuration = FakeConfiguration()
reuse_manager = ReceiverManager(
    configuration=reuse_configuration,
    adapter_factories={"denon_marantz": FakeAdapter},
)

first_adapter = reuse_manager.configured()
second_adapter = reuse_manager.configured()

assert first_adapter is second_adapter

reuse_configuration.host = "receiver-2.local"
third_adapter = reuse_manager.configured()

assert third_adapter is not first_adapter
assert third_adapter.host == "receiver-2.local"

print("✓ Expected immersive audio compared with receiver sound mode")
print("✓ Dolby family recognised without assuming Atmos speakers")
print("✓ Unconfigured receiver monitoring remains disabled")
print(
    "✓ ReceiverManager.configured() reuses the same adapter instance "
    "while Setup's saved configuration is unchanged (so an adapter's "
    "own short-lived caches survive across requests), and builds a "
    "fresh one immediately if the configuration changes"
)
print()
print("✓ AV receiver observation test passed")
