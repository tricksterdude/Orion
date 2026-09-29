import threading

from app.api.models import PlaybackRequest
from app.kodi_controller import KodiController
from app.technical.kodi_probe import KodiProbe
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
        probe=None,
        poll_seconds=None,
    ):

        super().__init__(session)

        self.on_playback = on_playback
        self.on_stopped = on_stopped
        self.controller = controller or KodiController()
        self.probe = probe or KodiProbe()
        self.poll_seconds = (
            self.POLL_SECONDS
            if poll_seconds is None
            else poll_seconds
        )
        self._thread = None
        self._stop_event = threading.Event()
        self._playing_key = None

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

        self._playing_key = None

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

            # A mid-file audio-track switch never changes Kodi's own
            # file path (it's tied to the file being played, not which
            # track is selected within it) - without also keying on the
            # currently-selected audio stream's index, a switch would
            # be invisible here even though the receiver genuinely
            # changed format, the same gap already fixed for Plex,
            # Emby and Jellyfin.
            key = (
                (
                    current_file,
                    (payload.get("properties") or {}).get(
                        "currentaudiostream", {}
                    ).get("index"),
                )
                if current_file is not None
                else None
            )

            if key is None and self._playing_key is not None:

                self._playing_key = None

                if self.on_stopped is not None:
                    self.on_stopped()

            elif (
                key is not None
                and key != self._playing_key
            ):

                self._playing_key = key

                try:
                    request = self._request_from_payload(payload)
                except Exception:
                    request = None

                if request is not None and self.on_playback is not None:
                    self.on_playback(request)

            self._wait()

    def _request_from_payload(self, payload):

        item = payload["item"]
        title = item.get("title") or item.get("label")
        file_path = item.get("file")

        # Unlike Jellyfin/Plex, Kodi hands Orion a genuine local file
        # path - probing it directly with ffprobe (already used for
        # Nuvio) gets the real frame rate, HDR/Dolby Vision and
        # Atmos/DTS:X presence that Kodi's own JSON-RPC API and info
        # labels never expose. Only fall back to Kodi's own reported
        # stream properties if the file can't be probed (e.g. it's on
        # a network share Orion can't reach, or isn't a real file at
        # all - a DVD/BD menu or add-on stream).
        # The file can hold several audio tracks; use the one Kodi reports it
        # is playing rather than the file's default, when Kodi says which.
        playing_audio = (
            (payload.get("properties") or {}).get(
                "currentaudiostream"
            )
            or {}
        )
        audio_index = playing_audio.get("index")

        try:
            if (
                isinstance(audio_index, int)
                and not isinstance(audio_index, bool)
            ):
                technical = self.probe.analyse(
                    file_path,
                    audio_index=audio_index,
                    audio_codec=playing_audio.get("codec"),
                )
            else:
                technical = self.probe.analyse(file_path)
        except Exception:
            technical = None

        if technical is not None:
            return self._request_from_technical(
                title,
                technical,
                content_type=item.get("type"),
                audio_passthrough=payload.get(
                    "audio_passthrough"
                ),
                display_refresh_managed=payload.get(
                    "display_refresh_managed"
                ),
            )

        return self._request_from_properties(
            title,
            file_path,
            payload.get("properties") or {},
            content_type=item.get("type"),
            audio_passthrough=payload.get(
                "audio_passthrough"
            ),
            display_refresh_managed=payload.get(
                "display_refresh_managed"
            ),
        )

    @staticmethod
    def _request_from_technical(
        title,
        technical,
        content_type=None,
        audio_passthrough=None,
        display_refresh_managed=None,
    ):

        resolution = None

        if technical.get("width") and technical.get("height"):
            resolution = (
                f"{technical['width']}x{technical['height']}"
            )

        return PlaybackRequest(
            title=title,
            content_type=(
                content_type
                if content_type in {"movie", "episode"}
                else None
            ),
            filename=technical.get("filename"),
            resolution=resolution,
            fps=technical.get("fps"),
            hdr=technical.get("hdr", False),
            dolby_vision=technical.get("dolby_vision", False),
            video_codec=technical.get("codec"),
            video_profile=technical.get("video_profile"),
            pixel_format=technical.get("pixel_format"),
            video_bit_depth=technical.get("video_bit_depth"),
            chroma_subsampling=technical.get("chroma_subsampling"),
            color_range=technical.get("color_range"),
            color_space=technical.get("color_space"),
            color_transfer=technical.get("color_transfer"),
            color_primaries=technical.get("color_primaries"),
            dynamic_range=technical.get("dynamic_range"),
            video_signal_source=technical.get("video_signal_source"),
            hdr10_plus=technical.get("hdr10_plus", False),
            audio_codec=technical.get("audio_codec"),
            audio_profile=technical.get("audio_profile"),
            audio_channels=technical.get("audio_channels"),
            audio_sample_rate=technical.get("audio_sample_rate"),
            audio_bitrate=technical.get("audio_bitrate"),
            immersive_audio=technical.get("immersive_audio"),
            bitrate=technical.get("bitrate"),
            source="Kodi",
            playback_client="Kodi",
            audio_passthrough=audio_passthrough,
            display_refresh_managed=(
                display_refresh_managed
            ),
        )

    @staticmethod
    def _request_from_properties(
        title,
        file_path,
        properties,
        content_type=None,
        audio_passthrough=None,
        display_refresh_managed=None,
    ):

        video_stream = properties.get("currentvideostream") or {}
        audio_stream = properties.get("currentaudiostream") or {}

        width = video_stream.get("width")
        height = video_stream.get("height")

        return PlaybackRequest(
            title=title,
            content_type=(
                content_type
                if content_type in {"movie", "episode"}
                else None
            ),
            filename=file_path,
            resolution=(
                f"{width}x{height}" if width and height else None
            ),
            # Kodi's own JSON-RPC properties never carry frame rate,
            # HDR type or Atmos/DTS:X presence - this path only runs
            # when the real file couldn't be probed directly, so
            # these stay genuinely unknown rather than guessed.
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
            immersive_audio=None,
            source="Kodi",
            playback_client="Kodi",
            audio_passthrough=audio_passthrough,
            display_refresh_managed=(
                display_refresh_managed
            ),
        )
