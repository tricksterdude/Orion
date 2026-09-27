import threading


def _clean(value):

    return str(value).strip() if value else None


class NowPlayingStatus:

    def __init__(self):

        self._lock = threading.Lock()
        self._title = None
        self._resolution = None
        self._dynamic_range = None
        self._immersive_audio = None

    def set(
        self,
        title,
        resolution=None,
        dynamic_range=None,
        immersive_audio=None,
    ):

        with self._lock:

            self._title = _clean(title)
            self._resolution = _clean(resolution)
            self._dynamic_range = _clean(dynamic_range)
            self._immersive_audio = _clean(immersive_audio)

    def clear(self):

        with self._lock:

            self._title = None
            self._resolution = None
            self._dynamic_range = None
            self._immersive_audio = None

    def get(self):

        with self._lock:

            if not self._title:
                return None

            return {
                "title": self._title,
                "resolution": self._resolution,
                "hdr": self._dynamic_range,
                "audio_format": self._immersive_audio,
            }


now_playing_status = NowPlayingStatus()
