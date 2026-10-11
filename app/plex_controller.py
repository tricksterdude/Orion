import socket
from urllib.parse import urlsplit

import psutil
import requests

from app.local_configuration import local_configuration
from app.network_address import (
    PUBLIC_HOST,
    host_address_problem,
    is_local_network_url,
)
from app.secure_settings import SecureSettingsError, SecureSettingsStore
from app.windows_port_reservations import (
    port_reservations as default_port_reservations,
    reserved_port_problem,
)


class PlexConfigurationError(RuntimeError):
    pass


class PlexController:

    REQUEST_TIMEOUT = 3.0

    # Plex is a shared household server by design - /status/sessions
    # returns every connected client, not just the one running on
    # this PC. A Player's "local" flag only means "somewhere on the
    # home network", so a loopback address is the only field that
    # reliably means "this same machine", the same trap already
    # handled for Jellyfin.
    LOOPBACK_ADDRESSES = {"127.0.0.1", "::1", "localhost"}

    def __init__(
        self,
        configuration=None,
        secure_settings=None,
        session=None,
        hostname=None,
        port_reservations=None,
        app_running=None,
    ):

        self.app_running = app_running or self._plex_app_running
        self.port_reservations = (
            port_reservations
            if port_reservations is not None
            else default_port_reservations
        )

        self.configuration = (
            configuration or local_configuration
        )
        self.secure_settings = (
            secure_settings or SecureSettingsStore()
        )
        self.session = session or requests
        self.hostname = hostname or socket.gethostname

    # Plex programs that are not the player: a Plex server running on this
    # PC, and its helper processes.
    NOT_THE_PLAYER = ("plex media server", "plexscripthost", "plextranscoder")

    @classmethod
    def _plex_app_running(cls):
        """Whether a Plex player program (Plex.exe, Plex HTPC.exe, the older
        Plex Media Player) is running on this PC."""

        try:
            for process in psutil.process_iter(["name"]):
                name = str(process.info.get("name") or "").casefold()

                if name.startswith("plex") and not name.startswith(
                    cls.NOT_THE_PLAYER
                ):
                    return True
        except Exception:
            # Cannot tell: assume it is running, so a film is never
            # reported as stopped because of a failed check.
            return True

        return False

    def _desktop_app_closed(self, player):
        """True for a session that belongs to the Windows desktop app when
        that app is no longer running on this PC.

        The Plex server keeps listing a film for about three minutes after
        its player disappears (found 11 October 2026: closing Plex while a
        film was playing left the screen at 23 Hz for three minutes, while
        the Stop button ended it in seconds). Only the Windows app is
        judged this way, so a browser or another device on this PC is never
        affected."""

        platform = str(player.get("platform") or "").strip().casefold()

        if platform != "windows":
            return False

        return not self.app_running()

    @staticmethod
    def validate_device_name(value):

        name = str(value or "").strip()

        if len(name) > 128 or any(
            ord(character) < 32 for character in name
        ):
            raise PlexConfigurationError(
                "The Plex device name is invalid."
            )

        return name

    @classmethod
    def validate_host(cls, value, resolve=True):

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
            raise PlexConfigurationError(
                "Enter a valid Plex server address, like "
                "192.168.1.50:32400."
            )

        # A host name is resolved and checked too, not just a
        # literal IP, so a name pointing at an internet server can't
        # be used to send the stored key or password off the local
        # network.
        problem = host_address_problem(
            parsed.hostname,
            resolve=resolve,
        )

        if problem == PUBLIC_HOST:
            raise PlexConfigurationError(
                "The Plex server must use a local network "
                "address."
            )

        if problem is not None:
            raise PlexConfigurationError(
                "Enter a valid Plex server address."
            )

        return raw

    def _host(self):

        try:
            media = self.configuration.read("media")
            playback = media.get("playback") or {}
        except Exception:
            return ""

        return str(playback.get("plex_host") or "").strip()

    def _base_url(self):

        host = self._host()

        if not host:
            return ""

        if not host.lower().startswith(
            ("http://", "https://")
        ):
            host = f"http://{host}"

        return host.rstrip("/")

    def _configured_device_name(self):

        try:
            media = self.configuration.read("media")
            playback = media.get("playback") or {}
        except Exception:
            return ""

        return str(
            playback.get("plex_device_name") or ""
        ).strip()

    def _is_local_session(self, player):

        # Never guess which of several connected clients is "this
        # PC's" one - only trust a session that's clearly identifiable
        # as local, the same way a saved display is only ever trusted
        # when it resolves to exactly one real screen.
        address = str(player.get("address") or "").strip()

        if address in self.LOOPBACK_ADDRESSES:
            return True

        # Confirmed live: Player.device reports the client's OS/platform
        # ("Windows"), not a distinguishing name - Player.title is what
        # Plex's own dashboard actually shows for the connected client
        # (e.g. "Chrome"), and what a configured override is meant to
        # match against.
        device_name = str(
            player.get("title") or player.get("device") or ""
        ).strip()

        if not device_name:
            return False

        try:
            local_hostname = self.hostname()
        except Exception:
            local_hostname = ""

        if (
            local_hostname
            and device_name.casefold() == local_hostname.casefold()
        ):
            return True

        configured = self._configured_device_name()

        return bool(
            configured
            and device_name.casefold() == configured.casefold()
        )

    def _api_token(self):

        try:
            return self.secure_settings.get(
                self.secure_settings.PLEX_TOKEN
            ) or ""
        except SecureSettingsError:
            return ""

    def is_configured(self):

        return bool(self._base_url() and self._api_token())

    def _get(self, path, timeout=None):

        base_url = self._base_url()

        # Re-checked right before the stored key or password is sent:
        # a saved host name may since have been re-pointed at an
        # internet address.
        if not base_url or not is_local_network_url(base_url):
            return None

        try:
            response = self.session.get(
                f"{base_url}{path}",
                headers={
                    "X-Plex-Token": self._api_token(),
                    "Accept": "application/json",
                },
                timeout=timeout or self.REQUEST_TIMEOUT,
            )
        except Exception:
            return None

        if response.status_code != 200:
            return None

        try:
            return response.json()
        except ValueError:
            return None

    def port_problem(self):
        """None, or why Plex cannot open its own port on this PC:
        Windows has reserved it. See reserved_port_problem() in
        app/windows_port_reservations.py. A Plex on another device
        opens its port there and is never checked."""

        return reserved_port_problem(
            self.port_reservations,
            self._base_url(),
            "Plex",
            lambda number: (
                "Change the port Plex listens on to "
                f"{number} (in Plex's own network settings, or its "
                "Docker port mapping if it runs in Docker), then change "
                "Plex's address in StreamGaffer's Setup to match."
            ),
        )

    def is_reachable(self):

        return self._get("/status/sessions") is not None

    def now_playing(self, timeout=None):

        payload = self._get("/status/sessions", timeout=timeout)

        if not isinstance(payload, dict):
            return None

        container = payload.get("MediaContainer") or {}
        sessions = container.get("Metadata") or []

        if not isinstance(sessions, list):
            return None

        for session in sessions:

            if not isinstance(session, dict):
                continue

            player = session.get("Player") or {}

            if self._is_local_session(player):
                if self._desktop_app_closed(player):
                    continue

                return session

        return None
