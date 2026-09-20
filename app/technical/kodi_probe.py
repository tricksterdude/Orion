import json
import subprocess

from app.ffprobe_cli import ffprobe_executable
from app.technical.ffprobe_metadata import (
    FFPROBE_ENTRIES,
    analyse_ffprobe_document,
)


class KodiProbe:

    # Kodi (unlike Jellyfin/Plex) hands Orion a genuine local file
    # path rather than a network session - ffprobe can read the file
    # directly, filling in everything Kodi's own JSON-RPC API and
    # info labels never expose: frame rate, HDR/Dolby Vision, and
    # Atmos/DTS:X presence (detected from JOC side-data or filename
    # markers, the same principled approach already used for Nuvio).

    @staticmethod
    def _codec_family(name):

        name = str(name or "").strip().casefold()

        if name.startswith("dts"):
            return "dts"

        if name.startswith("pcm"):
            return "pcm"

        return name

    @classmethod
    def _matching_audio_index(cls, data, audio_index, audio_codec):

        # Kodi numbers the audio tracks the same way ffprobe lists them, but
        # only trust its index when the codec it reports agrees with the
        # track that position points at; otherwise keep the file's default.
        if (
            not isinstance(audio_index, int)
            or isinstance(audio_index, bool)
        ):
            return None

        audio_streams = [
            stream
            for stream in data.get("streams", [])
            if stream.get("codec_type") == "audio"
        ]

        if not 0 <= audio_index < len(audio_streams):
            return None

        if audio_codec and cls._codec_family(
            audio_codec
        ) != cls._codec_family(
            audio_streams[audio_index].get("codec_name")
        ):
            return None

        return audio_index

    def analyse(
        self,
        filename,
        audio_index=None,
        audio_codec=None,
    ):

        result = subprocess.run(
            [
                ffprobe_executable(),
                "-v",
                "error",
                "-show_entries",
                FFPROBE_ENTRIES,
                "-of",
                "json",
                filename,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            creationflags=(
                subprocess.CREATE_NO_WINDOW
            ),
        )

        if result.returncode != 0:

            raise RuntimeError(
                result.stderr.strip()
                or "FFprobe failed"
            )

        data = json.loads(result.stdout)

        return analyse_ffprobe_document(
            data,
            filename=filename,
            audio_index=self._matching_audio_index(
                data,
                audio_index,
                audio_codec,
            ),
        )
