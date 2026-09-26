import ipaddress
import re
import socket
import struct

from app.receivers.base import (
    ReceiverAdapter,
    ReceiverConfigurationError,
    ReceiverControlError,
    ReceiverUnavailableError,
)
from app.receivers.models import (
    ReceiverCapabilities,
    ReceiverStatus,
)


class OnkyoReceiver(ReceiverAdapter):

    # eISCP (Ethernet ISCP), the network control protocol shared by
    # Onkyo, Pioneer and Integra receivers - Onkyo's Premium Audio
    # Company owns all three brands and kept one protocol across them
    # after acquiring Pioneer's home-AV business in 2015.

    adapter_id = "onkyo"
    adapter_name = "Onkyo / Pioneer / Integra"
    DEFAULT_PORT = 60128
    HOST_PATTERN = re.compile(
        r"^(?=.{1,253}$)(?!-)(?:[A-Za-z0-9-]{1,63}\.)*"
        r"[A-Za-z0-9][A-Za-z0-9-]{0,62}$"
    )
    CAPABILITIES = ReceiverCapabilities(
        power=True,
        selected_input=True,
        volume=True,
        mute=True,
        sound_mode=True,
        signal_format=False,
        control=True,
    )

    # eISCP packet framing - stable across every network-capable model
    # since the protocol's introduction, unlike the input codes below.
    MAGIC = b"ISCP"
    HEADER_SIZE = 16
    HEADER_VERSION = 1

    # A raw two-digit hex code (exactly what every model's own IP
    # control command reference prints) is always correct regardless of
    # model. Named aliases below are deliberately only the handful of
    # codes documented as stable across the whole ISCP input-selector
    # range - HDMI/VIDEO-numbered inputs vary by how many HDMI ports a
    # given model has, so those aren't guessed here. Enter the exact
    # code from the receiver's manual if a wanted input isn't listed.
    INPUT_CODE_PATTERN = re.compile(r"^[0-9A-Fa-f]{2}$")
    INPUT_ALIASES = {
        "DVD": "10",
        "BD": "10",
        "TV": "23",
        "CD": "23",
        "TUNER": "26",
        "USB": "29",
        "NET": "2B",
        "NETWORK": "2B",
        "BLUETOOTH": "2E",
        "BT": "2E",
    }

    # Main-zone ISCP commands. PWR/AMT are simple booleans; MVL is a
    # two-digit hex level; LMD (listening mode) and SLI (input
    # selector) are read back as their raw codes - readable names for
    # LMD aren't asserted here for the same reason as HDMI input
    # numbering: the code list is long and genuinely model-dependent.
    QUERIES = (
        "PWRQSTN",
        "SLIQSTN",
        "AMTQSTN",
        "MVLQSTN",
        "LMDQSTN",
    )
    PREFIXES = (
        "PWR",
        "SLI",
        "AMT",
        "MVL",
        "LMD",
    )
    MESSAGE_PATTERN = re.compile(
        r"^!1([A-Z]{3})([0-9A-Za-z]+)"
    )

    def __init__(
        self,
        host,
        port=DEFAULT_PORT,
        timeout=0.75,
        connection_factory=None,
    ):

        self.host = self.validate_host(host)

        try:

            self.port = int(port)

        except (TypeError, ValueError):

            raise ReceiverConfigurationError(
                "The receiver port is invalid."
            )

        if not 1 <= self.port <= 65535:

            raise ReceiverConfigurationError(
                "The receiver port is invalid."
            )

        self.timeout = float(timeout)
        self.connection_factory = (
            connection_factory or socket.create_connection
        )

    @classmethod
    def validate_host(cls, value):

        host = str(value or "").strip()

        if not host or any(
            character in host
            for character in "/\\?#@"
        ):

            raise ReceiverConfigurationError(
                "Enter only the receiver's IP address or host name."
            )

        try:

            address = ipaddress.ip_address(host)

            if not (
                address.is_private
                or address.is_loopback
                or address.is_link_local
            ):

                raise ReceiverConfigurationError(
                    "The receiver must use a local network address."
                )

            return host

        except ValueError:

            pass

        if not cls.HOST_PATTERN.fullmatch(host):

            raise ReceiverConfigurationError(
                "The receiver address is invalid."
            )

        local_name = (
            "." not in host
            or host.casefold().endswith(
                (
                    ".local",
                    ".lan",
                    ".home",
                    ".home.arpa",
                    ".internal",
                )
            )
        )

        if not local_name:

            raise ReceiverConfigurationError(
                "The receiver must use a local network host name."
            )

        return host

    @classmethod
    def validate_input(cls, value):

        source = str(value or "").strip()
        alias = cls.INPUT_ALIASES.get(source.upper())

        if alias is not None:

            return alias

        if not cls.INPUT_CODE_PATTERN.fullmatch(source):

            raise ReceiverConfigurationError(
                "The receiver input must be a two-digit code from the "
                "receiver's own IP control reference (e.g. 10), or one "
                "of: " + ", ".join(sorted(cls.INPUT_ALIASES)) + "."
            )

        return source.upper()

    @classmethod
    def _pack(cls, message):

        body = message.encode("ascii") + b"\r"

        return (
            cls.MAGIC
            + struct.pack(">I", cls.HEADER_SIZE)
            + struct.pack(">I", len(body))
            + bytes(
                [cls.HEADER_VERSION, 0, 0, 0]
            )
            + body
        )

    @classmethod
    def _unpack_messages(cls, buffer):

        messages = []

        while True:

            start = buffer.find(cls.MAGIC)

            if start < 0 or len(buffer) < start + cls.HEADER_SIZE:

                break

            header = buffer[start:start + cls.HEADER_SIZE]

            try:

                header_size, data_size = struct.unpack(
                    ">II",
                    header[4:12],
                )

            except struct.error:

                break

            if header_size != cls.HEADER_SIZE:

                break

            end = start + header_size + data_size

            if len(buffer) < end:

                break

            body = buffer[start + header_size:end]
            buffer = buffer[end:]

            try:

                messages.append(
                    body.decode(
                        "ascii",
                        errors="ignore",
                    ).strip("\r\n\x1a\x00")
                )

            except UnicodeError:

                pass

        return messages, buffer

    @classmethod
    def _responses(cls, messages):

        responses = {}

        for message in messages:

            match = cls.MESSAGE_PATTERN.match(message)

            if match is None:

                continue

            prefix, value = match.group(1), match.group(2)

            # An unanswered query can be echoed back verbatim before the
            # real reply arrives in a later chunk (e.g. "!1SLIQSTN") -
            # never mistake that echo for a genuine value, the same
            # class of bug the Yamaha/Denon adapters already guard
            # against for their own echo markers.
            if (
                prefix not in cls.PREFIXES
                or not value
                or value == "QSTN"
            ):

                continue

            responses[prefix] = value

        return responses

    def _query(self):

        try:

            connection = self.connection_factory(
                (self.host, self.port),
                timeout=self.timeout,
            )

            with connection:

                if hasattr(connection, "settimeout"):

                    connection.settimeout(self.timeout)

                for query in self.QUERIES:

                    connection.sendall(
                        self._pack("!1" + query)
                    )

                buffer = b""
                responses = {}

                while len(responses) < len(self.PREFIXES):

                    try:

                        chunk = connection.recv(4096)

                    except socket.timeout:

                        break

                    if not chunk:

                        break

                    buffer += chunk
                    messages, buffer = self._unpack_messages(
                        buffer
                    )
                    responses.update(self._responses(messages))

        except (OSError, ValueError, TypeError) as error:

            raise ReceiverUnavailableError(
                "The receiver did not answer StreamGaffer's read-only "
                "status request."
            ) from error

        return responses

    def _send(self, command):

        value = str(command or "")

        if (
            not value
            or len(value) > 64
            or any(
                character in value
                for character in "\r\n"
            )
        ):

            raise ReceiverControlError(
                "StreamGaffer refused an invalid receiver command."
            )

        try:

            connection = self.connection_factory(
                (self.host, self.port),
                timeout=self.timeout,
            )

            with connection:

                if hasattr(connection, "settimeout"):

                    connection.settimeout(self.timeout)

                connection.sendall(
                    self._pack("!1" + value)
                )

        except (OSError, ValueError, TypeError, UnicodeError) as error:

            raise ReceiverControlError(
                "The receiver did not accept StreamGaffer's control "
                "request."
            ) from error

        return True

    def set_power(self, enabled):

        if not isinstance(enabled, bool):

            raise ReceiverControlError(
                "StreamGaffer refused an invalid receiver power request."
            )

        return self._send(
            "PWR01" if enabled else "PWR00"
        )

    def select_input(self, source):

        return self._send(
            "SLI" + self.validate_input(source)
        )

    def set_muted(self, muted):

        if not isinstance(muted, bool):

            raise ReceiverControlError(
                "StreamGaffer refused an invalid receiver mute request."
            )

        return self._send(
            "AMT01" if muted else "AMT00"
        )

    @staticmethod
    def _volume(value):

        if not value:

            return None

        try:

            return int(value, 16)

        except ValueError:

            return None

    def status(self):

        responses = self._query()

        if not responses:

            raise ReceiverUnavailableError(
                "The receiver returned no readable status."
            )

        power = responses.get("PWR")
        muted = responses.get("AMT")

        return ReceiverStatus(
            adapter=self.adapter_id,
            name=self.adapter_name,
            host=self.host,
            available=True,
            capabilities=self.CAPABILITIES,
            power=(
                "on"
                if power == "01"
                else "standby"
                if power == "00"
                else None
            ),
            selected_input=responses.get("SLI"),
            volume_db=self._volume(responses.get("MVL")),
            muted=(
                muted == "01"
                if muted in {"01", "00"}
                else None
            ),
            sound_mode=responses.get("LMD"),
        )
