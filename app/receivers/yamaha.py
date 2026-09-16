import ipaddress
import re
import socket
import time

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


class YamahaReceiver(ReceiverAdapter):

    adapter_id = "yamaha"
    adapter_name = "Yamaha"
    DEFAULT_PORT = 50000
    QUERY_INTERVAL = 0.05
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
    INPUT_PATTERN = re.compile(
        r"^[A-Za-z0-9][A-Za-z0-9 ._/-]{0,31}$"
    )
    VOLUME_PATTERN = re.compile(
        r"^[+-]?\d{1,3}(\.\d)?$"
    )
    # YNCA (Yamaha Network Control), the same text-line protocol used
    # across RX-V/AVENTAGE models over raw TCP. One command per line,
    # queried with "=?" and answered as "@ZONE:PARAM=VALUE".
    QUERIES = (
        "@MAIN:PWR=?",
        "@MAIN:INP=?",
        "@MAIN:VOL=?",
        "@MAIN:MUTE=?",
        "@MAIN:SOUNDPRG=?",
    )
    PARAMETERS = (
        "PWR",
        "INP",
        "VOL",
        "MUTE",
        "SOUNDPRG",
    )
    LINE_PATTERN = re.compile(
        r"^@MAIN:([A-Z]+)=(.+)$"
    )

    def __init__(
        self,
        host,
        port=DEFAULT_PORT,
        timeout=0.75,
        connection_factory=None,
        sleeper=None,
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
        self.sleeper = sleeper or time.sleep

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

        if not cls.INPUT_PATTERN.fullmatch(source):

            raise ReceiverConfigurationError(
                "The receiver input must be a short source name such as HDMI1, TV or GAME."
            )

        return source

    @classmethod
    def _volume(cls, value):

        raw = str(value or "").strip()

        if not cls.VOLUME_PATTERN.fullmatch(raw):

            return None

        try:

            return round(float(raw), 1)

        except ValueError:

            return None

    @classmethod
    def _responses(cls, payload):

        responses = {}

        for line in payload.replace("\r", "\n").split("\n"):

            line = line.strip()

            if not line:

                continue

            match = cls.LINE_PATTERN.fullmatch(line)

            if match is None:

                continue

            parameter, value = match.group(1), match.group(2).strip()

            if (
                parameter not in cls.PARAMETERS
                or not value
                or value == "?"
            ):

                continue

            if parameter == "PWR" and value not in {
                "On",
                "Standby",
            }:

                continue

            if parameter == "MUTE" and value not in {
                "On",
                "Off",
            }:

                continue

            if parameter == "VOL" and cls._volume(value) is None:

                continue

            responses[parameter] = value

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

                for index, query in enumerate(self.QUERIES):

                    connection.sendall(
                        (query + "\r\n").encode("ascii")
                    )

                    if index + 1 < len(self.QUERIES):

                        self.sleeper(self.QUERY_INTERVAL)

                chunks = []

                while True:

                    try:

                        chunk = connection.recv(4096)

                    except socket.timeout:

                        break

                    if not chunk:

                        break

                    chunks.append(chunk)

                    if all(
                        parameter in self._responses(
                            b"".join(chunks).decode(
                                "ascii",
                                errors="ignore",
                            )
                        )
                        for parameter in self.PARAMETERS
                    ):

                        break

        except (OSError, ValueError, TypeError) as error:

            raise ReceiverUnavailableError(
                "The receiver did not answer StreamGaffer's read-only status request."
            ) from error

        return self._responses(
            b"".join(chunks).decode(
                "ascii",
                errors="ignore",
            )
        )

    def _send(self, command):

        value = str(command or "")

        if (
            not value
            or len(value) > 64
            or any(character in value for character in "\r\n")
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
                    (value + "\r\n").encode("ascii")
                )

        except (OSError, ValueError, TypeError, UnicodeError) as error:

            raise ReceiverControlError(
                "The receiver did not accept StreamGaffer's control request."
            ) from error

        return True

    def set_power(self, enabled):

        if not isinstance(enabled, bool):

            raise ReceiverControlError(
                "StreamGaffer refused an invalid receiver power request."
            )

        return self._send(
            "@MAIN:PWR=On" if enabled else "@MAIN:PWR=Standby"
        )

    def select_input(self, source):

        return self._send(
            "@MAIN:INP=" + self.validate_input(source)
        )

    def set_muted(self, muted):

        if not isinstance(muted, bool):

            raise ReceiverControlError(
                "StreamGaffer refused an invalid receiver mute request."
            )

        return self._send(
            "@MAIN:MUTE=On" if muted else "@MAIN:MUTE=Off"
        )

    def status(self):

        responses = self._query()

        if not responses:

            raise ReceiverUnavailableError(
                "The receiver returned no readable status."
            )

        power = responses.get("PWR")
        muted = responses.get("MUTE")

        return ReceiverStatus(
            adapter=self.adapter_id,
            name=self.adapter_name,
            host=self.host,
            available=True,
            capabilities=self.CAPABILITIES,
            power=(
                "on"
                if power == "On"
                else "standby"
                if power == "Standby"
                else power.casefold()
                if power
                else None
            ),
            selected_input=responses.get("INP"),
            volume_db=self._volume(responses.get("VOL")),
            muted=(
                muted == "On"
                if muted in {"On", "Off"}
                else None
            ),
            sound_mode=responses.get("SOUNDPRG"),
        )
