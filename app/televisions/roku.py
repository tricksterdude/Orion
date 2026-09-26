import ipaddress
import re
import xml.etree.ElementTree as ElementTree

import requests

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


class RokuTelevision(TelevisionAdapter):
    """Roku TV (TCL/Hisense/other brands' Roku-OS models) - read-only
    status monitoring over Roku's own published External Control
    Protocol (ECP), confirmed against developer.roku.com's own ECP docs
    and against the real, open-source `rokuecp` library (used by Home
    Assistant's Roku integration), not assumed.

    ECP is plain, unauthenticated HTTP on the local network by default -
    there is no real pairing handshake the way LG/Android TV/Samsung
    need one. `pair()` here is a one-time connectivity check (does this
    address answer ECP, and does it look like a TV rather than a Roku
    streaming stick/box) rather than a credential exchange - the stored
    "pairing" value is a fixed marker, not a secret.

    Power-state honesty note (matches rokuecp's own logic, not a richer
    guess): Roku's own device-info doc lists several power-mode values,
    but rokuecp's source only ever branches on the single literal string
    "PowerOn" - every other value is treated as "not on". Community
    reports mention lighter-sleep values like "DisplayOff"/"Headless" on
    some TVs, but those aren't in Roku's own published doc sample or in
    rokuecp's source, so this adapter doesn't invent named states for
    them either - anything other than "PowerOn" is reported as
    "standby".

    query/media-player was investigated and deliberately left out of
    status(): its own `state` field only distinguishes "play"/"pause"
    from everything else, so "nothing is playing", "the app was just
    closed", and "the TV sent an empty/malformed reply" are all
    indistinguishable through this endpoint - surfacing that as a fact
    would be a guess dressed up as data.
    """

    adapter_id = "roku"
    adapter_name = "Roku TV"
    SECURE_SETTINGS_KEY = SecureSettingsStore.ROKU_CONFIRMED
    CONFIRMED_VALUE = "confirmed"
    DEFAULT_PORT = 8060
    HOST_PATTERN = re.compile(
        r"^(?=.{1,253}$)(?!-)(?:[A-Za-z0-9-]{1,63}\.)*"
        r"[A-Za-z0-9][A-Za-z0-9-]{0,62}$"
    )
    CAPABILITIES = TelevisionCapabilities(
        power_state=True,
        foreground_app=True,
        picture_mode=False,
        control=False,
    )
    POWER_ON_VALUE = "PowerOn"

    def __init__(
        self,
        host,
        port=DEFAULT_PORT,
        timeout=1.5,
        request_get=None,
    ):
        self.host = self.validate_host(host)

        try:
            self.port = int(port)
        except (TypeError, ValueError):
            raise TelevisionConfigurationError(
                "The Roku television port is invalid."
            )

        if not 1 <= self.port <= 65535:
            raise TelevisionConfigurationError(
                "The Roku television port is invalid."
            )

        self.timeout = float(timeout)
        self.request_get = request_get or requests.get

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

    def _get_xml(self, path, error_cls):
        url = f"http://{self.host}:{self.port}{path}"

        try:
            response = self.request_get(url, timeout=self.timeout)
        except Exception as error:
            raise error_cls(
                "The Roku television did not answer StreamGaffer's "
                "read-only connection."
            ) from error

        if response.status_code != 200:
            raise error_cls(
                "The Roku television did not answer StreamGaffer's "
                "read-only connection."
            )

        try:
            return ElementTree.fromstring(response.text)
        except ElementTree.ParseError as error:
            raise error_cls(
                "The Roku television returned an unreadable response."
            ) from error

    @staticmethod
    def _require_root(root, tag, error_cls):
        # A wrong or echoed reply (e.g. a captive portal, a proxy error
        # page, or a different ECP endpoint's body) would still parse as
        # valid XML - checking the root tag catches a reply that isn't
        # actually the query we asked for, rather than trusting whatever
        # came back.
        if root.tag != tag:
            raise error_cls(
                "The Roku television sent an unexpected response."
            )

    def pair(self):
        try:
            root = self._get_xml("/query/device-info", TelevisionPairingError)
            self._require_root(root, "device-info", TelevisionPairingError)
        except TelevisionPairingError:
            raise
        except Exception as error:
            raise TelevisionPairingError(
                "The Roku television pairing request did not complete."
            ) from error

        is_tv = (root.findtext("is-tv") or "").strip().casefold()
        if is_tv and is_tv != "true":
            raise TelevisionPairingError(
                "This Roku device does not identify itself as a TV "
                "(it looks like a Roku player or stick) - choose a "
                "different television family for it."
            )

        return self.CONFIRMED_VALUE

    def status(self, client_key):
        if not str(client_key or "").strip():
            raise TelevisionUnavailableError(
                "Pair the Roku television from Setup before monitoring it."
            )

        device_root = self._get_xml(
            "/query/device-info", TelevisionUnavailableError
        )
        self._require_root(
            device_root, "device-info", TelevisionUnavailableError
        )

        model = self._text(device_root.findtext("model-name"))
        power_mode = (device_root.findtext("power-mode") or "").strip()
        power = "on" if power_mode == self.POWER_ON_VALUE else "standby"

        foreground_app = None
        try:
            app_root = self._get_xml(
                "/query/active-app", TelevisionUnavailableError
            )
            self._require_root(
                app_root, "active-app", TelevisionUnavailableError
            )
            app = app_root.find("app")
            if app is not None:
                foreground_app = self._text(app.text)
        except TelevisionUnavailableError:
            # The active app is a nice-to-have, not the core signal this
            # status check exists for - a device that answers
            # device-info but not active-app is still a real, monitored
            # television.
            foreground_app = None

        return TelevisionStatus(
            adapter=self.adapter_id,
            name=self.adapter_name,
            available=True,
            capabilities=self.CAPABILITIES,
            model=model,
            power=power,
            foreground_app=foreground_app,
            picture_mode=None,
            output_verified=False,
        )
