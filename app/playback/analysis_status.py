import copy
import threading


class PlaybackAnalysisStatus:

    def __init__(self):

        self._lock = threading.Lock()
        self._state = self._default()

    @staticmethod
    def _default():

        return {
            "state": "idle",
            "player": None,
            "label": "Playback analysis ready",
            "summary": (
                "StreamGaffer is waiting for playback from a supported player."
            ),
        }

    def analysing(self, player):

        self._set(
            "analysing",
            player,
            f"Checking {player} playback",
            (
                f"StreamGaffer detected {player} playback and is reading the "
                "stream details needed for safe cinema changes."
            ),
        )

    def succeeded(self, player):

        self._set(
            "ready",
            player,
            f"{player} playback identified",
            (
                "StreamGaffer read the stream details and can coordinate the "
                "cinema safely."
            ),
        )

    def failed(self, player):

        self._set(
            "failed",
            player,
            f"{player} playback needs attention",
            (
                f"StreamGaffer saw {player} playback but could not read the "
                "stream details. The display and audio were left "
                "unchanged. Try another stream or restart playback."
            ),
        )

    def clear(self):

        with self._lock:
            self._state = self._default()

    def _set(self, state, player, label, summary):

        with self._lock:
            self._state = {
                "state": state,
                "player": str(player),
                "label": label,
                "summary": summary,
            }

    def get(self):

        with self._lock:
            return copy.deepcopy(self._state)


playback_analysis_status = PlaybackAnalysisStatus()
