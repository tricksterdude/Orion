import ipaddress
import socket
from urllib.parse import urlsplit

import requests

from app.local_configuration import local_configuration
from app.network_address import (
    PUBLIC_HOST,
    host_address_problem,
    is_local_network_url,
)
from app.media_server_identity import identify_media_server
from app.secure_settings import SecureSettingsError, SecureSettingsStore
from app.windows_port_reservations import (
    port_reservations as default_port_reservations,
    reserved_port_problem,
)


class EmbyConfigurationError(RuntimeError):
    pass


class EmbyController:

    REQUEST_TIMEOUT = 3.0

    # Emby is a shared household server by design - /Sessions returns
    # every connected client, not just the one running on this PC. A
    # loopback RemoteEndPoint reliably means "some client on this same
    # machine". Emby may report it with an IPv6 wrapper
    # (::ffff:127.0.0.1) or a port, so it is parsed, not string-matched.
    # When Emby itself runs in Docker, a client on this PC arrives from
    # the Docker gateway instead, so it is recognised by device name.

    def __init__(
        self,
        configuration=None,
        secure_settings=None,
        session=None,
        hostname=None,
        port_reservations=None,
    ):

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

    @staticmethod
    def validate_device_name(value):

        name = str(value or "").strip()

        if len(name) > 128 or any(
            ord(character) < 32 for character in name
        ):
            raise EmbyConfigurationError(
                "The Emby device name is invalid."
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
            raise EmbyConfigurationError(
                "Enter a valid Emby server address, like "
                "192.168.1.50:8096."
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
            raise EmbyConfigurationError(
                "The Emby server must use a local network "
                "address."
            )

        if problem is not None:
            raise EmbyConfigurationError(
                "Enter a valid Emby server address."
            )

        return raw

    def _host(self):

        try:
            media = self.configuration.read("media")
            playback = media.get("playback") or {}
        except Exception:
            return ""

        return str(playback.get("emby_host") or "").strip()

    def configured_host(self):

        return self._host()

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
            playback.get("emby_device_name") or ""
        ).strip()

    @staticmethod
    def _is_loopback(remote_endpoint):

        text = str(remote_endpoint or "").strip()

        if not text:
            return False

        if text.casefold() == "localhost":
            return True

        # "127.0.0.1:53211", "[::1]:53211" or "::ffff:127.0.0.1".
        candidates = [text]

        if text.startswith("["):
            candidates.append(text[1:].split("]")[0])
        elif text.count(":") == 1:
            candidates.append(text.split(":")[0])

        for candidate in candidates:
            try:
                address = ipaddress.ip_address(candidate)
            except ValueError:
                continue

            mapped = getattr(address, "ipv4_mapped", None)

            if mapped is not None:
                address = mapped

            if address.is_loopback:
                return True

        return False

    def _is_local_session(self, session):

        # Never guess which of several connected clients is "this
        # PC's" one - only trust a session that's clearly identifiable
        # as local, the same way a saved display is only ever trusted
        # when it resolves to exactly one real screen.
        if self._is_loopback(session.get("RemoteEndPoint")):
            return True

        device_name = str(
            session.get("DeviceName") or ""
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

    def _api_key(self):

        try:
            return self.secure_settings.get(
                self.secure_settings.EMBY_API_KEY
            ) or ""
        except SecureSettingsError:
            return ""

    def is_configured(self):

        return bool(self._base_url() and self._api_key())

    def _headers(self):

        # Emby accepts a static API key in X-Emby-Token (its published
        # API description, securityScheme "apikeyauth"). The key is
        # sent only as a header, never in the URL, so it cannot end up
        # in a log line or a copied address. Emby serves the same
        # routes with or without a leading /emby (checked against
        # Emby Server 4.10), so no prefix is added.
        return {"X-Emby-Token": self._api_key()}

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
                headers=self._headers(),
                timeout=(
                    timeout
                    if timeout is not None
                    else self.REQUEST_TIMEOUT
                ),
            )
        except Exception:
            return None

        if response.status_code != 200:
            return None

        try:
            return response.json()
        except ValueError:
            return None

    def identify_server(self):
        """Which server actually answers at the saved address
        ({"kind": "Emby" | "Jellyfin", "name": ...}) or None."""

        return identify_media_server(
            self._base_url(),
            session=self.session,
        )

    def port_problem(self):
        """None, or why Emby cannot open its own port on this PC:
        Windows has reserved it. See reserved_port_problem() in
        app/windows_port_reservations.py. An Emby on another device
        opens its port there and is never checked."""

        return reserved_port_problem(
            self.port_reservations,
            self._base_url(),
            "Emby",
            lambda number: (
                "Change the port Emby listens on to "
                f"{number} (in Emby's own network settings, or its "
                "Docker port mapping if it runs in Docker), then change "
                "Emby's address in StreamGaffer's Setup to match."
            ),
        )

    def is_reachable(self):

        return self._get("/Sessions") is not None

    def item_streams(self, session):
        """Stream details for the playing item, fetched only when the
        session itself did not carry them."""

        user_id = str(session.get("UserId") or "").strip()
        item_id = str(
            (session.get("NowPlayingItem") or {}).get("Id") or ""
        ).strip()

        if not user_id or not item_id:
            return None

        return self._get(f"/Users/{user_id}/Items/{item_id}")

    def _post(self, path, body):

        base_url = self._base_url()

        if not base_url or not is_local_network_url(base_url):
            return False

        try:
            response = self.session.post(
                f"{base_url}{path}",
                headers=self._headers(),
                json=body,
                timeout=self.REQUEST_TIMEOUT,
            )
        except Exception:
            return False

        return response.status_code in (200, 204)

    def _local_session(self, timeout=None):

        sessions = self._get("/Sessions", timeout=timeout)

        if not isinstance(sessions, list):
            return None

        for session in sessions:
            if (
                isinstance(session, dict)
                and session.get("NowPlayingItem")
                and self._is_local_session(session)
            ):
                return session

        return None

    def now_playing(self, timeout=None):

        return self._local_session(timeout=timeout)

    def tracks(self):

        session = self._local_session()

        if session is None:
            return None

        # Shares Jellyfin's own PlayState.AudioStreamIndex/
        # SubtitleStreamIndex shape (same data model note as
        # _stream_index() below) - not yet separately confirmed live.
        play_state = session.get("PlayState") or {}
        current_indexes = {
            "Audio": play_state.get("AudioStreamIndex"),
            "Subtitle": play_state.get("SubtitleStreamIndex"),
        }

        def labelled(stream_type):

            item = session.get("NowPlayingItem") or {}
            streams = [
                stream
                for stream in (item.get("MediaStreams") or [])
                if (
                    isinstance(stream, dict)
                    and stream.get("Type") == stream_type
                )
            ]
            current_index = current_indexes[stream_type]

            return [
                {
                    "index": position,
                    "label": str(
                        stream.get("DisplayTitle")
                        or stream.get("Language")
                        or ""
                    ).strip(),
                    "selected": stream.get("Index") == current_index,
                }
                for position, stream in enumerate(streams, start=1)
                if stream.get("DisplayTitle") or stream.get("Language")
            ]

        return {
            "audio": labelled("Audio"),
            "subtitle": labelled("Subtitle"),
        }

    @staticmethod
    def _stream_index(session, stream_type, position):

        # Emby shares Jellyfin's own data model here: every stream in a
        # file - video, every audio track, every subtitle track - is
        # numbered together in one combined MediaStreams list, not
        # separately per type (confirmed live for Jellyfin, 2026-09-28;
        # Emby's own Item/MediaStreams shape is documented identically,
        # not yet separately confirmed live). "The 1st/2nd/3rd track of
        # this type" (the convention every other player here uses) is
        # translated into that combined index rather than sent as-is.
        item = session.get("NowPlayingItem") or {}
        streams = [
            stream
            for stream in (item.get("MediaStreams") or [])
            if (
                isinstance(stream, dict)
                and stream.get("Type") == stream_type
            )
        ]

        if position < 1 or position > len(streams):
            return None

        return streams[position - 1].get("Index")

    def _send_track_command(self, name, stream_type, position):

        try:
            position = int(position)
        except (TypeError, ValueError):
            return False

        session = self._local_session()

        if session is None:
            return False

        session_id = session.get("Id")

        if not session_id:
            return False

        if position == -1:
            stream_index = -1
        else:
            stream_index = self._stream_index(
                session, stream_type, position
            )

            if stream_index is None:
                return False

        # Emby's own published docs (dev.emby.media/doc/restapi/
        # Remote-Control.html) describe a URL-path command with Index as
        # a real JSON number - confirmed live (2026-09-28) that this
        # server version silently accepts that request (200/204) and
        # does nothing with it. Jellyfin's own GeneralCommand shape
        # (command name in the body, Index as a string) is what this
        # server actually applies, confirmed live by watching
        # PlayState.AudioStreamIndex genuinely change.
        return self._post(
            f"/Sessions/{session_id}/Command",
            {"Name": name, "Arguments": {"Index": str(stream_index)}},
        )

    def set_audio_track(self, index):

        return self._send_track_command(
            "SetAudioStreamIndex", "Audio", index
        )

    def set_subtitle_track(self, index):

        # -1 (this codebase's "off" convention) passes straight through
        # untranslated - Emby's own docs confirm -1 turns subtitles off
        # the same way. Any other position is translated like audio
        # above.
        return self._send_track_command(
            "SetSubtitleStreamIndex", "Subtitle", index
        )

    def close(self):
        """Stops the local session's playback, for the mobile app's
        remote-stop button - see JellyfinController.close()'s docstring
        for why this is a soft, native stop command rather than a hard
        kill, and why that makes the usual resume-position concern this
        allow-list exists for largely moot here.

        Built from Jellyfin's own documented Playing/Stop shape, not
        confirmed against a real Emby server - worth real caution before
        trusting it: set_audio_track()/set_subtitle_track() above look
        identical on paper too, but a live test (2026-09-28) found Emby's
        real server silently ignores the URL-path command its own docs
        describe and needs GeneralCommand instead, which nothing but a
        real test against a real server would have caught.
        """

        session = self._local_session()

        if session is None:
            return {
                "ok": False,
                "message": "Emby is not playing anything right now.",
            }

        session_id = session.get("Id")

        if not session_id:
            return {
                "ok": False,
                "message": "Emby is not playing anything right now.",
            }

        if not self._post(f"/Sessions/{session_id}/Playing/Stop", {}):
            return {
                "ok": False,
                "message": "StreamGaffer could not stop Emby.",
            }

        return {
            "ok": True,
            "message": "Emby was stopped.",
        }

    def toggle_pause(self):
        """Flips play/pause, for the mobile app's remote pause button.

        Same shape as JellyfinController.toggle_pause() - reads the
        session's own reported PlayState.IsPaused first to decide
        between Playing/Pause and Playing/Unpause, since Emby has no
        single toggle command either. Pause/Unpause are Emby's own
        documented Playstate commands (dev.emby.media), the same
        Playing/{command} family close()'s Stop above already uses -
        NOT the GeneralCommand shape set_audio_track()/
        set_subtitle_track() above needed after Emby's real server was
        found to silently ignore the documented URL-path form for
        those. Modelled on that documented family, not yet confirmed
        against a real Emby server the way close()'s own Stop isn't
        either - treat with the same caution until live-tested.
        """

        session = self._local_session()

        if session is None:
            return False

        session_id = session.get("Id")

        if not session_id:
            return False

        play_state = session.get("PlayState") or {}
        command = (
            "Unpause" if play_state.get("IsPaused") else "Pause"
        )

        return self._post(
            f"/Sessions/{session_id}/Playing/{command}", {}
        )
