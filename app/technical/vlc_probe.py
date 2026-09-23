import json
import subprocess

from app.ffprobe_cli import ffprobe_executable
from app.technical.ffprobe_metadata import (
    FFPROBE_ENTRIES,
    analyse_ffprobe_document,
)


class VlcProbe:

    # VLC (like Kodi) hands Orion a genuine local file path rather than a
    # network session - ffprobe can read the file directly, filling in
    # everything VLC's own status.json never exposes: frame rate,
    # HDR/Dolby Vision, and Atmos/DTS:X presence.
    #
    # Unlike Kodi's JSON-RPC API, VLC's status.json does not say which
    # audio track is currently selected when a file has more than one -
    # its "Stream N" entries list every track present in the file, not
    # which one is playing. There is no reliable way to match a "current"
    # audio track index the way KodiProbe does, so this probe always
    # analyses the file's default audio track and documents that
    # limitation rather than guessing.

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
