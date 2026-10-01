import wave
from pathlib import Path

from app.audio.nuvio_keepalive import AudioKeepalive


print("=" * 60)
print("NUVIO AUDIO KEEPALIVE TEST")
print("=" * 60)
print()


class FakePlayback:

    def __init__(self, fail_start=False, fail_stop=False):
        self.fail_start = fail_start
        self.fail_stop = fail_stop
        self.starts = []
        self.stops = 0

    def start(self, path):
        path = Path(path)
        assert path.is_file()

        with wave.open(str(path), "rb") as source:
            assert source.getframerate() == 48_000
            assert source.getnchannels() == 2
            assert source.getsampwidth() == 2
            frames = source.readframes(source.getnframes())
            assert frames
            # Not genuine digital silence (see nuvio_keepalive.py) - exactly
            # one smallest-possible non-zero sample per loop, the rest zero.
            assert any(frames)
            assert sum(frames) == 1

        self.starts.append(path)

        if self.fail_start:
            raise RuntimeError("simulated start failure")

    def stop(self):
        self.stops += 1

        if self.fail_stop:
            raise RuntimeError("simulated stop failure")


playback = FakePlayback()
keepalive = AudioKeepalive(playback=playback)

assert keepalive.active is False
assert keepalive.start() is True
assert keepalive.active is True
assert keepalive.start() is True
assert len(playback.starts) == 1
path = playback.starts[0]
assert path.is_file()

assert keepalive.stop() is True
assert keepalive.active is False
assert playback.stops == 1
assert not path.exists()
assert keepalive.stop() is True
assert playback.stops == 1

print("✓ Silent 48 kHz stereo output starts once and cleans up safely")

failed_playback = FakePlayback(fail_start=True)
failed = AudioKeepalive(playback=failed_playback)
assert failed.start() is False
assert failed.active is False
assert failed_playback.starts
assert not failed_playback.starts[0].exists()

print("✓ A failed start leaves no active output or temporary file")

stop_failure = FakePlayback(fail_stop=True)
unclean = AudioKeepalive(playback=stop_failure)
assert unclean.start() is True
unclean_path = stop_failure.starts[0]
assert unclean.stop() is False
assert unclean.active is False
assert not unclean_path.exists()

print("✓ Stop failures remain contained and temporary files are removed")
print()
print("✓ Nuvio audio keepalive test passed")
