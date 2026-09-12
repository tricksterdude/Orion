import ipaddress
import re
from urllib.parse import urlsplit

import requests

from app.local_configuration import local_configuration
from app.secure_settings import SecureSettingsError, SecureSettingsStore


class JellyfinConfigurationError(RuntimeError):
    pass


class JellyfinController:

    REQUEST_TIMEOUT = 3.0
    CLIENT_NAME = "Orion"
    DEVICE_NAME = "Orion"
    DEVICE_ID = "orion-home-cinema"
    CLIENT_VERSION = "1.0"
    HOST_PATTERN = re.compile(
        r"^(?=.{1,253}$)(?!-)(?:[A-Za-z0-9-]{1,63}\.)*"
        r"[A-Za-z0-9][A-Za-z0-9-]{0,62}$"
    )

    def __init__(
        self,
        configuration=None,
        secure_settings=None,
        session=None,
    ):

        self.configuration = (
            configuration or local_configuration
        )
        self.secure_settings = (
            secure_settings or SecureSettingsStore()
        )
        self.session = session or requests

    @classmethod
    def validate_host(cls, value):

        raw = str(value or "").strip()

        if not raw:
            return ""

        candidate = raw

        if not candidate.lower().startswith(
            ("http://", "https://")
        ):
            candidate = f"http://{candidate}"

        parsed = urlsplit(candidate)

        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path not in ("", "/")
        ):
            raise JellyfinConfigurationError(
                "Enter a valid Jellyfin server address, like "
                "192.168.1.50:8096."
            )

        hostname = parsed.hostname

        try:
            address = ipaddress.ip_address(hostname)

            if not (
                address.is_private
                or address.is_loopback
                or address.is_link_local
            ):
                raise JellyfinConfigurationError(
                    "The Jellyfin server must use a local network "
                    "address."
                )

        except ValueError:

            if not cls.HOST_PATTERN.fullmatch(hostname):
                raise JellyfinConfigurationError(
                    "Enter a valid Jellyfin server address."
                )

        return raw

    def _host(self):

        try:
            media = self.configuration.read("media")
            playback = media.get("playback") or {}
        except Exception:
            return ""

        return str(playback.get("jellyfin_host") or "").strip()

    def _base_url(self):

        host = self._host()

        if not host:
            return ""

        if not host.lower().startswith(
            ("http://", "https://")
        ):
            host = f"http://{host}"

        return host.rstrip("/")

    def _api_key(self):

        try:
            return self.secure_settings.get(
                self.secure_settings.JELLYFIN_API_KEY
            ) or ""
        except SecureSettingsError:
            return ""

    def is_configured(self):

        return bool(self._base_url() and self._api_key())

    def _auth_header(self):

        return (
            'MediaBrowser Token="{token}", '
            'Client="{client}", Device="{device}", '
            'DeviceId="{device_id}", Version="{version}"'
        ).format(
            token=self._api_key(),
            client=self.CLIENT_NAME,
            device=self.DEVICE_NAME,
            device_id=self.DEVICE_ID,
            version=self.CLIENT_VERSION,
        )

    def _get(self, path):

        base_url = self._base_url()

        if not base_url:
            return None

        try:
            response = self.session.get(
                f"{base_url}{path}",
                headers={"Authorization": self._auth_header()},
                timeout=self.REQUEST_TIMEOUT,
            )
        except Exception:
            return None

        if response.status_code != 200:
            return None

        try:
            return response.json()
        except ValueError:
            return None

    def is_reachable(self):

        return self._get("/Sessions") is not None

    def now_playing(self):

        sessions = self._get("/Sessions")

        if not isinstance(sessions, list):
            return None

        for session in sessions:
            if isinstance(session, dict) and session.get(
                "NowPlayingItem"
            ):
                return session

        return None
