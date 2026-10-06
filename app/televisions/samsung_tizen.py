import base64
import ipaddress
import json
import re
import ssl
import time

import requests
import websocket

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
from app.secure_settings import SecureSettingsStore


class SamsungTizenTelevision(TelevisionAdapter):
    """Samsung Tizen TV (2018+ models, token-auth) - read-only model
    monitoring only. Written for StreamGaffer and confirmed live against a
    real Samsung QE43QN70HAUXXU. The open-source samsung-tv-ws-api project
    (LGPL-3.0) and Home Assistant's samsungtv integration (Apache-2.0) were
    consulted for protocol facts only: addresses, ports and message names.

    Two real protocol differences from LG that shaped this adapter:

    - Pairing is a single on-screen Allow/Deny prompt triggered just by
      connecting (like LG), not a typed code (unlike Android TV) - but the
      resulting token is an 8-digit number the TV itself generates, not a
      client-chosen key.
    - Samsung has no rich status query comparable to LG's ssap:// endpoints
      (no foreground-app info at all). Model info comes from a plain HTTP
      GET to the TV's own info endpoint (no auth needed).

    No power-state reading, unlike LG/Android TV - confirmed live, not
    assumed. The obvious approach (an unreachable info endpoint means the
    TV is off, the same idea LG's manual originally floated for this
    adapter) turned out to be wrong for this specific TV: both the
    unauthenticated info endpoint (port 8001) and the authenticated
    WebSocket remote-control channel (port 8002) stayed fully reachable and
    answered normally while the TV was genuinely, visibly off - it keeps
    its network stack alive, presumably for app-based wake support. The
    document's own `device.PowerState` field also reported `"on"` the
    entire time, matching the unreliability already documented in
    community sources before this was even built. There is currently no
    network signal this adapter can trust for power state on this TV, so
    it doesn't claim one - `power` always reads `None` here rather than a
    guess.
    """

    adapter_id = "samsung_tizen"
    adapter_name = "Samsung Tizen"
    SECURE_SETTINGS_KEY = SecureSettingsStore.SAMSUNG_TIZEN_TOKEN
    HOST_PATTERN = re.compile(
        r"^(?=.{1,253}$)(?!-)(?:[A-Za-z0-9-]{1,63}\.)*"
        r"[A-Za-z0-9][A-Za-z0-9-]{0,62}$"
    )
    CAPABILITIES = TelevisionCapabilities(
        power_state=False,
        foreground_app=False,
        picture_mode=False,
        control=False,
    )

    WS_PORT = 8002
    REST_PORT = 8001
    APP_NAME = "StreamGaffer"
    CONNECT_EVENT = "ms.channel.connect"
    UNAUTHORIZED_EVENT = "ms.channel.unauthorized"
    TOKEN_PATTERN = re.compile(r"^[0-9]{1,10}$")

    def __init__(
        self,
        host,
        timeout=1.5,
        pairing_timeout=30.0,
        connection_factory=None,
        request_get=None,
    ):
        self.host = self.validate_host(host)
        self.timeout = float(timeout)
        self.pairing_timeout = float(pairing_timeout)
        self.connection_factory = (
            connection_factory or websocket.create_connection
        )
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

    def _ws_url(self, token=None):
        name = base64.b64encode(
            self.APP_NAME.encode("utf-8")
        ).decode("ascii")
        query = f"name={name}"
        if token:
            query += f"&token={token}"
        return (
            f"wss://{self.host}:{self.WS_PORT}"
            f"/api/v2/channels/samsung.remote.control?{query}"
        )

    def _connect(self, timeout, token=None):
        try:
            return self.connection_factory(
                self._ws_url(token),
                timeout=timeout,
                suppress_origin=True,
                sslopt={
                    "cert_reqs": ssl.CERT_NONE,
                    "check_hostname": False,
                },
            )
        except Exception as error:
            raise TelevisionUnavailableError(
                "The Samsung television did not answer StreamGaffer's "
                "read-only connection."
            ) from error

    @staticmethod
    def _parse(raw):
        try:
            message = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        return message if isinstance(message, dict) else {}

    def _await_connect_event(self, connection, timeout):
        deadline = time.monotonic() + timeout

        while True:
            remaining = deadline - time.monotonic()

            if remaining <= 0:
                raise TelevisionUnavailableError(
                    "The Samsung television did not respond in time."
                )

            if hasattr(connection, "settimeout"):
                connection.settimeout(remaining)

            try:
                raw = connection.recv()
            except Exception as error:
                raise TelevisionUnavailableError(
                    "The Samsung television closed the connection."
                ) from error

            message = self._parse(raw)
            event = str(message.get("event") or "")

            if event == self.CONNECT_EVENT:
                return message

            if event == self.UNAUTHORIZED_EVENT:
                raise TelevisionPairingError(
                    "The Samsung television declined StreamGaffer's "
                    "pairing request."
                )

            # Anything else (e.g. another client's connect/disconnect
            # notification) isn't the answer to our own request - keep
            # waiting until the deadline.

    def pair(self):
        connection = None

        try:
            connection = self._connect(self.pairing_timeout)
            message = self._await_connect_event(
                connection, self.pairing_timeout
            )
            token = str((message.get("data") or {}).get("token") or "")

            if not self.TOKEN_PATTERN.fullmatch(token):
                raise TelevisionPairingError(
                    "The Samsung television did not send a valid "
                    "pairing token."
                )

            return token
        except TelevisionPairingError:
            raise
        except TelevisionUnavailableError as error:
            raise TelevisionPairingError(str(error)) from error
        except Exception as error:
            raise TelevisionPairingError(
                "The Samsung television pairing request did not complete."
            ) from error
        finally:
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass

    @staticmethod
    def _text(value):
        text = " ".join(str(value or "").split())
        return text[:120] or None

    def _device_info(self):
        try:
            response = self.request_get(
                f"http://{self.host}:{self.REST_PORT}/api/v2/",
                timeout=self.timeout,
            )
        except Exception:
            return None

        if response.status_code != 200:
            return None

        try:
            document = response.json()
        except ValueError:
            return None

        return document if isinstance(document, dict) else None

    def _token_accepted(self, client_key):
        # status() used to only check that a token had ever been
        # saved, never that the TV still accepts it - re-pairing the
        # TV with something else, or a factory reset, left StreamGaffer
        # reporting "paired" forever with a token the TV had actually
        # already forgotten. Reuses the same connect/await-event
        # handshake pair() itself uses, just with the existing token
        # instead of requesting a new one, and without pair()'s long
        # 30s wait for an on-screen prompt - the TV answers a
        # known-good token immediately, with no prompt involved.
        connection = None

        try:
            connection = self._connect(self.timeout, token=client_key)
            self._await_connect_event(connection, self.timeout)
        except TelevisionPairingError:
            return False
        finally:
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass

        return True

    def status(self, client_key):
        if not str(client_key or "").strip():
            raise TelevisionUnavailableError(
                "Pair the Samsung television from Setup before "
                "monitoring it."
            )

        if not self._token_accepted(client_key):
            raise TelevisionUnavailableError(
                "The Samsung television no longer accepts "
                "StreamGaffer's saved pairing - pair it again from "
                "Setup."
            )

        document = self._device_info()

        if document is None:
            # Confirmed live: unlike the original assumption, this is a
            # genuine monitoring failure, not an off-state signal - this
            # TV stays reachable on its info endpoint even when visibly
            # off, so an unreachable response here means something is
            # actually wrong (wrong address, network issue), the same
            # posture LG's adapter already takes.
            raise TelevisionUnavailableError(
                "The Samsung television did not answer StreamGaffer's "
                "read-only status check."
            )

        device = document.get("device")
        device = device if isinstance(device, dict) else {}

        return TelevisionStatus(
            adapter=self.adapter_id,
            name=self.adapter_name,
            available=True,
            capabilities=self.CAPABILITIES,
            model=self._text(
                device.get("modelName") or device.get("model")
            ),
            power=None,
            output_verified=False,
        )
