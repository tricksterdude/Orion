import ipaddress
import re
import warnings

import requests
import urllib3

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

# Vizio's local API only ever presents a self-signed certificate, so
# certificate verification has to be skipped for it, and urllib3 warns on
# every call. The warning is hidden only for the one television's own
# address (see _hide_certificate_warning), never for the whole app: a
# module-level urllib3.disable_warnings() would also hide the same warning
# from any other code that skips verification by mistake.


class VizioSmartCastTelevision(TelevisionAdapter):
    """Vizio SmartCast TV - read-only status monitoring over Vizio's own
    JSON-over-HTTPS local API. Written for StreamGaffer. The open-source
    `pyvizio` project (github.com/raman325/pyvizio, MIT licence) was
    consulted for protocol facts only: endpoints, ports, field names and
    pairing steps.

    Two real protocol details that shaped this adapter, both taken from
    pyvizio's source as facts rather than guessed:

    - Pairing is a genuine two-step PIN flow like Android TV's, but over
      plain HTTP PUT requests rather than a persistent socket: PUT
      /pairing/start makes the TV show an on-screen PIN and returns a
      challenge type + request token; PUT /pairing/pair sends that PIN
      back alongside the same challenge type/token and returns the
      AUTH_TOKEN to store.
    - The API can return a plain HTTP 200 while still describing a
      failure only inside the JSON body (a `STATUS.RESULT` field other
      than "success", e.g. "invalid_parameter"). Treating any HTTP 200
      as a real answer would risk accepting a rejected request (a wrong
      PIN, an expired/rejected auth token) as good data - every call
      here checks that field regardless of HTTP status.

    Model name and current input were investigated but left out of
    status(): pyvizio's own source did not confirm a model-name field on
    the endpoints this adapter verified, and "current input" (e.g.
    HDMI1/CAST) has no matching field on TelevisionStatus - mapping it
    onto `foreground_app`, which existing adapters use for a running
    app, would misrepresent what it actually is. Only the one endpoint
    this adapter could fully verify - power mode - is surfaced.
    """

    adapter_id = "vizio_smartcast"
    adapter_name = "Vizio SmartCast"
    SECURE_SETTINGS_KEY = SecureSettingsStore.VIZIO_AUTH_TOKEN
    PAIRING_REQUIRES_CODE = True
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

    # 9000 is the documented port for Vizio's TV device class (7345 is
    # used by Vizio's non-TV SmartCast speakers/soundbars) - this
    # adapter is scoped to TVs, so 9000 is used directly rather than
    # probing both.
    DEFAULT_PORT = 9000
    DEVICE_ID = "streamgaffer"
    DEVICE_NAME = "StreamGaffer"
    HEADER_AUTH = "AUTH"
    PAIRING_START_PATH = "/pairing/start"
    PAIRING_PAIR_PATH = "/pairing/pair"
    PAIRING_CANCEL_PATH = "/pairing/cancel"
    POWER_MODE_PATH = "/state/device/power_mode"
    STATUS_SUCCESS = "success"

    def __init__(
        self,
        host,
        port=DEFAULT_PORT,
        timeout=1.5,
        pairing_timeout=30.0,
        request_method=None,
    ):
        self.host = self.validate_host(host)

        try:
            self.port = int(port)
        except (TypeError, ValueError):
            raise TelevisionConfigurationError(
                "The Vizio television port is invalid."
            )

        if not 1 <= self.port <= 65535:
            raise TelevisionConfigurationError(
                "The Vizio television port is invalid."
            )

        self.timeout = float(timeout)
        self.pairing_timeout = float(pairing_timeout)
        self.request_method = request_method or requests.request
        self._hide_certificate_warning()
        self._pairing_challenge_type = None
        self._pairing_token = None

    def _hide_certificate_warning(self):
        # urllib3's message names the host it is talking to, so this rule
        # matches only requests to this television. The same warning for
        # any other address still shows. Adding an identical rule again
        # (a second adapter for the same TV) does not stack up.
        warnings.filterwarnings(
            "ignore",
            message=(
                r"Unverified HTTPS request is being made to host "
                + re.escape(f"'{self.host}'")
            ),
            category=urllib3.exceptions.InsecureRequestWarning,
        )

    @classmethod
    def validate_host(cls, value):
        host = str(value or "").strip()

        if not host or any(character in host for character in "/\\?#@"):
            raise TelevisionConfigurationError(
                "Enter only the television's local IP address or host name."
            )

        try:
            address = ipaddress.ip_address(host)
            if not (
                address.is_private
                or address.is_loopback
                or address.is_link_local
            ):
                raise TelevisionConfigurationError(
                    "The television must use a local network address."
                )
            return host
        except ValueError:
            pass

        if not cls.HOST_PATTERN.fullmatch(host):
            raise TelevisionConfigurationError(
                "The television address is invalid."
            )

        local_name = (
            "." not in host
            or host.casefold().endswith(
                (".local", ".lan", ".home", ".home.arpa", ".internal")
            )
        )
        if not local_name:
            raise TelevisionConfigurationError(
                "The television must use a local network host name."
            )
        return host

    @staticmethod
    def _text(value):
        text = " ".join(str(value or "").split())
        return text[:120] or None

    def _call(self, method, path, body=None, auth=None, error_cls=TelevisionUnavailableError):
        url = f"https://{self.host}:{self.port}{path}"
        headers = {self.HEADER_AUTH: auth} if auth else None

        try:
            response = self.request_method(
                method,
                url,
                json=body,
                headers=headers,
                timeout=self.timeout,
                verify=False,
            )
        except Exception as error:
            raise error_cls(
                "The Vizio television did not answer StreamGaffer's "
                "read-only connection."
            ) from error

        if response.status_code != 200:
            raise error_cls(
                "The Vizio television did not answer StreamGaffer's "
                "read-only connection."
            )

        try:
            document = response.json()
        except ValueError as error:
            raise error_cls(
                "The Vizio television returned an unreadable response."
            ) from error

        if not isinstance(document, dict):
            raise error_cls(
                "The Vizio television returned an unreadable response."
            )

        # A real failure (rejected PIN, expired auth token, bad
        # parameter) can arrive as plain HTTP 200 with the failure
        # recorded only in this JSON field - confirmed in pyvizio's own
        # response handling. Checking HTTP status alone would risk
        # treating a rejected request as a successful one.
        status_block = document.get("STATUS")
        status_block = status_block if isinstance(status_block, dict) else {}
        result = str(status_block.get("RESULT") or "").strip().casefold()
        if result != self.STATUS_SUCCESS:
            raise error_cls(
                "The Vizio television declined StreamGaffer's request."
            )

        return document

    def pair(self):
        raise TelevisionPairingError(
            "Vizio SmartCast pairing needs a PIN read from the "
            "television screen - start pairing, then submit the PIN."
        )

    def start_pairing(self):
        document = self._call(
            "PUT",
            self.PAIRING_START_PATH,
            body={
                "DEVICE_ID": self.DEVICE_ID,
                "DEVICE_NAME": self.DEVICE_NAME,
            },
            error_cls=TelevisionPairingError,
        )

        item = document.get("ITEM")
        item = item if isinstance(item, dict) else {}
        challenge_type = item.get("CHALLENGE_TYPE")
        token = item.get("PAIRING_REQ_TOKEN")

        if challenge_type is None or token is None:
            raise TelevisionPairingError(
                "The Vizio television did not start pairing."
            )

        self._pairing_challenge_type = challenge_type
        self._pairing_token = token
        return self.adapter_name, None

    def finish_pairing(self, code):
        if self._pairing_token is None:
            raise TelevisionPairingError(
                "Start pairing again before entering the code."
            )

        pin = str(code or "").strip()
        if not pin:
            self._reset_pairing()
            raise TelevisionPairingError(
                "Enter the PIN shown on the television screen."
            )

        try:
            document = self._call(
                "PUT",
                self.PAIRING_PAIR_PATH,
                body={
                    "DEVICE_ID": self.DEVICE_ID,
                    "CHALLENGE_TYPE": self._pairing_challenge_type,
                    "PAIRING_REQ_TOKEN": self._pairing_token,
                    "RESPONSE_VALUE": pin,
                },
                error_cls=TelevisionPairingError,
            )
        finally:
            self._reset_pairing()

        item = document.get("ITEM")
        item = item if isinstance(item, dict) else {}
        auth_token = str(item.get("AUTH_TOKEN") or "").strip()

        if not auth_token:
            raise TelevisionPairingError(
                "The Vizio television did not approve StreamGaffer's "
                "read-only monitor."
            )

        return auth_token

    def cancel_pairing(self):
        if self._pairing_token is not None:
            try:
                self._call(
                    "PUT",
                    self.PAIRING_CANCEL_PATH,
                    body={
                        "DEVICE_ID": self.DEVICE_ID,
                        "DEVICE_NAME": self.DEVICE_NAME,
                    },
                )
            except TelevisionUnavailableError:
                pass
        self._reset_pairing()

    def _reset_pairing(self):
        self._pairing_challenge_type = None
        self._pairing_token = None

    def status(self, client_key):
        token = str(client_key or "").strip()
        if not token:
            raise TelevisionUnavailableError(
                "Pair the Vizio television from Setup before monitoring it."
            )

        document = self._call(
            "GET",
            self.POWER_MODE_PATH,
            auth=token,
            error_cls=TelevisionUnavailableError,
        )

        items = document.get("ITEMS")
        items = items if isinstance(items, list) else []
        power_value = None
        for entry in items:
            if not isinstance(entry, dict):
                continue
            cname = str(entry.get("CNAME") or "").strip().casefold()
            if cname == "power_mode":
                power_value = entry.get("VALUE")
                break

        return TelevisionStatus(
            adapter=self.adapter_id,
            name=self.adapter_name,
            available=True,
            capabilities=self.CAPABILITIES,
            model=None,
            power=self._text(power_value),
            foreground_app=None,
            picture_mode=None,
            output_verified=False,
        )
