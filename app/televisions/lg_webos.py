import ipaddress
import json
import re
import ssl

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


class LGWebOSTelevision(TelevisionAdapter):

    adapter_id = "lg_webos"
    adapter_name = "LG OLED / webOS"
    SECURE_SETTINGS_KEY = SecureSettingsStore.LG_WEBOS_CLIENT_KEY
    HOST_PATTERN = re.compile(
        r"^(?=.{1,253}$)(?!-)(?:[A-Za-z0-9-]{1,63}\.)*"
        r"[A-Za-z0-9][A-Za-z0-9-]{0,62}$"
    )
    CAPABILITIES = TelevisionCapabilities(
        power_state=True,
        foreground_app=True,
        picture_mode=True,
        control=False,
    )
    READ_PERMISSIONS = (
        "READ_APP_STATUS",
        "READ_CURRENT_CHANNEL",
        "READ_INPUT_DEVICE_LIST",
        "READ_NETWORK_STATE",
        "READ_POWER_STATE",
        "READ_RUNNING_APPS",
        "READ_SETTINGS",
    )
    READ_ENDPOINTS = {
        "power": "ssap://com.webos.service.tvpower/power/getPowerState",
        "app": "ssap://com.webos.applicationManager/getForegroundAppInfo",
        "system": "ssap://system/getSystemInfo",
        "picture": "ssap://settings/getSystemSettings",
    }

    def __init__(
        self,
        host,
        timeout=1.5,
        pairing_timeout=30.0,
        connection_factory=None,
    ):
        self.host = self.validate_host(host)
        self.timeout = float(timeout)
        self.pairing_timeout = float(pairing_timeout)
        self.connection_factory = (
            connection_factory or websocket.create_connection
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

    @classmethod
    def _registration_message(cls, client_key=None, force_pairing=False):
        payload = {
            "forcePairing": bool(force_pairing),
            "pairingType": "PROMPT",
            "manifest": {
                "manifestVersion": 1,
                "appVersion": "1.0",
                "permissions": list(cls.READ_PERMISSIONS),
            },
        }
        if client_key:
            payload["client-key"] = str(client_key)
        return {"id": "register_0", "type": "register", "payload": payload}

    def _connect(self, timeout):
        last_error = None
        for url in (
            f"wss://{self.host}:3001/",
            f"ws://{self.host}:3000/",
        ):
            options = {
                "timeout": timeout,
                "suppress_origin": True,
            }
            if url.startswith("wss:"):
                options["sslopt"] = {
                    "cert_reqs": ssl.CERT_NONE,
                    "check_hostname": False,
                }
            try:
                return self.connection_factory(url, **options)
            except Exception as error:
                last_error = error
        raise TelevisionUnavailableError(
            "The LG television did not answer StreamGaffer's read-only connection."
        ) from last_error

    @staticmethod
    def _receive(connection):
        try:
            raw = connection.recv()
        except websocket.WebSocketTimeoutException as error:
            raise TelevisionUnavailableError(
                "The LG television did not respond in time."
            ) from error
        try:
            message = json.loads(raw)
        except Exception as error:
            raise TelevisionUnavailableError(
                "The LG television returned an unreadable response."
            ) from error
        return message if isinstance(message, dict) else {}

    def _register(self, connection, client_key=None, pairing=False):
        connection.send(
            json.dumps(
                self._registration_message(
                    client_key, force_pairing=pairing
                )
            )
        )
        while True:
            message = self._receive(connection)
            message_type = str(message.get("type") or "")
            if message_type == "registered":
                key = str((message.get("payload") or {}).get("client-key") or "")
                if key:
                    return key
                break
            if message_type == "error":
                break
        error_type = TelevisionPairingError if pairing else TelevisionUnavailableError
        raise error_type(
            "The LG television did not approve StreamGaffer's read-only monitor."
        )

    def pair(self):
        connection = None
        try:
            connection = self._connect(self.pairing_timeout)
            if hasattr(connection, "settimeout"):
                connection.settimeout(self.pairing_timeout)
            return self._register(connection, pairing=True)
        except TelevisionPairingError:
            raise
        except TelevisionUnavailableError as error:
            raise TelevisionPairingError(str(error)) from error
        except Exception as error:
            raise TelevisionPairingError(
                "The LG television pairing request did not complete."
            ) from error
        finally:
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass

    def _request(self, connection, request_id, endpoint, payload=None):
        if endpoint not in self.READ_ENDPOINTS.values():
            raise TelevisionUnavailableError(
                "StreamGaffer refused a non-monitoring television request."
            )
        connection.send(
            json.dumps(
                {
                    "id": request_id,
                    "type": "request",
                    "uri": endpoint,
                    "payload": payload or {},
                }
            )
        )
        while True:
            message = self._receive(connection)
            if str(message.get("id") or "") != request_id:
                continue
            if message.get("type") == "error":
                return {}
            response = message.get("payload")
            return response if isinstance(response, dict) else {}

    @staticmethod
    def _text(value):
        text = " ".join(str(value or "").split())
        return text[:120] or None

    @classmethod
    def _foreground_name(cls, value):
        app_id = cls._text(value)
        if app_id is None:
            return None
        hdmi = re.fullmatch(
            r"com\.webos\.app\.hdmi(\d+)",
            app_id,
            re.IGNORECASE,
        )
        if hdmi:
            return f"HDMI {hdmi.group(1)}"
        names = {
            "com.webos.app.livetv": "Live TV",
            "youtube.leanback.v4": "YouTube",
        }
        return names.get(app_id.casefold(), app_id)

    @classmethod
    def _picture_name(cls, value):
        picture_mode = cls._text(value)
        if picture_mode is None:
            return None
        names = {
            "filmmaker": "Filmmaker",
            "hdrfilmmaker": "HDR Filmmaker",
            "hdrcinema": "HDR Cinema",
            "dolbyhdrcinema": "Dolby Vision Cinema",
            "hdrgame": "HDR Game",
        }
        key = re.sub(r"[^a-z0-9]", "", picture_mode.casefold())
        if key in names:
            return names[key]
        friendly = re.sub(
            r"(?<=[a-z0-9])(?=[A-Z])",
            " ",
            picture_mode.replace("_", " ").replace("-", " "),
        )
        return friendly[:1].upper() + friendly[1:]

    def status(self, client_key):
        if not str(client_key or "").strip():
            raise TelevisionUnavailableError(
                "Pair the LG television from Setup before monitoring it."
            )

        connection = None
        try:
            connection = self._connect(self.timeout)
            if hasattr(connection, "settimeout"):
                connection.settimeout(self.timeout)
            self._register(connection, client_key=client_key)
            power = self._request(
                connection, "read_power", self.READ_ENDPOINTS["power"]
            )
            app = self._request(
                connection, "read_app", self.READ_ENDPOINTS["app"]
            )
            system = self._request(
                connection, "read_system", self.READ_ENDPOINTS["system"]
            )
            picture = self._request(
                connection,
                "read_picture",
                self.READ_ENDPOINTS["picture"],
                {"category": "picture", "keys": ["pictureMode"]},
            )
        except TelevisionUnavailableError:
            raise
        except Exception as error:
            raise TelevisionUnavailableError(
                "The LG television did not complete StreamGaffer's read-only status check."
            ) from error
        finally:
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass

        picture_settings = picture.get("settings") or {}
        return TelevisionStatus(
            adapter=self.adapter_id,
            name=self.adapter_name,
            available=True,
            capabilities=self.CAPABILITIES,
            model=self._text(system.get("modelName") or system.get("model")),
            power=self._text(
                power.get("state") or power.get("processing") or "on"
            ),
            foreground_app=self._foreground_name(app.get("appId")),
            picture_mode=self._picture_name(
                picture_settings.get("pictureMode")
            ),
            output_verified=False,
        )
