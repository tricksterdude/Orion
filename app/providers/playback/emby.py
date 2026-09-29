import re
import threading
from dataclasses import replace

from app.api.models import PlaybackRequest
from app.emby_controller import EmbyController
from app.local_configuration import local_configuration
from app.providers.playback.base import PlaybackProvider


class EmbyPlaybackProvider(PlaybackProvider):

    name = "Emby"
    POLL_SECONDS = 3.0

    def __init__(
        self,
        session,
        on_playback=None,
        on_stopped=None,
        controller=None,
        poll_seconds=None,
        configuration=None,
    ):

        super().__init__(session)

        self.on_playback = on_playback
        self.on_stopped = on_stopped
        self.controller = controller or EmbyController()
        self.configuration = (
            configuration
            or getattr(self.controller, "configuration", None)
            or local_configuration
        )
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
            name="orion-emby-playback",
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
                session = self.controller.now_playing()
            except Exception:
                session = None

            item = (
                (session or {}).get("NowPlayingItem")
                if session
                else None
            )
            item_id = item.get("Id") if item else None

            # A mid-file audio-track switch never changes Emby's own
            # item id (it's tied to the title being played, not which
            # track is selected within it) - without also keying on the
            # selected audio stream's index, a switch would be invisible
            # here even though the receiver genuinely changed format,
            # the same gap already fixed for Plex. Confirmed live
            # (2026-09-29): switching Emby's audio track over the
            # mobile API changed the AVR's real reported format, but
            # Now Playing stayed on the old track's data until the next
            # actual title change.
            key = (
                (
                    item_id,
                    (session.get("PlayState") or {}).get(
                        "AudioStreamIndex"
                    ),
                )
                if item_id is not None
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
                    request = self._request_from_session(
                        session,
                        self._stream_lookup,
                    )
                    if request is not None:
                        request = replace(
                            request,
                            display_refresh_managed=(
                                self._emby_owns_display(request)
                            ),
                        )
                except Exception:
                    request = None

                if request is not None and self.on_playback is not None:
                    self.on_playback(request)

            self._wait()

    def _emby_owns_display(self, request):

        client = str(
            getattr(request, "playback_client", None) or ""
        ).strip().casefold()
        if client not in {"emby windows", "emby theater"}:
            # The desktop app's Display Control choice does not apply to
            # Emby Web or another client using the same server.
            return False

        try:
            playback = self.configuration.read("media").get(
                "playback", {}
            )
            return playback.get("emby_display_control") == "emby"
        except Exception:
            # Older or unreadable profiles retain StreamGaffer's existing
            # display-switching behavior.
            return False

    def _stream_lookup(self, session):

        lookup = getattr(self.controller, "item_streams", None)

        if not callable(lookup):
            return None

        return lookup(session)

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

    @staticmethod
    def _as_list(value):

        return value if isinstance(value, list) else []

    @classmethod
    def _media_source(cls, item, play_state):

        # Emby reports the source being played in PlayState.MediaSource
        # (its published API description). A title with several
        # versions lists them under MediaSources, so PlayState's
        # MediaSourceId picks the one actually playing.
        source = play_state.get("MediaSource")

        if isinstance(source, dict) and cls._as_list(
            source.get("MediaStreams")
        ):
            return source

        sources = [
            candidate
            for candidate in cls._as_list(item.get("MediaSources"))
            if isinstance(candidate, dict)
        ]
        wanted = play_state.get("MediaSourceId")

        chosen = next(
            (
                candidate
                for candidate in sources
                if wanted and candidate.get("Id") == wanted
            ),
            None,
        )

        if chosen is None and len(sources) == 1:
            chosen = sources[0]

        return chosen or {}

    @classmethod
    def _media_streams(cls, item, source):

        streams = cls._as_list(source.get("MediaStreams"))

        if not streams:
            streams = cls._as_list(item.get("MediaStreams"))

        return [
            stream for stream in streams if isinstance(stream, dict)
        ]

    @classmethod
    def _selected_audio_stream(
        cls,
        media_streams,
        stream_index,
        default_index=None,
    ):

        # A title can carry several audio tracks (e.g. a TrueHD+Atmos
        # track alongside plain DTS-HD and AC3 alternates). PlayState
        # names which one is actually selected; falling back to
        # "whichever is listed first" would silently report the wrong
        # track's format the moment someone picks a different one.
        for wanted in (stream_index, default_index):

            if wanted is None:
                continue

            selected = next(
                (
                    stream
                    for stream in media_streams
                    if stream.get("Type") == "Audio"
                    and stream.get("Index") == wanted
                ),
                None,
            )

            if selected is not None:
                return selected

        return cls._first_stream(media_streams, "Audio")

    # Emby (checked against Emby Server 4.10's own API description) has
    # no field that says a track is Atmos or DTS:X - unlike Jellyfin's
    # AudioSpatialFormat - and, confirmed on a real TrueHD Atmos remux
    # in a real Emby library, it leaves "Profile" empty for TrueHD and
    # E-AC-3 tracks. The only place the word Atmos appeared was the
    # track's own name ("Title", written by the release), e.g.
    # "TrueHD Atmos 7.1 / 2781 kbps / Lossless".
    #
    # So the track's own text - Profile, the server-built DisplayTitle
    # and that name - is read as whole words, and only counts when the
    # track's codec can actually carry the format: Atmos rides only on
    # TrueHD or E-AC-3, DTS:X only on DTS. A bare codec never counts by
    # itself (TrueHD and E-AC-3 are as often plain 5.1/7.1), and an
    # "Atmos" label on an AC3, AAC or PCM track, or "no Atmos" /
    # "non-Atmos", is ignored.
    IMMERSIVE_TEXT_FIELDS = ("Profile", "DisplayTitle", "Title")
    ATMOS_CODECS = {"truehd", "eac3", "ec3"}
    DTSX_CODECS = {"dts", "dca"}
    ATMOS_PATTERN = re.compile(
        r"(?<!non-)(?<!non )(?<!no )(?<!without )\batmos\b"
    )
    DTSX_PATTERN = re.compile(
        r"(?<!non-)(?<!non )(?<!no )(?<!without )"
        r"\bdts[\s:\-]?x\b"
    )

    @classmethod
    def _immersive_audio(cls, audio_stream):

        codec = re.sub(
            r"[\s_\-]",
            "",
            str(audio_stream.get("Codec") or "").casefold(),
        )
        text = " ".join(
            str(audio_stream.get(field) or "")
            for field in cls.IMMERSIVE_TEXT_FIELDS
        ).casefold()

        if (
            codec in cls.ATMOS_CODECS
            and cls.ATMOS_PATTERN.search(text)
        ):
            return "Dolby Atmos"

        if (
            codec in cls.DTSX_CODECS
            and cls.DTSX_PATTERN.search(text)
        ):
            return "DTS:X"

        return None

    HDR_TYPES = {"hdr10", "hdr10plus", "hyperloggamma"}
    HDR_TRANSFERS = ("smpte2084", "arib-std-b67")

    @classmethod
    def _dynamic_range(cls, video_stream):

        # Dolby Vision and the HDR flavours are named by Emby's own
        # ExtendedVideoType / ExtendedVideoSubType enums; VideoRange is
        # the plain HDR/SDR summary and the colour transfer is the
        # final cross-check.
        extended = str(
            video_stream.get("ExtendedVideoType") or ""
        ).casefold()
        sub_type = str(
            video_stream.get("ExtendedVideoSubType") or ""
        ).casefold()
        transfer = str(
            video_stream.get("ColorTransfer") or ""
        ).casefold()

        dolby_vision = (
            extended == "dolbyvision"
            or sub_type.startswith("dovi")
        )
        hdr10_plus = (
            extended == "hdr10plus"
            or sub_type.startswith("hdr10plus")
        )
        hdr = (
            dolby_vision
            or extended in cls.HDR_TYPES
            or sub_type in cls.HDR_TYPES
            or str(
                video_stream.get("VideoRange") or ""
            ).casefold() == "hdr"
            or transfer in cls.HDR_TRANSFERS
        )

        return hdr, dolby_vision, hdr10_plus

    @classmethod
    def _request_from_session(cls, session, stream_lookup=None):

        item = session["NowPlayingItem"]
        play_state = session.get("PlayState") or {}
        transcoding = session.get("TranscodingInfo")
        source = cls._media_source(item, play_state)
        media_streams = cls._media_streams(item, source)

        # Some Emby views of a now-playing item leave the stream list
        # out. Ask the server for the item once rather than describe a
        # film from nothing.
        if not media_streams and stream_lookup is not None:
            fetched = stream_lookup(session)

            if isinstance(fetched, dict):
                source = cls._media_source(
                    fetched,
                    play_state,
                )
                media_streams = cls._media_streams(fetched, source)

        video_stream = cls._first_stream(media_streams, "Video")
        audio_stream = cls._selected_audio_stream(
            media_streams,
            play_state.get("AudioStreamIndex"),
            source.get("DefaultAudioStreamIndex"),
        )

        # Emby can transcode video and audio independently for a client
        # that can't decode one or the other directly. Trusting one
        # combined flag for both would report Atmos playing when the
        # actual output no longer carries it at all. Frame rate is the
        # exception: transcoding does not alter it, so the source's own
        # rate stays the reliable one.
        video_direct = transcoding is None or bool(
            transcoding.get("IsVideoDirect")
        )
        audio_direct = transcoding is None or bool(
            transcoding.get("IsAudioDirect")
        )

        hdr, dolby_vision, hdr10_plus = cls._dynamic_range(
            video_stream
        )

        if video_direct:
            width = video_stream.get("Width")
            height = video_stream.get("Height")
            video_codec = video_stream.get("Codec")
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
            # A transcode target rarely preserves HDR metadata.
            hdr = False
            dolby_vision = False
            hdr10_plus = False

        if audio_direct:
            audio_codec = audio_stream.get("Codec")
            audio_channels = audio_stream.get(
                "ChannelLayout"
            ) or (
                str(audio_stream["Channels"])
                if audio_stream.get("Channels")
                else None
            )
            audio_profile = audio_stream.get("Profile") or None
            immersive_audio = cls._immersive_audio(audio_stream)
        else:
            audio_codec = transcoding.get(
                "AudioCodec"
            ) or audio_stream.get("Codec")
            audio_channels = (
                str(transcoding["AudioChannels"])
                if transcoding.get("AudioChannels")
                else None
            )
            audio_profile = None
            # A transcode target does not reproduce object-based
            # audio (Atmos/DTS:X) - it's gone from the actual output
            # even when the source carried it.
            immersive_audio = None

        fps = (
            video_stream.get("RealFrameRate")
            or video_stream.get("AverageFrameRate")
        )
        resolution = (
            f"{width}x{height}" if width and height else None
        )

        return PlaybackRequest(
            title=item.get("Name"),
            content_type=(
                str(item.get("Type") or "").casefold()
                if str(item.get("Type") or "").casefold()
                in {"movie", "episode"}
                else None
            ),
            filename=item.get("Path") or source.get("Path"),
            resolution=resolution,
            fps=fps,
            hdr=hdr,
            dolby_vision=dolby_vision,
            hdr10_plus=hdr10_plus,
            video_codec=video_codec,
            video_profile=video_stream.get("Profile") or None,
            pixel_format=video_stream.get("PixelFormat"),
            video_bit_depth=video_stream.get("BitDepth"),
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
            audio_channels=audio_channels,
            audio_sample_rate=audio_stream.get("SampleRate"),
            audio_bitrate=audio_stream.get("BitRate"),
            audio_profile=audio_profile,
            bitrate=video_stream.get("BitRate"),
            immersive_audio=immersive_audio,
            source="Emby",
            playback_client=session.get("Client"),
        )
