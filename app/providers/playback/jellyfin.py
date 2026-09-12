import threading

from app.api.models import PlaybackRequest
from app.jellyfin_controller import JellyfinController
from app.providers.playback.base import PlaybackProvider


class JellyfinPlaybackProvider(PlaybackProvider):

    name = "Jellyfin"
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
        self.controller = controller or JellyfinController()
        self.poll_seconds = (
            self.POLL_SECONDS
            if poll_seconds is None
            else poll_seconds
        )
        self._thread = None
        self._stop_event = threading.Event()
        self._playing_item_id = None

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
            name="orion-jellyfin-playback",
            daemon=True,
        )
        self._thread.start()

    def stop(self):

        self._stop_event.set()

        if self._thread is not None:
            self._thread.join(timeout=6)

        self._thread = None

    def reset(self):

        self._playing_item_id = None

    def _wait(self):

        return self._stop_event.wait(self.poll_seconds)

    def _watch(self):

        while not self._stop_event.is_set():

            try:
                session = self.controller.now_playing()
            except Exception:
                session = None

            item = (
                (session or {}).get("NowPlayingItem")
                if session
                else None
            )
            item_id = item.get("Id") if item else None

            if item_id is None and self._playing_item_id is not None:

                self._playing_item_id = None

                if self.on_stopped is not None:
                    self.on_stopped()

            elif (
                item_id is not None
                and item_id != self._playing_item_id
            ):

                self._playing_item_id = item_id

                try:
                    request = self._request_from_session(session)
                except Exception:
                    request = None

                if request is not None and self.on_playback is not None:
                    self.on_playback(request)

            self._wait()

    @staticmethod
    def _first_stream(media_streams, stream_type):

        return next(
            (
                stream
                for stream in media_streams
                if stream.get("Type") == stream_type
            ),
            {},
        )

    # Jellyfin's own EDID/codec detection already knows whether a
    # track carries object-based audio, exposed directly on the
    # stream. Confirmed live: a plain 5.1 EAC3 track reports
    # AudioSpatialFormat "None" here - not yet verified against a
    # genuine Atmos/DTS:X source, so this mapping is best-effort from
    # Jellyfin's documented API values.
    SPATIAL_FORMAT_LABELS = {
        "dolbyatmos": "Dolby Atmos",
        "dtsx": "DTS:X",
    }

    @classmethod
    def _immersive_audio(cls, audio_stream):

        spatial_format = str(
            audio_stream.get("AudioSpatialFormat") or ""
        ).strip().lower()

        return cls.SPATIAL_FORMAT_LABELS.get(spatial_format)

    @classmethod
    def _request_from_session(cls, session):

        item = session["NowPlayingItem"]
        transcoding = session.get("TranscodingInfo")
        # The Sessions API (unlike Items) reports MediaStreams directly
        # on the now-playing item, not nested under MediaSources.
        # Confirmed live against a real server - Sessions has no
        # MediaSources field at all.
        media_streams = item.get("MediaStreams") or []
        video_stream = cls._first_stream(media_streams, "Video")
        audio_stream = cls._first_stream(media_streams, "Audio")

        # Jellyfin can transcode video/audio for a client that can't
        # decode the source directly. When it does, what actually
        # reaches the screen is TranscodingInfo, not the source
        # MediaStreams - except frame rate, which Jellyfin does not
        # alter when transcoding, so the source's own rate stays the
        # reliable one to read.
        direct = transcoding is None or bool(
            transcoding.get("IsVideoDirect")
        )

        if direct:
            width = video_stream.get("Width")
            height = video_stream.get("Height")
            video_codec = video_stream.get("Codec")
            audio_codec = audio_stream.get("Codec")
            video_range = str(
                video_stream.get("VideoRange") or ""
            )
            video_range_type = str(
                video_stream.get("VideoRangeType") or ""
            )
        else:
            width = transcoding.get("Width") or video_stream.get(
                "Width"
            )
            height = transcoding.get("Height") or video_stream.get(
                "Height"
            )
            video_codec = transcoding.get(
                "VideoCodec"
            ) or video_stream.get("Codec")
            audio_codec = transcoding.get(
                "AudioCodec"
            ) or audio_stream.get("Codec")
            # A transcode target rarely preserves HDR metadata.
            video_range = ""
            video_range_type = ""

        fps = (
            video_stream.get("RealFrameRate")
            or video_stream.get("AverageFrameRate")
        )
        resolution = (
            f"{width}x{height}" if width and height else None
        )
        hdr = video_range == "HDR"
        dolby_vision = "DOVI" in video_range_type.upper()
        immersive_audio = cls._immersive_audio(audio_stream)

        return PlaybackRequest(
            title=item.get("Name"),
            filename=item.get("Path"),
            resolution=resolution,
            fps=fps,
            hdr=hdr,
            dolby_vision=dolby_vision,
            video_codec=video_codec,
            pixel_format=video_stream.get("PixelFormat"),
            video_bit_depth=video_stream.get("BitDepth"),
            chroma_subsampling=video_stream.get(
                "ChromaSubsampling"
            ),
            color_space=video_stream.get("ColorSpace"),
            color_transfer=video_stream.get("ColorTransfer"),
            color_primaries=video_stream.get("ColorPrimaries"),
            dynamic_range=(
                "Dolby Vision"
                if dolby_vision
                else "HDR" if hdr else "SDR"
            ),
            video_signal_source="stream_metadata",
            audio_codec=audio_codec,
            audio_channels=(
                audio_stream.get("ChannelLayout")
                or (
                    str(audio_stream["Channels"])
                    if audio_stream.get("Channels")
                    else None
                )
            ),
            audio_sample_rate=audio_stream.get("SampleRate"),
            audio_bitrate=audio_stream.get("BitRate"),
            bitrate=video_stream.get("BitRate"),
            immersive_audio=immersive_audio,
            source="Jellyfin",
        )
