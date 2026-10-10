import re
from urllib.parse import unquote, urlsplit

import psutil
import requests

from app.local_configuration import local_configuration
from app.nuvio_controller import WindowsWindowActivator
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


class VlcConfigurationError(RuntimeError):
    pass


class VlcController:

    REQUEST_TIMEOUT = 3.0

    PROCESS_NAMES = {"vlc.exe"}

    # Like Kodi, VLC is a single-user local player, not a shared server -
    # there is no other client's session to accidentally pick up, so no
    # local-session safety filter is needed here.

    def __init__(
        self,
        configuration=None,
        secure_settings=None,
        session=None,
        port_reservations=None,
        window_activator=None,
        process_iter=None,
    ):

        self.window_activator = (
            window_activator or WindowsWindowActivator()
        )
        self.process_iter = process_iter or psutil.process_iter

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
            raise VlcConfigurationError(
                "Enter a valid VLC address, like "
                "192.168.1.50:8080."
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
            raise VlcConfigurationError(
                "The VLC installation must use a local network "
                "address."
            )

        if problem is not None:
            raise VlcConfigurationError(
                "Enter a valid VLC address."
            )

        return raw

    def _host(self):

        try:
            media = self.configuration.read("media")
            playback = media.get("playback") or {}
        except Exception:
            return ""

        return str(playback.get("vlc_host") or "").strip()

    def _base_url(self):

        host = self._host()

        if not host:
            return ""

        if not host.lower().startswith(
            ("http://", "https://")
        ):
            host = f"http://{host}"

        return host.rstrip("/")

    def _password(self):

        try:
            return self.secure_settings.get(
                self.secure_settings.VLC_PASSWORD
            ) or ""
        except SecureSettingsError:
            return ""

    def _auth(self):

        # VLC's web interface always authenticates with HTTP Basic auth
        # using a blank username - the password set in VLC's own
        # preferences is the only credential. With no password saved,
        # VLC still requires *some* credential, but Orion has nothing
        # useful to send; requests are only attempted once a password is
        # configured.
        password = self._password()

        return ("", password) if password else None

    def is_configured(self):

        return bool(self._base_url())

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
                auth=self._auth(),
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
        """None, or why VLC cannot open its own port on this PC:
        Windows has reserved it. See reserved_port_problem() in
        app/windows_port_reservations.py. A VLC on another device
        opens its port there and is never checked."""

        return reserved_port_problem(
            self.port_reservations,
            self._base_url(),
            "VLC",
            lambda number: (
                "In VLC's advanced preferences, search for \"HTTP server "
                f"port\" and change it to {number}, restart VLC, then "
                "change VLC's address in StreamGaffer's Setup to "
                f"127.0.0.1:{number}."
            ),
        )

    def is_reachable(self):

        status = self._get("/requests/status.json")

        return isinstance(status, dict) and "state" in status

    @staticmethod
    def _file_from_uri(uri):

        text = str(uri or "")

        # A film Stremio hands to VLC arrives as a web address (Stremio's own
        # streaming server on this PC, or the service behind it). ffprobe can
        # read that the same way it reads a file, and VLC is already playing
        # it, so it is passed on as it is.
        if text.lower().startswith(("http://", "https://")):
            return text

        if not text.lower().startswith("file:"):
            # An optical/disc source or other protocol has nothing ffprobe
            # can read directly.
            return None

        parsed = urlsplit(str(uri))
        path = unquote(parsed.path)

        # Windows file URIs look like file:///C:/Media/movie.mkv - the
        # leading slash before the drive letter needs stripping.
        if re.match(r"^/[A-Za-z]:", path):
            path = path[1:]

        return path or None

    def _running_process_ids(self):

        identifiers = set()

        try:
            for process in self.process_iter(["name", "pid"]):
                try:
                    name = str(process.info.get("name") or "").casefold()

                    if name in self.PROCESS_NAMES and process.info.get("pid"):
                        identifiers.add(int(process.info["pid"]))
                except (
                    psutil.NoSuchProcess,
                    psutil.AccessDenied,
                    KeyError,
                    TypeError,
                    ValueError,
                ):
                    continue
        except (psutil.Error, OSError):
            return set()

        return identifiers

    def close(self):
        """Closes VLC the way its own X button does (WM_CLOSE), so it can
        save its place, rather than killing it. Used when Stremio hands a
        film to VLC and the phone or dashboard stops it."""

        process_ids = self._running_process_ids()

        if not process_ids:
            return {"ok": False, "message": "VLC is not running."}

        closed = self.window_activator.close(
            process_ids=process_ids,
            title_hint="VLC",
            timeout=10.0,
        )

        if not closed:
            return {
                "ok": False,
                "message": "StreamGaffer could not close VLC.",
            }

        return {"ok": True, "message": "VLC was closed."}

    def _playing_state(self):

        status = self._get("/requests/status.json")

        if not isinstance(status, dict):
            return None

        return status.get("state")

    def toggle_pause(self):
        """Pause, or resume if already paused. VLC's own pl_pause
        command is a toggle; it is only sent while something is playing
        or paused, so it never starts an empty VLC playing."""

        if self._playing_state() not in {"playing", "paused"}:
            return False

        return isinstance(
            self._get("/requests/status.json?command=pl_pause"), dict
        )

    def stop_playback(self):
        """Ends the film but leaves VLC open (VLC's own pl_stop). The
        Exit button, close(), is what closes the app."""

        if self._playing_state() not in {"playing", "paused"}:
            return {"ok": False, "message": "VLC is not playing anything."}

        if not isinstance(
            self._get("/requests/status.json?command=pl_stop"), dict
        ):
            return {
                "ok": False,
                "message": "StreamGaffer could not stop VLC.",
            }

        return {"ok": True, "message": "VLC stopped playing."}

    @staticmethod
    def _find_playlist_item(node, item_id):

        if not isinstance(node, dict):
            return None

        if (
            node.get("id") is not None
            and str(node.get("id")) == str(item_id)
            and node.get("uri")
        ):
            return node

        for child in node.get("children") or []:

            found = VlcController._find_playlist_item(
                child,
                item_id,
            )

            if found is not None:
                return found

        return None

    def _current_playlist_item(self, item_id, timeout=None):

        if item_id is None:
            return None

        playlist = self._get("/requests/playlist.json", timeout=timeout)

        if not isinstance(playlist, dict):
            return None

        return self._find_playlist_item(playlist, item_id)

    def now_playing(self, timeout=None):

        status = self._get("/requests/status.json", timeout=timeout)

        if not isinstance(status, dict):
            return None

        if status.get("state") not in {"playing", "paused"}:
            return None

        categories = (
            (status.get("information") or {}).get("category") or {}
        )
        streams = {
            key: value
            for key, value in categories.items()
            if key != "meta" and isinstance(value, dict)
        }

        video_stream = next(
            (
                stream
                for stream in streams.values()
                if stream.get("Type") == "Video"
            ),
            None,
        )

        if video_stream is None:
            # VLC lists audio-only playback the same way as video - only
            # a genuine video stream is ever treated as cinema playback.
            return None

        # VLC's status.json names the currently playing playlist item
        # "currentplid", not "id" - confirmed against a real running
        # VLC 3.0.23 instance.
        item = self._current_playlist_item(
            status.get("currentplid"),
            timeout=timeout,
        )

        if item is None:
            return None

        file_path = self._file_from_uri(item.get("uri"))

        if not file_path:
            return None

        audio_stream = next(
            (
                stream
                for stream in streams.values()
                if stream.get("Type") == "Audio"
            ),
            None,
        )
        meta = categories.get("meta") or {}
        title = (
            meta.get("title")
            or item.get("name")
            or meta.get("filename")
        )

        return {
            "file": file_path,
            "title": title,
            "video_stream": video_stream,
            "audio_stream": audio_stream or {},
        }
