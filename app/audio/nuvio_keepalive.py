import tempfile
import threading
import wave
from pathlib import Path


class WindowsWavePlayback:

    def start(self, path):

        import winsound

        winsound.PlaySound(
            str(path),
            winsound.SND_ASYNC
            | winsound.SND_LOOP
            | winsound.SND_FILENAME
            | winsound.SND_NODEFAULT,
        )

    def stop(self):

        import winsound

        winsound.PlaySound(None, 0)


class AudioKeepalive:
    """Loops a near-silent WAV so Windows never lets the audio endpoint go idle - used by both Nuvio and Stremio."""

    SAMPLE_RATE = 48_000
    CHANNELS = 2
    SAMPLE_WIDTH = 2
    DURATION_SECONDS = 1

    def __init__(self, playback=None):

        self.playback = playback or WindowsWavePlayback()
        self._temporary = None
        self._path = None
        self._active = False
        self._lock = threading.RLock()

    @property
    def active(self):

        with self._lock:
            return self._active

    @classmethod
    def _write_silence(cls, path):

        frame_count = cls.SAMPLE_RATE * cls.DURATION_SECONDS
        frames = bytearray(frame_count * cls.CHANNELS * cls.SAMPLE_WIDTH)

        # Found 2026-10-01: genuine digital silence (every sample zero,
        # the previous version here) is exactly what the established
        # tools for this problem (Sound Keeper, HdmiKeepAlive) deliberately
        # avoid - Windows' audio stack or the receiver itself can still
        # treat a truly-zero stream as "no signal" and drop the HDMI link
        # even while something is nominally playing. One smallest-possible
        # (quietest representable, amplitude 1 of 32767) sample per loop
        # keeps the stream genuinely non-silent while staying inaudible.
        frames[0] = 1

        with wave.open(str(path), "wb") as output:
            output.setnchannels(cls.CHANNELS)
            output.setsampwidth(cls.SAMPLE_WIDTH)
            output.setframerate(cls.SAMPLE_RATE)
            output.writeframes(bytes(frames))

    def start(self):

        with self._lock:
            if self._active:
                return True

            temporary = None

            try:
                temporary = tempfile.TemporaryDirectory(
                    prefix="streamgaffer-nuvio-audio-"
                )
                path = Path(temporary.name) / "keepalive.wav"
                self._write_silence(path)
                self.playback.start(path)
            except Exception:
                if temporary is not None:
                    try:
                        temporary.cleanup()
                    except Exception:
                        pass
                return False

            self._temporary = temporary
            self._path = path
            self._active = True
            return True

    def stop(self):

        with self._lock:
            if not self._active and self._temporary is None:
                return True

            stopped = True

            try:
                self.playback.stop()
            except Exception:
                stopped = False

            temporary = self._temporary
            self._temporary = None
            self._path = None
            self._active = False

            if temporary is not None:
                try:
                    temporary.cleanup()
                except Exception:
                    stopped = False

            return stopped

    def restart(self):

        if not self.stop():
            return False

        return self.start()
