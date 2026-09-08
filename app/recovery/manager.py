import time


class PlaybackRecoveryManager:

    DEFAULT_WAIT_SECONDS = 5.0
    POLL_SECONDS = 0.1

    def __init__(
        self,
        has_pending,
        next_playback,
        stop_requested=None,
        wait_seconds=None,
        clock=None,
        sleeper=None,
    ):

        self.has_pending = has_pending
        self.next_playback = next_playback
        self.stop_requested = stop_requested or (lambda: False)
        self.wait_seconds = (
            self.DEFAULT_WAIT_SECONDS
            if wait_seconds is None
            else max(0.0, float(wait_seconds))
        )
        self.clock = clock or time.monotonic
        self.sleeper = sleeper or time.sleep

    def recover(self):

        if not self.has_pending():

            return {
                "status": "none",
                "request": None,
            }

        deadline = self.clock() + self.wait_seconds

        while not self.stop_requested():

            request = self.next_playback()

            if request is not None:

                return {
                    "status": "active",
                    "request": request,
                }

            remaining = deadline - self.clock()

            if remaining <= 0:

                break

            self.sleeper(
                min(self.POLL_SECONDS, remaining)
            )

        return {
            "status": "restore",
            "request": None,
        }
