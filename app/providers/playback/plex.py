import threading

from app.api.models import PlaybackRequest
from app.plex_controller import PlexController
from app.providers.playback.base import PlaybackProvider


class PlexPlaybackProvider(PlaybackProvider):

    name = "Plex"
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
        self.controller = controller or PlexController()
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
            name="orion-plex-playback",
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

    @classmethod
    def _selected_audio_stream_id(cls, session):

        media = cls._first_media(session)
        part = cls._first_part(media)
        audio_stream = cls._first_stream(part, cls.AUDIO_STREAM_TYPE)

        return audio_stream.get("id")

    def _watch(self):

        while not self._stop_event.is_set():

            try:
                session = self.controller.now_playing()
            except Exception:
                session = None

            session_key = (
                session.get("sessionKey") if session else None
            )

            # A mid-file audio-track switch never changes Plex's own
            # sessionKey (it's tied to the playback session, not to
            # which track is selected within it) - without also keying
            # on the selected audio stream's id, a switch would be
            # invisible here even when Plex's own Stream.selected flag
            # is correct, the same gap already fixed for MPC-HC/mpv/
            # MPC-BE. This half of the fix is real and necessary, but on
            # its own it is not sufficient for every Plex client:
            # confirmed live (24 September 2026, Plex for Windows
            # desktop client) that switching the audio track in the
            # player itself does not update Stream.selected in the
            # server's own /status/sessions response at all - it kept
            # reporting the original track selected minutes after a
            # real, ongoing switch to a different one, with no sign of
            # ever catching up. That is a genuine gap in what Plex's
            # local desktop client reports back to its own server, not
            # something this key (or anything else client-side) can
            # work around; other Plex clients may behave differently
            # and were not tested.
            key = (
                (session_key, self._selected_audio_stream_id(session))
                if session
                else None
            )

            if (
                key is None
                and self._playing_key is not None
            ):

                self._playing_key = None

                if self.on_stopped is not None:
                    self.on_stopped()

            elif (
                key is not None
                and key != self._playing_key
            ):

                self._playing_key = key

                try:
                    request = self._request_from_session(session)
                except Exception:
                    request = None

                if request is not None and self.on_playback is not None:
                    self.on_playback(request)

            self._wait()

    @staticmethod
    def _first_media(session):

        media_list = session.get("Media") or []

        if not media_list:
            return {}

        # A merged multi-version library item's session can list
        # every version's Media entry, not just the one actually
        # playing - Plex marks the real one with the same "selected"
        # flag pattern Stream.selected already uses for tracks (see
        # _first_stream). Falling back to the first entry only when
        # nothing is marked selected, the same safe default used there.
        selected = next(
            (
                media
                for media in media_list
                if str(media.get("selected", ""))
                in ("1", "True", "true")
            ),
            None,
        )

        return selected if selected is not None else media_list[0]

    @staticmethod
    def _first_part(media):

        parts = media.get("Part") or []

        return parts[0] if parts else {}

    @staticmethod
    def _first_stream(part, stream_type):

        # Plex's Stream.streamType is numeric: 1 video, 2 audio,
        # 3 subtitle - documented in Plex's own API, unlike Jellyfin's
        # named "Type" field. Plex marks the actually-selected stream of
        # each type with "selected": 1 (or "1", or True depending on
        # response encoding) - that flag, not list order, is what
        # determines which track is really playing. A file's stream list
        # order has no guaranteed relationship to which one is selected,
        # so falling back to "first of this type" below is only a safe
        # default when nothing is explicitly marked selected.
        streams = [
            stream
            for stream in (part.get("Stream") or [])
            if stream.get("streamType") == stream_type
        ]

        selected = next(
            (
                stream
                for stream in streams
                if str(stream.get("selected", "")) in ("1", "True", "true")
            ),
            None,
        )

        if selected is not None:
            return selected

        return streams[0] if streams else {}

    # Plex reports whether a session is being transcoded via a
    # sibling "TranscodeSession" object rather than per-stream flags -
    # not yet verified against a genuine transcoded session, so this
    # mapping is best-effort from Plex's documented API until checked
    # live.
    VIDEO_STREAM_TYPE = 1
    AUDIO_STREAM_TYPE = 2

    # Plex names Atmos/DTS:X tracks in the audio stream's own
    # "audioProfile" - "codec" alone (eac3, truehd, dca) doesn't say
    # whether the track carries object-based audio. Confirmed live:
    # the field is free text combining the base codec and the
    # immersive format together (e.g. "dolby truehd + dolby atmos"),
    # not a clean enum like Jellyfin's AudioSpatialFormat - a substring
    # check is required, not an exact match.
    @classmethod
    def _immersive_audio(cls, audio_stream, media=None):

        # Confirmed live: for a genuine direct-play session, Plex only
        # puts "audioProfile" on the outer Media object, never on the
        # individual audio Stream - the per-stream field stays empty
        # even though the track really does carry Atmos. Only checked
        # here when audio is confirmed direct (the caller never passes
        # media for a transcoded session, where Media.audioProfile
        # still describes the source and would be a false positive).
        profile = str(
            audio_stream.get("audioProfile")
            or (media or {}).get("audioProfile")
            or ""
        ).strip().lower()

        if "atmos" in profile:
            return "Dolby Atmos"

        if "dts:x" in profile or "dtsx" in profile:
            return "DTS:X"

        return None

    @classmethod
    def _request_from_session(cls, session):

        media = cls._first_media(session)
        part = cls._first_part(media)
        video_stream = cls._first_stream(
            part, cls.VIDEO_STREAM_TYPE
        )
        audio_stream = cls._first_stream(
            part, cls.AUDIO_STREAM_TYPE
        )

        transcoding = session.get("TranscodeSession")
        video_direct = transcoding is None or not bool(
            transcoding.get("videoDecision") == "transcode"
        )
        audio_direct = transcoding is None or not bool(
            transcoding.get("audioDecision") == "transcode"
        )

        width = media.get("width") or video_stream.get("width")
        height = media.get("height") or video_stream.get("height")
        video_codec = (
            video_stream.get("codec")
            if video_direct
            else transcoding.get("videoCodec")
            or video_stream.get("codec")
        )

        if audio_direct:
            audio_codec = audio_stream.get("codec")
            audio_channels = (
                str(audio_stream["channels"])
                if audio_stream.get("channels")
                else None
            )
            immersive_audio = cls._immersive_audio(
                audio_stream, media
            )
        else:
            audio_codec = (
                transcoding.get("audioCodec")
                or audio_stream.get("codec")
            )
            audio_channels = (
                str(transcoding["audioChannels"])
                if transcoding.get("audioChannels")
                else None
            )
            # A transcode target does not reproduce object-based
            # audio (Atmos/DTS:X) - it's gone from the actual output
            # even when the source carried it.
            immersive_audio = None

        resolution = (
            f"{width}x{height}" if width and height else None
        )
        hdr_type = str(video_stream.get("colorTrc") or "")
        dolby_vision = bool(video_stream.get("DOVIPresent"))
        hdr = dolby_vision or "smpte2084" in hdr_type.lower()

        return PlaybackRequest(
            title=session.get("title"),
            content_type=(
                session.get("type")
                if session.get("type") in {"movie", "episode"}
                else None
            ),
            filename=part.get("file"),
            resolution=resolution,
            # Confirmed live: Media.videoFrameRate is a coarse text
            # label ("24p"), not a real number - the stream's own
            # "frameRate" carries the actual numeric value, matching
            # how Jellyfin's RealFrameRate is always preferred.
            fps=video_stream.get("frameRate"),
            hdr=hdr,
            dolby_vision=dolby_vision,
            video_codec=video_codec,
            pixel_format=video_stream.get("chromaSubsampling"),
            video_bit_depth=video_stream.get("bitDepth"),
            chroma_subsampling=video_stream.get(
                "chromaSubsampling"
            ),
            color_space=video_stream.get("colorSpace"),
            color_transfer=video_stream.get("colorTrc"),
            color_primaries=video_stream.get("colorPrimaries"),
            dynamic_range=(
                "Dolby Vision"
                if dolby_vision
                else "HDR" if hdr else "SDR"
            ),
            video_signal_source="stream_metadata",
            audio_codec=audio_codec,
            audio_channels=audio_channels,
            audio_sample_rate=audio_stream.get("samplingRate"),
            audio_bitrate=audio_stream.get("bitrate"),
            bitrate=media.get("bitrate"),
            immersive_audio=immersive_audio,
            source="Plex",
            playback_client=(
                session.get("Player") or {}
            ).get("product"),
        )
