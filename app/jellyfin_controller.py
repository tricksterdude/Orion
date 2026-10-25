import socket
import threading
import time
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


class JellyfinConfigurationError(RuntimeError):
    pass


# Module-level, not per-instance - the same "independently-constructed
# controllers need one shared piece of state" problem already solved for
# MPC-BE's slave session (app/mpc_be_slave_client.py). JellyfinController
# instances are constructed independently in more than one place (the
# mobile API's own module-level singleton in app/api/routes.py, and
# ProviderManager's separate instance for the actual polling playback
# provider, built with no controller= passed at all) with no link between
# them - a pending track-switch override set by whichever instance sent
# the command has to be visible to whichever instance is polling for
# playback detection, since there's only one real Jellyfin server either
# of them could mean. See _effective_index() below for why this exists.
_pending_lock = threading.Lock()
_pending_selections = {"Audio": None, "Subtitle": None}


def _reset_pending_selections():
    # Test-only reset hook - the shared state above is module-level by
    # design, but tests construct many independent JellyfinController
    # instances across unrelated cases within one process and need to
    # start each pending-override test from genuinely clean state.
    global _pending_selections

    with _pending_lock:
        _pending_selections = {"Audio": None, "Subtitle": None}


class JellyfinController:

    REQUEST_TIMEOUT = 3.0
    CLIENT_NAME = "StreamGaffer"
    DEVICE_NAME = "StreamGaffer"
    DEVICE_ID = "orion-home-cinema"
    CLIENT_VERSION = "1.0"

    # Jellyfin is a shared household server by design - /Sessions
    # returns every connected client, not just the one running on
    # this PC. A loopback RemoteEndPoint reliably means "some client
    # on this same machine", covering a natively-installed Jellyfin
    # server reached by any client type, including a browser.
    LOOPBACK_ADDRESSES = {"127.0.0.1", "::1", "localhost"}

    # Found live 2026-10-02, independently confirmed by two separate
    # reviews of Jellyfin Media Player's own source: it switches tracks
    # locally and instantly (the receiver changes format right away),
    # but only reports its new selection back to the Jellyfin server on
    # its own slow schedule (commonly several seconds, sometimes 10+) -
    # setAudioStreamIndex does not itself trigger a progress update, only
    # pause/unpause do. tracks() reading PlayState.AudioStreamIndex/
    # SubtitleStreamIndex is therefore reading genuinely stale
    # server-side data for a while after a real, successful switch - no
    # amount of polling from a mobile app fixes this, since the server's
    # own session cache is what's behind, not the app. See
    # _effective_index() below.
    #
    # Still bounded (a request that never applies must not win for ever),
    # but long enough that a server that is late by 10+ seconds is not
    # read as "the switch never happened", which re-announced the old
    # track about 15 seconds after the phone's change (code review,
    # 10 October 2026).
    PENDING_SELECTION_SECONDS = 45.0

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
            raise JellyfinConfigurationError(
                "The Jellyfin device name is invalid."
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
            raise JellyfinConfigurationError(
                "Enter a valid Jellyfin server address, like "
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
            raise JellyfinConfigurationError(
                "The Jellyfin server must use a local network "
                "address."
            )

        if problem is not None:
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

    def configured_host(self):

        return self._host()

    def identify_server(self):
        """Which server actually answers at the saved address
        ({"kind": "Jellyfin" | "Emby", "name": ...}) or None."""

        return identify_media_server(
            self._base_url(),
            session=self.session,
        )

    def _base_url(self):

        host = self._host()

        if not host:
            return ""

        if not host.lower().startswith(
            ("http://", "https://")
        ):
            host = f"http://{host}"

        return host.rstrip("/")

    def audio_passthrough_configured(self):

        # Jellyfin's desktop clients (Jellyfin Desktop, Jellyfin Media
        # Player) send supported formats straight to the receiver only
        # when the user has actually set that up locally - there is no
        # server-side setting to read live, and a tester found a real
        # case where the default configuration sent plain stereo while
        # StreamGaffer assumed passthrough. This is an explicit,
        # user-confirmed setting, the same shape as MPC-HC's and
        # PotPlayer's own equivalent Setup toggle - never guessed from
        # the client name alone.
        try:
            media = self.configuration.read("media")
            playback = media.get("playback") or {}
        except Exception:
            return False

        return playback.get(
            "jellyfin_audio_passthrough",
            False,
        ) is True

    def _configured_device_name(self):

        try:
            media = self.configuration.read("media")
            playback = media.get("playback") or {}
        except Exception:
            return ""

        return str(
            playback.get("jellyfin_device_name") or ""
        ).strip()

    def _is_local_session(self, session):

        # Never guess which of several connected clients is "this
        # PC's" one - only trust a session that's clearly identifiable
        # as local, the same way a saved display is only ever trusted
        # when it resolves to exactly one real screen.
        remote_endpoint = str(
            session.get("RemoteEndPoint") or ""
        ).strip()

        if remote_endpoint in self.LOOPBACK_ADDRESSES:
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
                headers={"Authorization": self._auth_header()},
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

    def _post(self, path, body):

        base_url = self._base_url()

        if not base_url or not is_local_network_url(base_url):
            return False

        try:
            response = self.session.post(
                f"{base_url}{path}",
                headers={"Authorization": self._auth_header()},
                json=body,
                timeout=self.REQUEST_TIMEOUT,
            )
        except Exception:
            return False

        return response.status_code in (200, 204)

    def port_problem(self):
        """None, or why Jellyfin cannot open its own port on this PC:
        Windows has reserved it. See reserved_port_problem() in
        app/windows_port_reservations.py. A Jellyfin on another device
        opens its port there and is never checked."""

        return reserved_port_problem(
            self.port_reservations,
            self._base_url(),
            "Jellyfin",
            lambda number: (
                "Change the port Jellyfin listens on to "
                f"{number} (in Jellyfin's own network settings, or its "
                "Docker port mapping if it runs in Docker), then change "
                "Jellyfin's address in StreamGaffer's Setup to match."
            ),
        )

    def is_reachable(self):

        return self._get("/Sessions") is not None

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

        session = self._local_session(timeout=timeout)

        if session is None:
            return None

        # Found live 2026-10-02: JellyfinPlaybackProvider's own
        # detection (app/providers/playback/jellyfin.py) keys directly
        # on this method's raw PlayState.AudioStreamIndex, the same
        # slow-to-update server field tracks()'s own _effective_index()
        # override already exists for - so a mobile-triggered track
        # switch was genuinely instant (confirmed by Richard watching
        # the TV: the receiver/sound changed immediately), but
        # StreamGaffer's own reconnect/metadata-refresh pipeline still
        # wouldn't notice the switch happened until Jellyfin Media
        # Player's own slow progress report finally reached the
        # server - the dominant real cause of the multi-second display
        # lag after an audio switch, confirmed from real orion.log
        # timing. Reusing the exact same pending-override mechanism
        # here closes that gap for detection too, not just the mobile
        # app's own displayed selection.
        play_state = dict(session.get("PlayState") or {})
        play_state["AudioStreamIndex"] = self._effective_index(
            "Audio", play_state.get("AudioStreamIndex")
        )
        play_state["SubtitleStreamIndex"] = self._effective_index(
            "Subtitle", play_state.get("SubtitleStreamIndex")
        )

        return {**session, "PlayState": play_state}

    def tracks(self):

        session = self._local_session()

        if session is None:
            return None

        # PlayState carries the combined-index of whichever stream is
        # actually selected right now - the same combined numbering
        # _stream_index() below translates into/out of for switching.
        # _effective_index() overrides this with our own just-requested
        # index while the server's own report is still catching up -
        # see PENDING_SELECTION_SECONDS above for why.
        play_state = session.get("PlayState") or {}
        current_indexes = {
            "Audio": self._effective_index(
                "Audio", play_state.get("AudioStreamIndex")
            ),
            "Subtitle": self._effective_index(
                "Subtitle", play_state.get("SubtitleStreamIndex")
            ),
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
    def _effective_index(stream_type, reported_index):

        with _pending_lock:
            pending = _pending_selections.get(stream_type)

            if pending is None:
                return reported_index

            pending_index, requested_at = pending

            if reported_index == pending_index:
                # The server's own report has caught up and agrees -
                # trust it directly from here on, same as if we'd
                # never overridden it.
                _pending_selections[stream_type] = None
                return reported_index

            if (
                time.monotonic() - requested_at
                > JellyfinController.PENDING_SELECTION_SECONDS
            ):
                # Bounded, so a request that never gets confirmed
                # (e.g. it silently failed to actually apply) can't
                # override the real answer forever.
                _pending_selections[stream_type] = None
                return reported_index

            return pending_index

    @staticmethod
    def _stream_index(session, stream_type, position):

        # Jellyfin numbers every stream in a file - video, every audio
        # track, every subtitle track - in one shared MediaStreams list,
        # not separately per type. Confirmed live (2026-09-28): a real
        # file's subtitle tracks sat at indexes 4/5/6, not 1/2/3, so
        # "the 1st/2nd/3rd track of this type" (the convention every
        # other player here already uses) has to be translated into
        # Jellyfin's own combined index rather than sent as-is.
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

        # GeneralCommand.Arguments is a Dictionary<string, string> on
        # Jellyfin's own side (confirmed in its server source) - the
        # index has to travel as a string, not a JSON number.
        sent = self._post(
            f"/Sessions/{session_id}/Command",
            {"Name": name, "Arguments": {"Index": str(stream_index)}},
        )

        if sent:
            # Remember what we just told Jellyfin to do, in the
            # module-level shared store - see PENDING_SELECTION_SECONDS/
            # _effective_index() above for why tracks()/now_playing()
            # need this rather than trusting the session's own report
            # immediately, and the comment above _pending_lock for why
            # this has to be shared process-wide rather than kept on
            # self.
            with _pending_lock:
                _pending_selections[stream_type] = (
                    stream_index,
                    time.monotonic(),
                )

        return sent

    def set_audio_track(self, index):

        return self._send_track_command(
            "SetAudioStreamIndex", "Audio", index
        )

    def set_subtitle_track(self, index):

        # -1 (this codebase's "off" convention) passes straight through
        # untranslated - Jellyfin's own subtitle stream index already
        # uses -1 the same way. Any other position is translated like
        # audio above.
        return self._send_track_command(
            "SetSubtitleStreamIndex", "Subtitle", index
        )

    def toggle_pause(self):
        """Flips play/pause, for the mobile app's remote pause button.

        Unlike Kodi/mpv, Jellyfin's real session API has no single
        "toggle" command - it has separate Playing/Pause and
        Playing/Unpause commands, so this reads the session's own
        reported PlayState.IsPaused first to decide which one to send.
        Same soft, native command family as close() above, not a hard
        kill - see its docstring for why that matters here.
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

    def close(self):
        """Stops the local session's playback, for the mobile app's
        remote-stop button.

        Unlike Stremio/MPC-HC's close() (which kill the whole player
        process - the only way to stop those), this sends Jellyfin's own
        playback-stop command through the session the player is already
        connected with - the same thing pressing the player's own Stop
        button does. The Jellyfin client itself keeps running; only
        playback stops. That makes the "does a hard stop lose resume
        position" question this allow-list otherwise exists for largely
        moot here - this isn't a hard stop at all, it's the player's own
        normal stop path, reached remotely instead of by hand.
        """

        session = self._local_session()

        if session is None:
            return {
                "ok": False,
                "message": "Jellyfin is not playing anything right now.",
            }

        session_id = session.get("Id")

        if not session_id:
            return {
                "ok": False,
                "message": "Jellyfin is not playing anything right now.",
            }

        if not self._post(f"/Sessions/{session_id}/Playing/Stop", {}):
            return {
                "ok": False,
                "message": "StreamGaffer could not stop Jellyfin.",
            }

        return {
            "ok": True,
            "message": "Jellyfin was stopped.",
        }
