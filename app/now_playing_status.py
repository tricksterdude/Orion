import threading


class NowPlayingStatus:

    def __init__(self):

        self._lock = threading.Lock()
        self._title = None

    def set(self, title):

        with self._lock:

            self._title = str(title).strip() if title else None

    def clear(self):

        with self._lock:

            self._title = None

    def get(self):

        with self._lock:

            return {"title": self._title} if self._title else None


now_playing_status = NowPlayingStatus()
