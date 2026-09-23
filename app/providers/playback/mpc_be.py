import re
import threading

from app.api.models import PlaybackRequest
from app.mpc_be_controller import MpcBeController
from app.providers.playback.base import PlaybackProvider
from app.technical.kodi_probe import KodiProbe


class MpcBePlaybackProvider(PlaybackProvider):

    name = "MPC-BE"
    POLL_SECONDS = 1.0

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
        self.controller = controller or MpcBeController()
        # MPC-BE, like MPC-HC, hands StreamGaffer the genuine local file
        # path, so the same local-file probe supplies frame rate, colour
        # metadata and codec details. A selected audio-track index/name is
        # only available when the controller has a connected slave session
        # (see app/mpc_be_slave_client.py); without one this stays
        # None/None and KodiProbe analyses the file's own default track,
        # exactly as before that existed.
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

        if self._thread is not None and self._thread.is_alive():
            return

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._watch,
            name="orion-mpc-be-playback",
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

            key = (
                (
                    payload.get("path"),
                    payload.get("selected_audio_index"),
                )
                if payload
                else None
            )

            if key is None and self._playing_key is not None:
                self._playing_key = None

                if self.on_stopped is not None:
                    self.on_stopped()

            elif key is not None and key != self._playing_key:
                self._playing_key = key

                try:
                    request = self._request_from_payload(payload)
                except Exception:
                    request = None

                if request is not None and self.on_playback is not None:
                    self.on_playback(request)

            self._wait()

    @staticmethod
    def _hdr_from_variables(hdr_text):

        # variables.html's own hdr field - "HDR", "HDR(HLG)", "SDR" or
        # "n/a" - read live from the connected video renderer's pin
        # format. A real, if coarse, signal, not a filename guess. Only
        # used when the file itself couldn't be probed; it never says
        # HDR10 vs HDR10+ vs Dolby Vision, so dynamic_range stays a
        # generic "HDR" rather than a more specific claim.
        text = str(hdr_text or "").strip().casefold()

        if text.startswith("hdr"):
            return True, "HDR"

        if text == "sdr":
            return False, "SDR"

        return False, None

    @staticmethod
    def _audio_codec_hint(label):

        # Mirrors MpcHcPlaybackProvider's own hint - MPC-BE's slave-session
        # track names are free-text labels MPC-BE builds itself, not a
        # fixed enum, the same shape MPC-HC's JSON status already returns.
        text = str(label or "").casefold()
        patterns = (
            (r"\b(?:dts|dca)\b", "dts"),
            (r"\b(?:truehd|true hd)\b", "truehd"),
            (r"\b(?:e-?ac-?3|dd\+)\b", "eac3"),
            (r"\b(?:ac-?3|dolby digital)\b", "ac3"),
            (r"\baac\b", "aac"),
            (r"\bflac\b", "flac"),
            (r"\bopus\b", "opus"),
            (r"\bvorbis\b", "vorbis"),
            (r"\bmp3\b", "mp3"),
            (r"\bpcm\b", "pcm"),
        )

        for pattern, codec in patterns:
            if re.search(pattern, text):
                return codec

        return None

    def _request_from_payload(self, payload):

        path = payload.get("path")
        title = payload.get("file") or path

        try:
            technical = self.probe.analyse(
                path,
                audio_index=payload.get("selected_audio_index"),
                audio_codec=self._audio_codec_hint(
                    payload.get("selected_audio_name")
                ),
            )
        except Exception:
            technical = None

        common = {
            "title": title,
            "filename": path,
            "source": "MPC-BE",
            "playback_client": "MPC-BE",
            "audio_passthrough": payload.get("audio_passthrough"),
            "display_refresh_managed": payload.get(
                "display_refresh_managed"
            ),
        }

        if technical is not None:
            resolution = None

            if technical.get("width") and technical.get("height"):
                resolution = (
                    f"{technical['width']}x{technical['height']}"
                )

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
                video_signal_source=technical.get(
                    "video_signal_source"
                ),
                hdr10_plus=technical.get("hdr10_plus", False),
                audio_codec=technical.get("audio_codec"),
                audio_profile=technical.get("audio_profile"),
                audio_channels=technical.get("audio_channels"),
                audio_sample_rate=technical.get("audio_sample_rate"),
                audio_bitrate=technical.get("audio_bitrate"),
                immersive_audio=technical.get("immersive_audio"),
                bitrate=technical.get("bitrate"),
            )

        # Properties fallback: the file couldn't be probed directly, so
        # variables.html's own hdr string is the only real technical fact
        # left. Frame rate, exact codec and Atmos/DTS:X presence stay
        # genuinely unknown here, the same posture as VLC's fallback path.
        hdr, dynamic_range = self._hdr_from_variables(
            payload.get("hdr")
        )

        return PlaybackRequest(
            **common,
            hdr=hdr,
            dynamic_range=dynamic_range,
            dolby_vision=False,
        )
