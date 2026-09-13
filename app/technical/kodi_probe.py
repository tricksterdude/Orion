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

    def analyse(self, filename):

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
        )
