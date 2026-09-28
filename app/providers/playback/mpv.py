import threading

from app.api.models import PlaybackRequest
from app.mpv_controller import MpvController
from app.providers.playback.base import PlaybackProvider
from app.technical.kodi_probe import KodiProbe


class MpvPlaybackProvider(PlaybackProvider):

    name = "mpv"
    POLL_SECONDS = 3.0
    # mpv briefly reports no selected audio track for a moment during a
    # genuine in-file track switch, not just when playback actually stops -
    # confirmed live (2026-09-28) by watching mpv's own reporting across a
    # real Dolby/DTS switch. Treating a single empty poll as a real stop
    # fired the runtime's stop-grace-period handling (an unconditional 8s
    # wait) on every ordinary track switch, stacking extra delay on top of
    # mpv's own passthrough reinitialisation time. Requiring the empty
    # reading to survive one extra poll first tells a real stop (which
    # stays empty) apart from this momentary blip (which resolves to a new
    # key within a poll or two) without meaningfully delaying real-stop
    # detection.
    STOP_CONFIRM_POLLS = 2
    HDR_GAMMA = {
        "pq",
        "hlg",
        "smpte2084",
        "smpte-st-2084",
        "arib-std-b67",
    }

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
        self.controller = controller or MpvController()
        self.probe = probe or KodiProbe()
        self.poll_seconds = (
            self.POLL_SECONDS
            if poll_seconds is None
            else poll_seconds
        )
        self._thread = None
        self._stop_event = threading.Event()
        self._playing_key = None
        self._empty_reads = 0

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
            name="orion-mpv-playback",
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
        self._empty_reads = 0

    def _wait(self):

        return self._stop_event.wait(self.poll_seconds)

    def _watch(self):

        while not self._stop_event.is_set():

            try:
                payload = self.controller.now_playing()
            except Exception:
                payload = None

            key = self._playback_key(payload)

            if key is None:

                if self._playing_key is not None:

                    self._empty_reads += 1

                    if self._empty_reads >= self.STOP_CONFIRM_POLLS:

                        self._playing_key = None
                        self._empty_reads = 0

                        if self.on_stopped is not None:
                            self.on_stopped()

            elif key != self._playing_key:

                self._playing_key = key
                self._empty_reads = 0

                try:
                    request = self._request_from_payload(payload)
                except Exception:
                    request = None

                if request is not None and self.on_playback is not None:
                    self.on_playback(request)

            else:

                self._empty_reads = 0

            self._wait()

    @classmethod
    def _playback_key(cls, payload):

        if not payload:
            return None

        path = str(payload.get("path") or "").strip()

        if not path:
            return None

        audio, index = cls._selected_audio(payload)
        identity = audio.get("id")

        if identity is None:
            identity = index

        return (path, identity, bool(audio.get("external")))

    @staticmethod
    def _selected_audio(payload):

        current = (payload.get("tracks") or {}).get("audio") or {}

        if not isinstance(current, dict):
            current = {}

        if current.get("external"):
            return current, None

        file_audio = []
        listed = payload.get("track_list")

        if isinstance(listed, list):
            for track in listed:
                if (
                    isinstance(track, dict)
                    and track.get("type") == "audio"
                    and not track.get("external")
                ):
                    file_audio.append(track)

        file_audio.sort(key=MpvPlaybackProvider._ff_index)
        selected = next(
            (
                track
                for track in file_audio
                if track.get("selected")
            ),
            None,
        )

        if selected is None and current:
            selected = next(
                (
                    track
                    for track in file_audio
                    if track.get("id") == current.get("id")
                ),
                current,
            )

        if not isinstance(selected, dict):
            return {}, None

        if selected in file_audio:
            return selected, file_audio.index(selected)

        return selected, None

    @staticmethod
    def _ff_index(track):

        value = track.get("ff-index")

        if isinstance(value, bool) or not isinstance(value, int):
            return 10**9

        return value

    def _request_from_payload(self, payload):

        path = payload["path"]
        title = payload.get("title") or payload.get("filename")
        audio, audio_index = self._selected_audio(payload)

        if audio.get("external"):
            return self._request_from_properties(payload)

        try:
            technical = self.probe.analyse(
                path,
                audio_index=audio_index,
                audio_codec=audio.get("codec"),
            )
        except Exception:
            technical = None

        if technical is not None:
            return self._request_from_technical(title, technical)

        return self._request_from_properties(payload)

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
            source="mpv",
            playback_client="mpv",
        )

    @classmethod
    def _request_from_properties(cls, payload):

        video = payload.get("video") or {}
        audio, _audio_index = cls._selected_audio(payload)
        video_track = (payload.get("tracks") or {}).get("video") or {}
        width = video.get("w") or video.get("dw")
        height = video.get("h") or video.get("dh")
        gamma = str(video.get("gamma") or "").casefold()
        dolby_profile = video_track.get("dolby-vision-profile")
        dolby_vision = dolby_profile not in (None, "", 0)
        fps = payload.get("fps")

        try:
            fps = float(fps) if fps else None
        except (TypeError, ValueError):
            fps = None

        if fps is not None and fps <= 0:
            fps = None

        channels = audio.get("demux-channel-count")

        return PlaybackRequest(
            title=payload.get("title"),
            filename=payload.get("filename") or payload.get("path"),
            resolution=(
                f"{width}x{height}" if width and height else None
            ),
            fps=fps,
            hdr=gamma in cls.HDR_GAMMA or dolby_vision,
            dolby_vision=dolby_vision,
            video_codec=video_track.get("codec") or video.get("hw-pixelformat"),
            pixel_format=video.get("pixelformat"),
            color_transfer=video.get("gamma"),
            color_primaries=video.get("primaries"),
            color_space=video.get("colormatrix"),
            audio_codec=audio.get("codec"),
            audio_channels=(
                str(channels) if channels else None
            ),
            audio_sample_rate=(
                audio.get("demux-samplerate") or None
            ),
            source="mpv",
            playback_client="mpv",
        )
