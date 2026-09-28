import threading

from app.api.models import PlaybackRequest
from app.nuvio_bridge import nuvio_playback_telemetry
from app.nuvio_controller import NuvioController
from app.playback.analysis_status import (
    playback_analysis_status,
)
from app.providers.playback.base import PlaybackProvider
from app.technical.stremio_probe import StremioProbe


class NuvioPlaybackProvider(PlaybackProvider):

    name = "Nuvio"

    def __init__(
        self,
        session,
        on_playback=None,
        on_stopped=None,
        telemetry=None,
        controller=None,
        probe=None,
        analysis_status=None,
    ):

        super().__init__(session)

        self.on_playback = on_playback
        self.on_stopped = on_stopped
        self.telemetry = (
            telemetry or nuvio_playback_telemetry
        )
        self.controller = (
            controller or NuvioController()
        )
        self.probe = probe or StremioProbe()
        self.analysis_status = (
            analysis_status or playback_analysis_status
        )
        self._thread = None
        self._stop_event = threading.Event()
        self._selection_generation = 0
        self._stop_generation = 0
        self._playing = False

    def is_available(self):

        supported = getattr(
            self.controller,
            "playback_detection_supported",
            None,
        )

        return (
            self.controller.is_installed()
            and callable(supported)
            and supported()
        )

    def start(self):

        if (
            self._thread is not None
            and self._thread.is_alive()
        ):
            return

        recovered = self._recover_active_session()

        snapshot = self.telemetry.snapshot()
        self._selection_generation = snapshot[
            "selection_generation"
        ]

        if recovered:
            # The recovered selection already bumped the telemetry's
            # generation counter. Rewind our own baseline by one so the
            # watch loop below treats it as a new selection to analyse,
            # the same as a live attach event.
            self._selection_generation -= 1

        self._stop_generation = snapshot[
            "stop_generation"
        ]
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._watch,
            name="orion-nuvio-playback",
            daemon=True,
        )
        self._thread.start()

    def stop(self):

        self._stop_event.set()
        self._thread = None

    def _recover_active_session(self):
        """Nuvio's own playback state only ever reaches Orion through
        one-time console events, so a restart that lands mid-playback
        has nothing live to poll, unlike Jellyfin or AIOStreams. Only
        trust a saved checkpoint if Nuvio itself is still running -
        otherwise a stale checkpoint from an already-finished session
        could be resurrected."""

        try:
            if not self.controller.is_running():
                return False
        except Exception:
            return False

        checkpoint = self.telemetry.load_checkpoint()

        if checkpoint is None:
            return False

        self.telemetry.adopt_recovered_selection(checkpoint)

        return True

    def reset(self):

        snapshot = self.telemetry.snapshot()
        self._selection_generation = snapshot[
            "selection_generation"
        ]
        self._stop_generation = snapshot[
            "stop_generation"
        ]
        self._playing = False

    def _wait(self, seconds=0.25):

        return self._stop_event.wait(seconds)

    def _watch(self):

        while not self._stop_event.is_set():
            self.telemetry.retry_pending_attach()

            snapshot = self.telemetry.snapshot()

            if (
                snapshot["stop_generation"]
                != self._stop_generation
            ):
                self._stop_generation = snapshot[
                    "stop_generation"
                ]

                if self._playing:
                    self._playing = False

                    if self.on_stopped is not None:
                        self.on_stopped()

            if (
                snapshot["selection_generation"]
                == self._selection_generation
            ):
                self._wait()
                continue

            self._selection_generation = snapshot[
                "selection_generation"
            ]
            selected = snapshot.get("selected")

            if not selected:
                self._wait()
                continue

            print()
            print("✓ Nuvio AIOStreams media detected")
            print("Running direct FFprobe analysis...")

            self._publish_analysis_status("analysing")

            try:
                technical = self.probe.analyse(selected)
                request = self._request_from_technical(
                    technical,
                    content_type=selected.get("content_type"),
                )
            except Exception as error:
                self._publish_analysis_status("failed")
                print()
                print("✗ Nuvio analysis failed:")
                print(error)
                print()
                self._wait()
                continue

            self._publish_analysis_status("succeeded")
            self._playing = True

            print("✓ Technical metadata extracted")
            print(f"File  : {request.filename}")
            print(f"Host  : {technical.get('source_host')}")
            print(f"FPS   : {request.fps}")
            print(f"Video : {request.video_codec}")
            print(f"Audio : {request.audio_codec}")
            print(f"Layout: {request.audio_channels}")
            print(f"Immersive: {request.immersive_audio}")
            print(f"Signal: {request.dynamic_range}")
            print()

            if self.on_playback is not None:
                self.on_playback(request)

            self._wait()

    def _publish_analysis_status(self, method_name):

        method = getattr(
            self.analysis_status,
            method_name,
            None,
        )

        if not callable(method):
            return

        try:
            method("Nuvio")
        except Exception:
            # Status reporting must never interrupt playback detection.
            return

    @staticmethod
    def _request_from_technical(technical, content_type=None):

        resolution = None

        if technical.get("width") and technical.get("height"):
            resolution = (
                f"{technical['width']}x"
                f"{technical['height']}"
            )

        return PlaybackRequest(
            # Nuvio's own detection never carries a real title, only
            # technical file/stream metadata - the filename is the only
            # thing to show for "what's playing" here, same as every
            # other provider that only has a raw filename to go on.
            # attach_metadata() already cleans a filename-shaped title
            # up (e.g. "The.Matrix.1999.2160p.mkv" -> "The Matrix
            # (1999)") whenever title == filename, exactly this case.
            title=technical.get("filename"),
            content_type=(
                "episode" if content_type == "series"
                else "movie" if content_type == "movie"
                else None
            ),
            filename=technical.get("filename"),
            resolution=resolution,
            fps=technical.get("fps"),
            hdr=technical.get("hdr", False),
            dolby_vision=technical.get(
                "dolby_vision",
                False,
            ),
            video_codec=technical.get("codec"),
            video_profile=technical.get(
                "video_profile"
            ),
            pixel_format=technical.get("pixel_format"),
            video_bit_depth=technical.get(
                "video_bit_depth"
            ),
            chroma_subsampling=technical.get(
                "chroma_subsampling"
            ),
            color_range=technical.get("color_range"),
            color_space=technical.get("color_space"),
            color_transfer=technical.get(
                "color_transfer"
            ),
            color_primaries=technical.get(
                "color_primaries"
            ),
            dynamic_range=technical.get(
                "dynamic_range"
            ),
            video_signal_source=technical.get(
                "video_signal_source"
            ),
            hdr10_plus=technical.get(
                "hdr10_plus",
                False,
            ),
            audio_codec=technical.get("audio_codec"),
            audio_channels=technical.get(
                "audio_channels"
            ),
            audio_sample_rate=technical.get(
                "audio_sample_rate"
            ),
            audio_bitrate=technical.get(
                "audio_bitrate"
            ),
            audio_profile=technical.get("audio_profile"),
            immersive_audio=technical.get(
                "immersive_audio"
            ),
            bitrate=technical.get("bitrate"),
            source="Nuvio via AIOStreams",
        )
