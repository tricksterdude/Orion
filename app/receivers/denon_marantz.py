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


class DenonMarantzReceiver(ReceiverAdapter):

    adapter_id = "denon_marantz"
    adapter_name = "Denon / Marantz"
    DEFAULT_PORT = 23
    QUERY_INTERVAL = 0.05
    HOST_PATTERN = re.compile(
        r"^(?=.{1,253}$)(?!-)(?:[A-Za-z0-9-]{1,63}\.)*"
        r"[A-Za-z0-9][A-Za-z0-9-]{0,62}$"
    )
    CAPABILITIES = ReceiverCapabilities(
        power=True,
        selected_input=True,
        volume=True,
        set_volume=True,
        mute=True,
        sound_mode=True,
        signal_format=False,
        control=True,
    )
    INPUT_PATTERN = re.compile(
        r"^[A-Z0-9][A-Z0-9./_-]{0,31}$"
    )
    QUERIES = (
        "PW?",
        "SI?",
        "MV?",
        "MU?",
        "MS?",
    )
    # How long a cached reading of the receiver's own configured max
    # volume is trusted before set_volume() re-checks it over the
    # network. It's a physical safety setting changed through the
    # receiver's own menu, not something that moves during normal use,
    # so a coarse cache is safe. Confirmed live 2026-09-29: without
    # this, every single volume change queried full status (PW/SI/MV/
    # MU/MS, one full round trip) just to read MVMAX, on top of the
    # existing status() call the API route already makes for its
    # response - a receiver that only accepts one control connection
    # at a time falls further and further behind a fast-dragged slider
    # as each request waits its turn, which looked like the UI
    # "bouncing back" toward the receiver's actual (lagging) position.
    VOLUME_MAX_CACHE_SECONDS = 300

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
        self._volume_max_cache = None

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

        source = str(value or "").strip().upper()

        if not cls.INPUT_PATTERN.fullmatch(source):

            raise ReceiverConfigurationError(
                "The receiver input must be a short source name such as AUX1, TV or GAME."
            )

        return source

    @staticmethod
    def _volume(value):

        raw = str(value or "").strip()

        if not raw.isdigit() or len(raw) not in {2, 3}:

            return None

        level = (
            float(raw) / 10
            if len(raw) == 3
            else float(raw)
        )

        return round(level - 80, 1)

    @staticmethod
    def _responses(payload):

        responses = {}

        for line in payload.replace("\n", "\r").split("\r"):

            line = line.strip()

            if not line:

                continue

            # MVMAX must be checked before the plain MV prefix below -
            # "MVMAX 735" starts with "MV" too, so MV would otherwise
            # match first and (correctly) reject "MAX 735" as not a
            # real volume reading, silently dropping the receiver's
            # own reported maximum instead of reading it under its own
            # key.
            for prefix in ("PW", "SI", "MVMAX", "MV", "MU", "MS"):

                if line.startswith(prefix) and len(line) > len(prefix):

                    value = line[len(prefix):].strip()

                    if prefix == "PW" and value not in {
                        "ON",
                        "STANDBY",
                    }:

                        continue

                    if prefix == "MU" and value not in {
                        "ON",
                        "OFF",
                    }:

                        continue

                    if prefix in ("MV", "MVMAX") and not (
                        value.isdigit()
                        and len(value) in {2, 3}
                    ):

                        continue

                    if value == "?":

                        continue

                    responses[prefix] = value
                    break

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
                        (query + "\r").encode("ascii")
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
                        prefix in self._responses(
                            b"".join(chunks).decode(
                                "ascii",
                                errors="ignore",
                            )
                        )
                        for prefix in (
                            "PW",
                            "SI",
                            "MV",
                            "MU",
                            "MS",
                        )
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
            or len(value) > 40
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
                    (value + "\r").encode("ascii")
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
            "PWON" if enabled else "PWSTANDBY"
        )

    def select_input(self, source):

        return self._send(
            "SI" + self.validate_input(source)
        )

    def set_muted(self, muted):

        if not isinstance(muted, bool):

            raise ReceiverControlError(
                "StreamGaffer refused an invalid receiver mute request."
            )

        return self._send(
            "MUON" if muted else "MUOFF"
        )

    def _cached_volume_max(self):

        if self._volume_max_cache is not None:

            value, fetched_at = self._volume_max_cache

            if (
                time.monotonic() - fetched_at
                < self.VOLUME_MAX_CACHE_SECONDS
            ):

                return value

        value = self.status().volume_max_db
        self._volume_max_cache = (value, time.monotonic())

        return value

    def set_volume(self, level_db):

        try:
            level_db = float(level_db)
        except (TypeError, ValueError):
            raise ReceiverControlError(
                "StreamGaffer refused an invalid receiver volume "
                "request."
            )

        raw_level = round(level_db + 80, 1)

        if not 0 <= raw_level <= 99:
            raise ReceiverControlError(
                "StreamGaffer refused a receiver volume outside the "
                "supported range."
            )

        # Denon's own protocol ceiling (raw 99 / 19.0dB) is rarely the
        # real limit - most receivers have their own lower configured
        # safety maximum (MVMAX), and simply ignore any MV command
        # above it rather than erroring, silently doing nothing.
        # Confirmed live 2026-09-29 against a real receiver: MVMAX read
        # back as 73.5 (-6.5dB), and requesting 19.0dB left the volume
        # completely unchanged instead of clamping or refusing. Check
        # the receiver's own max (cached - see VOLUME_MAX_CACHE_SECONDS
        # above) so StreamGaffer can refuse clearly instead of sending
        # a command that would just be silently dropped.
        volume_max_db = self._cached_volume_max()

        if (
            volume_max_db is not None
            and level_db > volume_max_db
        ):
            raise ReceiverControlError(
                "StreamGaffer refused a volume above the receiver's "
                f"own configured maximum ({volume_max_db} dB)."
            )

        # The exact reverse of _volume() above - Denon's own protocol
        # only accepts whole-dB two-digit commands ("MV50") or
        # half-dB-step three-digit ones with the level x10 ("MV505"),
        # never finer than that.
        if raw_level == int(raw_level):
            command = f"MV{int(raw_level):02d}"
        elif raw_level * 2 == int(raw_level * 2):
            command = f"MV{int(round(raw_level * 10)):03d}"
        else:
            raise ReceiverControlError(
                "StreamGaffer refused a receiver volume finer than "
                "the half-decibel steps Denon/Marantz actually "
                "supports."
            )

        return self._send(command)

    def status(self):

        responses = self._query()

        if not responses:

            raise ReceiverUnavailableError(
                "The receiver returned no readable status."
            )

        power = responses.get("PW")
        muted = responses.get("MU")

        return ReceiverStatus(
            adapter=self.adapter_id,
            name=self.adapter_name,
            host=self.host,
            available=True,
            capabilities=self.CAPABILITIES,
            power=(
                "on"
                if power == "ON"
                else "standby"
                if power == "STANDBY"
                else power.casefold()
                if power
                else None
            ),
            selected_input=responses.get("SI"),
            volume_db=self._volume(responses.get("MV")),
            volume_max_db=self._volume(responses.get("MVMAX")),
            muted=(
                muted == "ON"
                if muted in {"ON", "OFF"}
                else None
            ),
            sound_mode=responses.get("MS"),
        )
