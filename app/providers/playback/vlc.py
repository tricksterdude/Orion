import threading

from app.api.models import PlaybackRequest
from app.vlc_controller import VlcController
from app.technical.vlc_probe import VlcProbe
from app.providers.playback.base import PlaybackProvider


class VlcPlaybackProvider(PlaybackProvider):

    name = "VLC"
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
        self.controller = controller or VlcController()
        self.probe = probe or VlcProbe()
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
            name="orion-vlc-playback",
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
                payload.get("file") if payload else None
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

    def _request_from_payload(self, payload):

        title = payload.get("title")
        file_path = payload.get("file")

        # VLC's status.json does not say which audio track is currently
        # selected when a file has several - unlike Kodi, there is no
        # reliable index to hand the probe, so the file's default audio
        # track is always analysed (see VlcProbe).
        try:
            technical = self.probe.analyse(file_path)
        except Exception:
            technical = None

        if technical is not None:
            return self._request_from_technical(
                title,
                technical,
            )

        return self._request_from_properties(
            title,
            file_path,
            payload.get("video_stream") or {},
            payload.get("audio_stream") or {},
        )

    @staticmethod
    def _request_from_technical(title, technical):

        resolution = None

        if technical.get("width") and technical.get("height"):
            resolution = (
                f"{technical['width']}x{technical['height']}"
            )

        return PlaybackRequest(
            title=title,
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
            source="VLC",
            playback_client="VLC",
        )

    @staticmethod
    def _request_from_properties(
        title,
        file_path,
        video_stream,
        audio_stream,
    ):

        resolution = str(video_stream.get("Resolution") or "") or None

        return PlaybackRequest(
            title=title,
            filename=file_path,
            resolution=resolution,
            # VLC's own status.json never carries frame rate, HDR type
            # or Atmos/DTS:X presence - this path only runs when the
            # real file couldn't be probed directly, so these stay
            # genuinely unknown rather than guessed.
            fps=None,
            hdr=False,
            dolby_vision=False,
            video_codec=video_stream.get("Codec"),
            audio_codec=audio_stream.get("Codec"),
            audio_channels=(
                str(audio_stream["Channels"])
                if audio_stream.get("Channels")
                else None
            ),
            immersive_audio=None,
            source="VLC",
            playback_client="VLC",
        )
