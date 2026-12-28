"""Throwaway, read-only probe: watch mpv's own audio-track reporting live.

NOT part of the shipped app. It is never imported by anything under app/ or
config/, and Nuitka's build only bundles --include-package=app and
--include-package=config (see scripts/build-nuitka-standalone.ps1), so this
file cannot end up in a release build no matter what.

Why this exists: StreamGaffer's real Stremio-via-mpv detection
(app/providers/playback/mpv.py, MpvPlaybackProvider) polls mpv every 3
seconds and only reacts when a "key" built from (file path, audio track id,
external-track flag) changes between polls. Live testing tonight showed one
real audio track switch (Dolby -> DTS) produced no detected event at all in
StreamGaffer's own log, while a later switch (DTS -> Dolby) was detected and
handled correctly. This script polls the SAME mpv connection far more often
(every 0.5s instead of every 3s) and prints the exact raw values and the
exact computed key - using StreamGaffer's own real _playback_key/
_selected_audio methods, unmodified, not a reimplementation - so a real
track switch can be watched happen live and it becomes clear whether the
key actually changes or not.

Read-only and non-disruptive: mpv's IPC pipe accepts multiple simultaneous
read-only connections. This calls MpvController.now_playing(), the exact
same read-only method (get_property only, no set_property or commands)
StreamGaffer's own production watcher already calls every 3 seconds - this
script just calls it more often, on its own separate connection. It does
not touch, restart, or interfere with StreamGaffer's own detection thread
running at the same time.

How to run it (from a StreamGaffer checkout, with StreamGaffer's own venv),
while a movie with multiple audio tracks is playing:

    C:\\Projects\\Orion\\.venv\\Scripts\\python.exe scripts/explore_mpv_track_switch.py

It prints continuously until you press Ctrl+C, and also writes a plain-text
copy of the same output to mpv_track_switch_probe.log next to this script
(also outside app/ and config/, also never shipped) so it's easy to review
or send back afterward. Switch audio tracks in Stremio while it's running,
then stop it with Ctrl+C once you've captured a switch or two.
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.mpv_controller import MpvController  # noqa: E402
from app.providers.playback.mpv import MpvPlaybackProvider  # noqa: E402


POLL_SECONDS = 0.5


def log_lines(lines, log_file):
    for line in lines:
        print(line)
    log_file.write("\n".join(lines) + "\n")
    log_file.flush()


def describe(payload):

    if payload is None:
        return "(mpv reports idle / nothing playing)"

    audio, audio_index = MpvPlaybackProvider._selected_audio(payload)
    key = MpvPlaybackProvider._playback_key(payload)

    return json.dumps(
        {
            "key": key,
            "selected_audio_index": audio_index,
            "selected_audio": {
                "id": audio.get("id"),
                "codec": audio.get("codec"),
                "external": audio.get("external"),
                "title": audio.get("title"),
                "lang": audio.get("lang"),
            },
            "path": payload.get("path"),
        },
        sort_keys=True,
    )


def probe():

    controller = MpvController()

    if not controller.is_configured():
        print(
            "mpv's IPC pipe is not configured in StreamGaffer's Setup - "
            "nothing to watch."
        )
        return

    log_path = Path(__file__).resolve().parent / "mpv_track_switch_probe.log"

    with log_path.open("w", encoding="utf-8") as log_file:

        log_lines(
            [
                "=" * 60,
                "MPV TRACK SWITCH PROBE (read-only, throwaway)",
                "Polling every 0.5s. Switch audio tracks in Stremio now.",
                "Press Ctrl+C to stop.",
                "=" * 60,
                "",
            ],
            log_file,
        )

        last_key = "<not started>"

        try:
            while True:

                try:
                    payload = controller.now_playing()
                except Exception as error:
                    payload = None
                    log_lines([f"[error reading mpv: {error}]"], log_file)

                description = describe(payload)
                current_key = (
                    None if payload is None
                    else MpvPlaybackProvider._playback_key(payload)
                )

                marker = (
                    "  <-- KEY CHANGED"
                    if current_key != last_key
                    else ""
                )

                log_lines(
                    [f"{time.strftime('%H:%M:%S')} {description}{marker}"],
                    log_file,
                )

                last_key = current_key
                time.sleep(POLL_SECONDS)

        except KeyboardInterrupt:
            log_lines(["", "Stopped."], log_file)


if __name__ == "__main__":
    probe()
