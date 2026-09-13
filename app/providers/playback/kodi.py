import threading

from app.api.models import PlaybackRequest
from app.kodi_controller import KodiController
from app.providers.playback.base import PlaybackProvider


class KodiPlaybackProvider(PlaybackProvider):

    name = "Kodi"
    POLL_SECONDS = 3.0

    def __init__(
        self,
        session,
        on_playback=None,
        on_stopped=None,
        controller=None,
        poll_seconds=None,
    ):

        super().__init__(session)

        self.on_playback = on_playback
        self.on_stopped = on_stopped
        self.controller = controller or KodiController()
        self.poll_seconds = (
            self.POLL_SECONDS
            if poll_seconds is None
            else poll_seconds
        )
        self._thread = None
        self._stop_event = threading.Event()
        self._playing_file = None

    def is_available(self):

        return (
            self.controller.is_configured()
            and self.controller.is_reachable()
        )

    def start(self):

        if (
            self._thread is not None
            and self._thread.is_alive()
        ):
            return

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._watch,
            name="orion-kodi-playback",
            daemon=True,
        )
        self._thread.start()

    def stop(self):

        self._stop_event.set()

        if self._thread is not None:
            self._thread.join(timeout=6)

        self._thread = None

    def reset(self):

        self._playing_file = None

    def _wait(self):

        return self._stop_event.wait(self.poll_seconds)

    def _watch(self):

        while not self._stop_event.is_set():

            try:
                payload = self.controller.now_playing()
            except Exception:
                payload = None

            current_file = (
                (payload or {}).get("item", {}).get("file")
                if payload
                else None
            )

            if current_file is None and self._playing_file is not None:

                self._playing_file = None

                if self.on_stopped is not None:
                    self.on_stopped()

            elif (
                current_file is not None
                and current_file != self._playing_file
            ):

                self._playing_file = current_file

                try:
                    request = self._request_from_payload(payload)
                except Exception:
                    request = None

                if request is not None and self.on_playback is not None:
                    self.on_playback(request)

            self._wait()

    @staticmethod
    def _request_from_payload(payload):

        item = payload["item"]
        properties = payload.get("properties") or {}
        video_stream = properties.get("currentvideostream") or {}
        audio_stream = properties.get("currentaudiostream") or {}

        width = video_stream.get("width")
        height = video_stream.get("height")

        return PlaybackRequest(
            title=item.get("title") or item.get("label"),
            filename=item.get("file"),
            resolution=(
                f"{width}x{height}" if width and height else None
            ),
            # Confirmed live: Kodi's JSON-RPC API and its own on-screen
            # info labels never expose the video frame rate, HDR type
            # or Dolby Vision presence - not a gap in this client, a
            # real absence in what Kodi reports. Never guessed at.
            fps=None,
            hdr=False,
            dolby_vision=False,
            video_codec=video_stream.get("codec"),
            audio_codec=audio_stream.get("codec"),
            audio_channels=(
                str(audio_stream["channels"])
                if audio_stream.get("channels")
                else None
            ),
            audio_sample_rate=audio_stream.get("samplerate") or None,
            audio_bitrate=audio_stream.get("bitrate") or None,
            # Confirmed live: Kodi reports the base codec only
            # (e.g. "truehd") for both audio and info-label queries -
            # it never indicates whether a TrueHD/DTS-HD track also
            # carries Atmos or DTS:X object-audio metadata, unlike
            # Jellyfin's AudioSpatialFormat or Plex's audioProfile.
            # Claiming Atmos from codec/channel count alone would be a
            # guess, not a confirmed fact - always None here.
            immersive_audio=None,
            source="Kodi",
            playback_client="Kodi",
        )
