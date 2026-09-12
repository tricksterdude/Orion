import math


class DisplayController:

    NATIVE_RATE_MAP = {
        23.976: 23,
        24.000: 24,
        25.000: 25,
        29.970: 29,
        30.000: 30,
        50.000: 50,
        59.940: 59,
        60.000: 60,
    }
    MAX_RATE_ERROR = 0.05

    def choose_refresh(self, fps):

        try:
            source_rate = float(fps)
        except (TypeError, ValueError):
            return None

        if not math.isfinite(source_rate) or source_rate <= 0:
            return None

        closest = min(
            self.NATIVE_RATE_MAP,
            key=lambda value: abs(value - source_rate),
        )

        if abs(closest - source_rate) > self.MAX_RATE_ERROR:
            return None

        return self.NATIVE_RATE_MAP[closest]
