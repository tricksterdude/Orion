"""Quick probe: is the playback detector seeing Stremio right now?

Moved from the repository root on 2026-12-28 - it is a manual check, not
part of the regression suite (tests/test_player_detection.py covers the
detector properly). Run it from a StreamGaffer checkout:

    python scripts/playback_detector_probe.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.playback.detector import PlaybackDetector  # noqa: E402

detector = PlaybackDetector()

print(detector.is_stremio_running())
