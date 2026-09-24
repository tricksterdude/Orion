import threading

from app.api.models import PlaybackRequest
from app.potplayer_controller import PotPlayerController
from app.providers.playback.base import PlaybackProvider
from app.technical.kodi_probe import KodiProbe


class PotPlayerPlaybackProvider(PlaybackProvider):

    name = "PotPlayer"
    POLL_SECONDS = 1.0
    STOP_CONFIRM_POLLS = 3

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
        self.controller = controller or PotPlayerController()
        self.probe = probe or KodiProbe()
        self.poll_seconds = (
            self.POLL_SECONDS if poll_seconds is None else poll_seconds
        )
        self._thread = None
        self._stop_event = threading.Event()
        self._playing_key = None
        self._inactive_polls = 0

    def is_available(self):
        return self.controller.is_configured() and self.controller.is_reachable()

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._watch,
            name="orion-potplayer-playback",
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
        self._inactive_polls = 0

    def _handle_payload(self, payload):
        key = payload.get("path") if payload else None
        if key is None and self._playing_key is not None:
            # PotPlayer briefly reports Stopped while rebuilding its audio
            # graph for an in-file track change. Confirm the inactive state
            # across several polls before ending the cinema session.
            self._inactive_polls += 1
            if self._inactive_polls < self.STOP_CONFIRM_POLLS:
                return
            self._playing_key = None
            self._inactive_polls = 0
            if self.on_stopped is not None:
                self.on_stopped()
        elif key is not None:
            self._inactive_polls = 0
            if key == self._playing_key:
                return
            self._playing_key = key
            try:
                request = self._request_from_payload(payload)
            except Exception:
                request = None
            if request is not None and self.on_playback is not None:
                self.on_playback(request)
        else:
            self._inactive_polls = 0

    def _watch(self):
        while not self._stop_event.is_set():
            try:
                payload = self.controller.now_playing()
            except Exception:
                payload = None
            self._handle_payload(payload)
            self._stop_event.wait(self.poll_seconds)

    def _request_from_payload(self, payload):
        path = payload.get("path")
        common = {
            "title": payload.get("file") or path,
            "filename": path,
            "source": "PotPlayer",
            "playback_client": "PotPlayer",
            "audio_passthrough": payload.get("audio_passthrough"),
            "display_refresh_managed": payload.get(
                "display_refresh_managed"
            ),
        }
        try:
            # The unofficial getter protocol has no selected-audio getter.
            technical = self.probe.analyse(path)
        except Exception:
            technical = None
        if technical is None:
            return PlaybackRequest(**common)
        resolution = None
        if technical.get("width") and technical.get("height"):
            resolution = f"{technical['width']}x{technical['height']}"
        return PlaybackRequest(
            **common,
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
        )
