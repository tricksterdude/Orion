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


class AnthemReceiver(ReceiverAdapter):

    # Anthem Network Command (ANC), the ASCII-over-TCP protocol shared
    # by every network-capable Anthem AVM/MRX processor and receiver.
    # Every command/reply is a zone-prefixed, semicolon-terminated
    # token with no "=" separator - e.g. "Z1POW1;" (zone 1 power on),
    # queried with "Z1POW?;" and answered as "Z1POW1;". This adapter
    # only drives zone 1 (Main), matching every other adapter in this
    # project.
    adapter_id = "anthem"
    adapter_name = "Anthem"
    DEFAULT_PORT = 14999
    QUERY_INTERVAL = 0.05
    HOST_PATTERN = re.compile(
        r"^(?=.{1,253}$)(?!-)(?:[A-Za-z0-9-]{1,63}\.)*"
        r"[A-Za-z0-9][A-Za-z0-9-]{0,62}$"
    )
    # Anthem's own "audio listening mode" (ALM) numeric code exists on
    # every model, so sound_mode is genuinely readable - but which
    # code number means which named mode differs between the older
    # ("x20"-generation) and newer ("x40"-generation) model lines, so
    # this adapter reports the raw numeric code rather than guessing a
    # name for it.
    CAPABILITIES = ReceiverCapabilities(
        power=True,
        selected_input=True,
        volume=True,
        mute=True,
        sound_mode=True,
        signal_format=False,
        control=True,
    )
    # The input number that selects any given physical input is set up
    # per system in the Anthem's own configuration menu and varies by
    # installation, not just by model - so a plain input number
    # (matching the receiver's own front-panel/app input list) is
    # accepted as-is rather than guessed at.
    INPUT_PATTERN = re.compile(r"^[1-9][0-9]?$")
    VOLUME_PATTERN = re.compile(r"^-?\d{1,2}$")
    QUERIES = (
        "Z1POW?",
        "Z1INP?",
        "Z1VOL?",
        "Z1MUT?",
        "Z1ALM?",
    )
    PARAMETERS = (
        "POW",
        "INP",
        "VOL",
        "MUT",
        "ALM",
    )
    MESSAGE_PATTERN = re.compile(
        r"^Z1(POW|INP|VOL|MUT|ALM)(.+)$"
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
                "The receiver input must be the input number (1-99) "
                "shown for it in the receiver's own input list."
            )

        return source

    @classmethod
    def _volume(cls, value):

        raw = str(value or "").strip()

        if not cls.VOLUME_PATTERN.fullmatch(raw):

            return None

        try:

            level = int(raw)

        except ValueError:

            return None

        if not -90 <= level <= 0:

            return None

        return float(level)

    @classmethod
    def _responses(cls, payload):

        responses = {}

        for message in payload.split(";"):

            message = message.strip()

            if not message:

                continue

            match = cls.MESSAGE_PATTERN.fullmatch(message)

            if match is None:

                continue

            parameter, value = match.group(1), match.group(2).strip()

            # An unanswered query can be echoed back verbatim before
            # the real reply arrives in a later chunk (e.g. "Z1POW?",
            # the "?" left in place of a real value) - never mistake
            # that echo for a genuine value. This is a real risk here:
            # the reference anthemav library's own message parser
            # would otherwise store the literal "?" as if it were the
            # power/input/volume/mute state.
            if not value or value == "?":

                continue

            if parameter == "POW" and value not in {"0", "1"}:

                continue

            if parameter == "MUT" and value not in {"0", "1"}:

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
                        (query + ";").encode("ascii")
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
            or any(character in value for character in ";\r\n")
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
                    (value + ";").encode("ascii")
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
            "Z1POW1" if enabled else "Z1POW0"
        )

    def select_input(self, source):

        return self._send(
            "Z1INP" + self.validate_input(source)
        )

    def set_muted(self, muted):

        if not isinstance(muted, bool):

            raise ReceiverControlError(
                "StreamGaffer refused an invalid receiver mute request."
            )

        return self._send(
            "Z1MUT1" if muted else "Z1MUT0"
        )

    def status(self):

        responses = self._query()

        if not responses:

            raise ReceiverUnavailableError(
                "The receiver returned no readable status."
            )

        power = responses.get("POW")
        muted = responses.get("MUT")

        return ReceiverStatus(
            adapter=self.adapter_id,
            name=self.adapter_name,
            host=self.host,
            available=True,
            capabilities=self.CAPABILITIES,
            power=(
                "on"
                if power == "1"
                else "standby"
                if power == "0"
                else None
            ),
            selected_input=responses.get("INP"),
            volume_db=self._volume(responses.get("VOL")),
            muted=(
                muted == "1"
                if muted in {"0", "1"}
                else None
            ),
            sound_mode=responses.get("ALM"),
        )
