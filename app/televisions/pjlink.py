import hashlib
import ipaddress
import re
import socket

from app.secure_settings import SecureSettingsStore
from app.televisions.base import (
    TelevisionAdapter,
    TelevisionConfigurationError,
    TelevisionPairingError,
    TelevisionUnavailableError,
)
from app.televisions.models import (
    TelevisionCapabilities,
    TelevisionStatus,
)


class _LineReader:
    """Reads single CR-terminated PJLink lines off a socket, keeping any
    bytes received past the terminator for the next read. PJLink has no
    message-length prefix and no request/response ID - a naive "read
    once, split on the first CR, discard the rest" approach would lose
    the start of a second reply that arrived in the same TCP segment.
    Keeping the leftover buffer across calls avoids that."""

    def __init__(self, connection):
        self.connection = connection
        self.buffer = b""

    def read_line(self, error_cls):
        while b"\r" not in self.buffer:
            try:
                chunk = self.connection.recv(256)
            except Exception as error:
                raise error_cls(
                    "The projector connection was lost while waiting "
                    "for a response."
                ) from error

            if not chunk:
                raise error_cls(
                    "The projector closed the connection unexpectedly."
                )

            self.buffer += chunk

            if len(self.buffer) > 4096:
                raise error_cls(
                    "The projector sent an unreasonably long response."
                )

        line, _, self.buffer = self.buffer.partition(b"\r")

        try:
            return line.decode("ascii")
        except UnicodeDecodeError as error:
            raise error_cls(
                "The projector returned an unreadable response."
            ) from error


class PJLinkProjector(TelevisionAdapter):
    """PJLink projector - read-only status monitoring over the real,
    published PJLink Class 1 specification (JBMIA, version 1.04), a
    plain TCP text protocol on port 4352 used across Epson, BenQ,
    Optoma, Panasonic, Sony, JVC and most other serious projector
    brands. Verified against the specification's own PDF and
    cross-checked against the open-source `pypjlink` implementation,
    not assumed.

    Architectural decision - PJLink and this app's "pairing" model:
    every other television adapter here pairs once (an on-screen
    approval, or a typed code) and stores a persistent credential.
    PJLink's own optional security is different in kind: a plain
    password configured on the projector itself, proven on *every*
    connection via a fresh MD5(random-seed + password) challenge - there
    is no token the projector hands back to store.

    This app's Setup page currently only collects a television/
    projector address, with no field to type a password into (out of
    scope for this task to add). Given that, and that PJLink's own
    password is optional and, in practice, usually left disabled on
    single-room home-cinema installs (it exists mainly to stop
    unrelated people on a shared/corporate network from grabbing a
    projector, not to gate a single dedicated HTPC), this adapter takes
    the honest middle path:

    - A projector with no password set (the common home-cinema case) is
      fully supported: `pair()` performs a real connectivity + protocol
      check and stores a fixed, non-secret marker (there's nothing to
      remember - nothing is ever kept secret for this case).
    - A projector that asks for a password is refused with a clear,
      actionable error rather than a silent guess, both at pair() time
      and if a projector starts requiring one later.
    - The MD5 challenge-response itself (`_digest`) is implemented and
      unit-tested against the specification's own worked example, so
      the one missing piece to support a password is a UI field to
      collect it and pass it through - not the protocol code.

    Framing/echo risk: PJLink has no message ID or sequence number, so
    an ambiguous or stray CR-terminated fragment is, by the protocol's
    own design, indistinguishable from a genuine reply by framing alone
    (confirmed against pypjlink's own read-until-CR approach, which has
    the same property). This adapter guards the one thing it can:
    checking that a reply's own command code (e.g. "POWR") matches the
    command just sent before trusting its value, rather than assuming
    positional/ordering correctness is enough.
    """

    adapter_id = "pjlink"
    adapter_name = "PJLink projector"
    SECURE_SETTINGS_KEY = SecureSettingsStore.PJLINK_CONFIRMED
    CONFIRMED_VALUE = "confirmed"
    DEFAULT_PORT = 4352
    HOST_PATTERN = re.compile(
        r"^(?=.{1,253}$)(?!-)(?:[A-Za-z0-9-]{1,63}\.)*"
        r"[A-Za-z0-9][A-Za-z0-9-]{0,62}$"
    )
    CAPABILITIES = TelevisionCapabilities(
        power_state=True,
        foreground_app=False,
        picture_mode=False,
        control=False,
    )

    GREETING_PATTERN = re.compile(r"^PJLINK ([01])(?: ([0-9A-Fa-f]{8}))?$")
    RESPONSE_PATTERN = re.compile(r"^%1([A-Z0-9]{4})=(.*)$")
    AUTH_ERROR = "PJLINK ERRA"
    ERROR_CODES = ("ERR1", "ERR2", "ERR3", "ERR4")
    POWER_NAMES = {
        "0": "standby",
        "1": "on",
        "2": "cooling",
        "3": "warming up",
    }

    def __init__(
        self,
        host,
        port=DEFAULT_PORT,
        timeout=1.5,
        connection_factory=None,
    ):
        self.host = self.validate_host(host)

        try:
            self.port = int(port)
        except (TypeError, ValueError):
            raise TelevisionConfigurationError(
                "The projector port is invalid."
            )

        if not 1 <= self.port <= 65535:
            raise TelevisionConfigurationError(
                "The projector port is invalid."
            )

        self.timeout = float(timeout)
        self.connection_factory = connection_factory or socket.create_connection

    @classmethod
    def validate_host(cls, value):
        host = str(value or "").strip()

        if not host or any(character in host for character in "/\\?#@"):
            raise TelevisionConfigurationError(
                "Enter only the projector's local IP address or host name."
            )

        try:
            address = ipaddress.ip_address(host)
            if not (
                address.is_private
                or address.is_loopback
                or address.is_link_local
            ):
                raise TelevisionConfigurationError(
                    "The projector must use a local network address."
                )
            return host
        except ValueError:
            pass

        if not cls.HOST_PATTERN.fullmatch(host):
            raise TelevisionConfigurationError(
                "The projector address is invalid."
            )

        local_name = (
            "." not in host
            or host.casefold().endswith(
                (".local", ".lan", ".home", ".home.arpa", ".internal")
            )
        )
        if not local_name:
            raise TelevisionConfigurationError(
                "The projector must use a local network host name."
            )
        return host

    @staticmethod
    def _text(value):
        text = " ".join(str(value or "").split())
        return text[:120] or None

    @staticmethod
    def _digest(seed, password):
        # PJLink spec 1.04 section 5: the seed string and password
        # string are concatenated directly (no separator), then MD5'd,
        # and the lowercase hex digest is prepended directly (again no
        # separator) to the first command sent on the connection.
        # Verified against the specification's own worked example:
        # seed "498e4a67" + password "JBMIAProjectorLink" ->
        # "5d8409bc1c3fa39749434aa3a5c38682" (see test coverage).
        return hashlib.md5((seed + password).encode("utf-8")).hexdigest()

    def _connect(self, error_cls):
        try:
            connection = self.connection_factory((self.host, self.port), self.timeout)
        except Exception as error:
            raise error_cls(
                "The projector did not answer StreamGaffer's read-only "
                "connection."
            ) from error

        if hasattr(connection, "settimeout"):
            connection.settimeout(self.timeout)

        return connection

    def _handshake(self, reader, error_cls):
        greeting = reader.read_line(error_cls).strip()
        match = self.GREETING_PATTERN.match(greeting)

        if not match:
            raise error_cls(
                "The projector did not send a valid PJLink greeting."
            )

        auth_required = match.group(1) == "1"
        seed = match.group(2)

        if auth_required and not seed:
            raise error_cls(
                "The projector's PJLink greeting was missing its "
                "authentication seed."
            )

        return auth_required, seed

    def _query(self, connection, reader, body, error_cls, digest=None):
        command = f"%1{body} ?\r".encode("ascii")
        if digest:
            command = digest.encode("ascii") + command

        try:
            connection.sendall(command)
        except Exception as error:
            raise error_cls(
                "The projector connection was lost while sending a "
                "command."
            ) from error

        raw = reader.read_line(error_cls).strip()

        if raw == self.AUTH_ERROR:
            raise error_cls(
                "The projector rejected StreamGaffer's PJLink password."
            )

        match = self.RESPONSE_PATTERN.match(raw)

        # The response's own command code must match what was just
        # asked for - PJLink has no other way to correlate a reply to
        # its request, so a mismatched or unparseable line is treated
        # as a real communication failure rather than guessed at.
        if not match or match.group(1) != body:
            raise error_cls(
                f"The projector sent an unexpected reply to a {body} "
                "request."
            )

        value = match.group(2)

        if value in self.ERROR_CODES:
            return None

        return value

    def _query_power(self, connection, reader, error_cls, digest=None):
        return self._query(connection, reader, "POWR", error_cls, digest)

    def _query_input(self, connection, reader, error_cls, digest=None):
        return self._query(connection, reader, "INPT", error_cls, digest)

    def _query_mute(self, connection, reader, error_cls, digest=None):
        return self._query(connection, reader, "AVMT", error_cls, digest)

    def _query_lamp(self, connection, reader, error_cls, digest=None):
        return self._query(connection, reader, "LAMP", error_cls, digest)

    def _query_errors(self, connection, reader, error_cls, digest=None):
        return self._query(connection, reader, "ERST", error_cls, digest)

    def _query_name(self, connection, reader, error_cls, digest=None):
        return self._query(connection, reader, "NAME", error_cls, digest)

    def _query_manufacturer(self, connection, reader, error_cls, digest=None):
        return self._query(connection, reader, "INF1", error_cls, digest)

    def _query_product(self, connection, reader, error_cls, digest=None):
        return self._query(connection, reader, "INF2", error_cls, digest)

    def _query_class(self, connection, reader, error_cls, digest=None):
        return self._query(connection, reader, "CLSS", error_cls, digest)

    def pair(self):
        connection = None
        try:
            connection = self._connect(TelevisionPairingError)
            reader = _LineReader(connection)
            auth_required, _seed = self._handshake(
                reader, TelevisionPairingError
            )

            if auth_required:
                raise TelevisionPairingError(
                    "This projector has a PJLink password set. "
                    "StreamGaffer does not yet have a way to enter a "
                    "PJLink password - remove the projector's PJLink "
                    "password (or leave it blank) to pair it here."
                )

            # A real, matching POWR reply confirms this is a genuine
            # PJLink device at this address, not just an open TCP port.
            self._query_power(connection, reader, TelevisionPairingError)
            return self.CONFIRMED_VALUE
        except TelevisionPairingError:
            raise
        except TelevisionUnavailableError as error:
            raise TelevisionPairingError(str(error)) from error
        except Exception as error:
            raise TelevisionPairingError(
                "The projector pairing request did not complete."
            ) from error
        finally:
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass

    def status(self, client_key):
        if not str(client_key or "").strip():
            raise TelevisionUnavailableError(
                "Pair the projector from Setup before monitoring it."
            )

        connection = None
        try:
            connection = self._connect(TelevisionUnavailableError)
            reader = _LineReader(connection)
            auth_required, _seed = self._handshake(
                reader, TelevisionUnavailableError
            )

            if auth_required:
                # Pairing only ever succeeds for a no-password
                # projector (see class docstring) - one that later
                # turns a password on can no longer be read until it's
                # turned back off and paired again.
                raise TelevisionUnavailableError(
                    "This projector now asks for a PJLink password that "
                    "StreamGaffer cannot supply - remove the password "
                    "and pair it again."
                )

            power_code = self._query_power(
                connection, reader, TelevisionUnavailableError
            )
            manufacturer = self._query_manufacturer(
                connection, reader, TelevisionUnavailableError
            )
            product = self._query_product(
                connection, reader, TelevisionUnavailableError
            )
            name = self._query_name(
                connection, reader, TelevisionUnavailableError
            )
        except TelevisionUnavailableError:
            raise
        except Exception as error:
            raise TelevisionUnavailableError(
                "The projector did not complete StreamGaffer's "
                "read-only status check."
            ) from error
        finally:
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass

        power = self.POWER_NAMES.get(power_code) if power_code else None
        model_parts = [self._text(manufacturer), self._text(product)]
        model = " ".join(part for part in model_parts if part) or self._text(name)

        return TelevisionStatus(
            adapter=self.adapter_id,
            name=self.adapter_name,
            available=True,
            capabilities=self.CAPABILITIES,
            model=model,
            power=power,
            foreground_app=None,
            picture_mode=None,
            output_verified=False,
        )
