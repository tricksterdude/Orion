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


class RotelReceiver(ReceiverAdapter):

    # Rotel's current-generation ASCII RS232/IP protocol, confirmed
    # from Rotel's own published command lists. Rotel actually
    # publishes two different flavours of this ASCII protocol across
    # their line: their integrated amplifiers (A12/A14 etc.) terminate
    # every status reply with "$" and use "get"-less query words like
    # "power?", while their surround receivers/processors (RSP-1582
    # and siblings - the models this project actually targets)
    # terminate every command AND reply with "!" and use explicit
    # "get_current_power!"-style query words. This adapter follows the
    # RSP-series (receiver/processor) form, since that is Rotel's
    # actual AV-receiver product line, not the amplifier one.
    adapter_id = "rotel"
    adapter_name = "Rotel"
    DEFAULT_PORT = 9596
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
    # Rotel's own command list already uses plain, readable source
    # words ("cd", "video3", "usb", "bal_xlr", "multi_input", ...)
    # as the literal wire command - which inputs actually exist (how
    # many "videoN"/"coaxN"/"optN" slots, whether "phono" or "bal_xlr"
    # is fitted) genuinely varies by model, so the exact word from the
    # receiver's own command list is accepted as-is rather than
    # guessing a fixed list here.
    INPUT_PATTERN = re.compile(
        r"^[a-z][a-z0-9_]{0,31}$"
    )
    # Words that fit the pattern but are other Rotel commands (power_off,
    # mute_on, volume_down ...). A mistyped input name must never become
    # one of these and be sent at the start of a film.
    COMMAND_PREFIXES = (
        "power_",
        "mute_",
        "volume_",
        "vol_",
        "bass_",
        "treble_",
        "balance_",
        "tone_",
        "dsp_",
        "display_",
        "dimmer_",
        "get_",
    )
    # RSP-1582's own spec documents two different volume feedback
    # formats depending on firmware/HDMI generation: a dB string
    # ("-74.5db") on older HDMI 1.4 units, or a flat 00-96 numeric
    # level on HDMI 2.0a-updated units. Both are accepted on read;
    # which one a given unit sends is a firmware fact, not something
    # this adapter can choose.
    VOLUME_DB_PATTERN = re.compile(
        r"^(-?\d{1,3}(?:\.\d)?)db$"
    )
    VOLUME_LEVEL_PATTERN = re.compile(
        r"^\d{1,3}$"
    )
    QUERIES = (
        "get_current_power!",
        "get_current_source!",
        "get_volume!",
        "get_mute_status!",
        "get_dsp_mode!",
    )
    PARAMETERS = (
        "power",
        "source",
        "volume",
        "mute",
        "dsp_mode",
    )
    MESSAGE_PATTERN = re.compile(
        r"^(power|source|volume|mute|dsp_mode)=(.+)$"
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

        source = str(value or "").strip().casefold()

        if not cls.INPUT_PATTERN.fullmatch(source) or source.startswith(
            cls.COMMAND_PREFIXES
        ):

            raise ReceiverConfigurationError(
                "The receiver input must be a lowercase source word "
                "from the receiver's own command list (e.g. cd, "
                "video3, usb, bluetooth)."
            )

        return source

    @classmethod
    def _volume(cls, value):

        raw = str(value or "").strip().casefold()

        match = cls.VOLUME_DB_PATTERN.fullmatch(raw)

        if match is not None:

            try:

                return round(float(match.group(1)), 1)

            except ValueError:

                return None

        if cls.VOLUME_LEVEL_PATTERN.fullmatch(raw):

            try:

                return float(raw)

            except ValueError:

                return None

        return None

    @classmethod
    def _responses(cls, payload):

        responses = {}

        # Rotel delimits every command AND every reply with "!" alone
        # (no other separator) - so the raw stream is just a sequence
        # of "!"-terminated tokens. A query word we sent (e.g.
        # "get_current_power!") contains no "=", while every real
        # reply is always "key=value!" - so an unanswered query being
        # echoed back verbatim can never be mistaken for a real value,
        # the same class of bug the Yamaha/Denon/NAD adapters guard
        # against explicitly for their own echo markers.
        for message in payload.split("!"):

            message = message.strip()

            if not message:

                continue

            match = cls.MESSAGE_PATTERN.fullmatch(message)

            if match is None:

                continue

            parameter, value = match.group(1), match.group(2).strip()

            if not value:

                continue

            if parameter == "power" and value not in {
                "on",
                "standby",
            }:

                continue

            if parameter == "mute" and value not in {
                "on",
                "off",
            }:

                continue

            if parameter == "volume" and cls._volume(value) is None:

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

                    connection.sendall(query.encode("ascii"))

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
            or any(character in value for character in "!\r\n")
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
                    (value + "!").encode("ascii")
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
            "power_on" if enabled else "power_off"
        )

    def select_input(self, source):

        return self._send(self.validate_input(source))

    def set_muted(self, muted):

        if not isinstance(muted, bool):

            raise ReceiverControlError(
                "StreamGaffer refused an invalid receiver mute request."
            )

        return self._send(
            "mute_on" if muted else "mute_off"
        )

    def status(self):

        responses = self._query()

        if not responses:

            raise ReceiverUnavailableError(
                "The receiver returned no readable status."
            )

        power = responses.get("power")
        muted = responses.get("mute")

        return ReceiverStatus(
            adapter=self.adapter_id,
            name=self.adapter_name,
            host=self.host,
            available=True,
            capabilities=self.CAPABILITIES,
            power=power,
            selected_input=responses.get("source"),
            volume_db=self._volume(responses.get("volume")),
            muted=(
                muted == "on"
                if muted in {"on", "off"}
                else None
            ),
            sound_mode=responses.get("dsp_mode"),
        )
