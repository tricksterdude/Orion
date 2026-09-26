import ipaddress
import re
import socket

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


class ArcamReceiver(ReceiverAdapter):

    # Arcam's own AVR IP/RS232 control protocol (confirmed against
    # Arcam's published "Custom Installation Notes" PDFs and the
    # arcam_fmj library that backs Home Assistant's own Arcam
    # integration - a real, working, community-maintained
    # cross-check). Every command and reply is a short binary frame:
    # STR(0x21) Zn Cc [Ac] Dl Data... ETR(0x0D) - a start byte, a zone
    # byte, a command-code byte, an answer-code byte (replies only),
    # a data-length byte, the data itself, then an end byte. There is
    # no checksum in this protocol, unlike some other binary AV
    # control formats.
    adapter_id = "arcam"
    adapter_name = "Arcam"
    DEFAULT_PORT = 50000
    HOST_PATTERN = re.compile(
        r"^(?=.{1,253}$)(?!-)(?:[A-Za-z0-9-]{1,63}\.)*"
        r"[A-Za-z0-9][A-Za-z0-9-]{0,62}$"
    )
    # Reading power/volume/mute/source is a plain, universally
    # documented direct command on every Arcam AVR. Writing them is
    # not: Arcam's own AVR-series firmware (as opposed to their
    # separate SA-series pre/power-amp line) only accepts power, mute
    # and source *changes* as simulated remote-control (RC5) keypresses
    # rather than a direct write - and the exact RC5 keypress for mute
    # and source selection genuinely differs between Arcam's own
    # model generations (450/860/HDA-series), so only power - whose
    # RC5 code is confirmed stable across all of those generations for
    # zone 1 - is implemented as a control action here. Mute is
    # therefore read-only for now; source select is offered as a
    # direct protocol write (a real, documented command every model
    # accepts as *input*, even if some firmware still expects the RC5
    # form instead of acting on it).
    CAPABILITIES = ReceiverCapabilities(
        power=True,
        selected_input=True,
        volume=True,
        mute=False,
        sound_mode=False,
        signal_format=False,
        control=True,
    )

    STR = b"\x21"
    ETR = b"\x0d"
    ZONE = 1

    CC_POWER = 0x00
    CC_VOLUME = 0x0D
    CC_MUTE = 0x0E
    CC_SOURCE = 0x1D
    CC_SIMULATE_RC5 = 0x08

    AC_STATUS_UPDATE = 0x00

    REQUEST_STATUS = 0xF0

    # The zone-1 RC5 "system, command" pair for power - confirmed
    # identical across Arcam's 450/860/HDA/SA model generations by the
    # arcam_fmj library (the code this project could actually verify
    # against, per SH256E/SH289E "AV RC5 command codes").
    RC5_POWER_ON = bytes([16, 123])
    RC5_POWER_OFF = bytes([16, 124])

    # A raw two-digit hex code (exactly what Arcam's own protocol PDF
    # lists per source, per model) is always correct regardless of
    # model - unlike Onkyo, no aliases are offered here at all, since
    # Arcam's source byte values were found to differ completely
    # between model generations (450-series vs 860/HDA-series use
    # entirely different byte values for the same physical input),
    # so there is no subset that is safe to assume stable.
    INPUT_CODE_PATTERN = re.compile(r"^[0-9A-Fa-f]{2}$")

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

        if not cls.INPUT_CODE_PATTERN.fullmatch(source):

            raise ReceiverConfigurationError(
                "The receiver input must be a two-digit source code "
                "from the receiver's own IP control reference (e.g. 08)."
            )

        return source.upper()

    @classmethod
    def _pack(cls, cc, data):

        body = bytes([cls.ZONE, cc, len(data)]) + data

        return cls.STR + body + cls.ETR

    @classmethod
    def _unpack_responses(cls, buffer):

        responses = []

        while True:

            start = buffer.find(cls.STR)

            if start < 0:

                buffer = b""
                break

            if len(buffer) < start + 5:

                buffer = buffer[start:]
                break

            zn = buffer[start + 1]
            cc = buffer[start + 2]
            ac = buffer[start + 3]
            length = buffer[start + 4]
            end = start + 5 + length

            if len(buffer) < end + 1:

                buffer = buffer[start:]
                break

            data = buffer[start + 5:end]

            if buffer[end:end + 1] != cls.ETR:

                # Not a valid frame at this position (or an echoed,
                # differently-shaped command frame lining up
                # coincidentally) - skip past the start byte and keep
                # looking rather than trusting misaligned bytes.
                buffer = buffer[start + 1:]
                continue

            responses.append((zn, cc, ac, data))
            buffer = buffer[end + 1:]

        return responses, buffer

    def _transact(self, requests):

        try:

            connection = self.connection_factory(
                (self.host, self.port),
                timeout=self.timeout,
            )

            with connection:

                if hasattr(connection, "settimeout"):

                    connection.settimeout(self.timeout)

                for cc, data in requests:

                    connection.sendall(self._pack(cc, data))

                buffer = b""
                results = {}
                wanted = {cc for cc, _ in requests}

                while len(results) < len(wanted):

                    try:

                        chunk = connection.recv(4096)

                    except socket.timeout:

                        break

                    if not chunk:

                        break

                    buffer += chunk
                    responses, buffer = self._unpack_responses(buffer)

                    for zn, cc, ac, data in responses:

                        if zn != self.ZONE or cc not in wanted:

                            continue

                        # Only a STATUS_UPDATE answer carries a real
                        # value - the other answer codes are error
                        # replies (invalid zone/command/parameter/
                        # length, or "not valid right now"), and must
                        # never be read as if they were data.
                        if ac == self.AC_STATUS_UPDATE:

                            results[cc] = data

        except (OSError, ValueError, TypeError) as error:

            raise ReceiverUnavailableError(
                "The receiver did not answer StreamGaffer's read-only "
                "status request."
            ) from error

        return results

    def _control(self, cc, data):

        try:

            connection = self.connection_factory(
                (self.host, self.port),
                timeout=self.timeout,
            )

            with connection:

                if hasattr(connection, "settimeout"):

                    connection.settimeout(self.timeout)

                connection.sendall(self._pack(cc, data))

                buffer = b""

                while True:

                    try:

                        chunk = connection.recv(4096)

                    except socket.timeout:

                        break

                    if not chunk:

                        break

                    buffer += chunk
                    responses, buffer = self._unpack_responses(buffer)

                    for zn, response_cc, ac, _ in responses:

                        if zn != self.ZONE or response_cc != cc:

                            continue

                        if ac != self.AC_STATUS_UPDATE:

                            raise ReceiverControlError(
                                "The receiver rejected StreamGaffer's "
                                "control request."
                            )

                        return True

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

        return self._control(
            self.CC_SIMULATE_RC5,
            self.RC5_POWER_ON if enabled else self.RC5_POWER_OFF,
        )

    def select_input(self, source):

        code = self.validate_input(source)

        return self._control(
            self.CC_SOURCE,
            bytes([int(code, 16)]),
        )

    @staticmethod
    def _byte(data):

        if not data:

            return None

        return data[0]

    def status(self):

        results = self._transact(
            [
                (self.CC_POWER, bytes([self.REQUEST_STATUS])),
                (self.CC_VOLUME, bytes([self.REQUEST_STATUS])),
                (self.CC_MUTE, bytes([self.REQUEST_STATUS])),
                (self.CC_SOURCE, bytes([self.REQUEST_STATUS])),
            ]
        )

        if not results:

            raise ReceiverUnavailableError(
                "The receiver returned no readable status."
            )

        power = self._byte(results.get(self.CC_POWER))
        volume = self._byte(results.get(self.CC_VOLUME))
        # Arcam's MUTE byte is the inverse of the usual convention:
        # 0x00 means muted (on), 0x01 means unmuted (off) - confirmed
        # against the arcam_fmj library's own get_mute()/set_mute().
        mute = self._byte(results.get(self.CC_MUTE))
        source = self._byte(results.get(self.CC_SOURCE))

        return ReceiverStatus(
            adapter=self.adapter_id,
            name=self.adapter_name,
            host=self.host,
            available=True,
            capabilities=self.CAPABILITIES,
            power=(
                "on"
                if power == 0x01
                else "standby"
                if power == 0x00
                else None
            ),
            selected_input=(
                f"{source:02X}" if source is not None else None
            ),
            volume_db=float(volume) if volume is not None else None,
            muted=(
                mute == 0x00
                if mute in {0x00, 0x01}
                else None
            ),
            sound_mode=None,
        )
