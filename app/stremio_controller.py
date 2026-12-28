import os
import subprocess
import threading
import time
from pathlib import Path

import psutil

from app.audio.nuvio_keepalive import AudioKeepalive
from app.local_configuration import LocalConfiguration
from app.mpc_be_controller import MpcBeController
from app.vlc_controller import VlcController
from app.mpc_hc_controller import MpcHcController
from app.mpv_controller import MpvController
from app.nuvio_controller import WindowsWindowActivator
from app.stremio_external_player import (
    STREMIO_EXTERNAL_PLAYER_CHOICES,
    STREMIO_EXTERNAL_PLAYER_DEFAULT,
)
from app.technical.stremio_probe import StremioProbe


class StremioController:

    # See NuvioController.LAUNCH_SETTLE_SECONDS - same shared
    # WindowsWindowActivator, same process-scan detection gap.
    LAUNCH_SETTLE_SECONDS = 15

    # WebView2 environment that opens the shell's Chrome DevTools port
    # on 127.0.0.1 only, which StremioProbe needs for playback
    # detection. Both flags are required: --remote-allow-origins=*
    # avoids the Edge WebSocket 403. Live-verified 2026-12-28: passing
    # this on an otherwise plain launch starts Stremio cleanly (no
    # hang) and opens port 9222 with live mpv playback events flowing.
    DEBUG_BROWSER_ARGUMENTS = (
        "--remote-debugging-port=9222 --remote-allow-origins=*"
    )

    def __init__(
        self,
        probe=None,
        process_iter=None,
        process_launcher=None,
        executable=None,
        window_activator=None,
        audio_keepalive=None,
        configuration=None,
        mpv_controller=None,
        mpc_hc_controller=None,
        mpc_be_controller=None,
        vlc_controller=None,
        process_terminator=None,
    ):

        self.probe = probe or StremioProbe()
        self.process_iter = (
            process_iter or psutil.process_iter
        )
        self.process_launcher = (
            process_launcher or subprocess.Popen
        )
        self.window_activator = (
            window_activator or WindowsWindowActivator()
        )
        self.audio_keepalive = (
            audio_keepalive or AudioKeepalive()
        )
        self.configuration = (
            configuration or LocalConfiguration()
        )
        self.mpv = (
            mpv_controller
            or MpvController(configuration=self.configuration)
        )
        self.mpc_hc = (
            mpc_hc_controller
            or MpcHcController(configuration=self.configuration)
        )
        self.mpc_be = (
            mpc_be_controller
            or MpcBeController(configuration=self.configuration)
        )
        self.vlc = (
            vlc_controller
            or VlcController(configuration=self.configuration)
        )
        self.process_terminator = (
            process_terminator or self._default_terminate
        )
        self.executable = (
            Path(executable)
            if executable is not None
            else self.stremio_path()
        )
        self._recent_launch_process = None
        self._recent_launch_at = None

    def _recently_launched_process(self):

        if (
            self._recent_launch_process is None
            or self._recent_launch_at is None
        ):
            return None

        age = time.monotonic() - self._recent_launch_at

        if age > self.LAUNCH_SETTLE_SECONDS:
            return None

        if self._recent_launch_process.poll() is not None:
            return None

        return self._recent_launch_process

    @staticmethod
    def _default_terminate(process_id):

        try:
            psutil.Process(process_id).terminate()
            return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return False

    # Maps Setup's "Stremio's external player" choice onto the
    # matching entry in the separate playback-provider checklist
    # (app/managers/provider_manager.py's PROVIDERS keys) and the
    # controller to check reachability on - found live 2026-10-02:
    # status()/launch() and the dashboard diagnostic report both used
    # to hardcode mpv here regardless of this setting, so configuring
    # MPC-BE (or MPC-HC) as Stremio's external player still produced a
    # false "mpv isn't running" action-required warning forever, since
    # nothing ever checked MPC-BE's own reachability.
    _EXTERNAL_PLAYER_PROVIDER_NAMES = {
        "mpv": "mpv",
        "mpc-hc": "MPC-HC",
        "mpc-be": "MPC-BE",
        "vlc": "VLC",
    }

    def _external_player_controller(self):

        return {
            "mpv": self.mpv,
            "mpc-hc": self.mpc_hc,
            "mpc-be": self.mpc_be,
            "vlc": self.vlc,
        }.get(self._configured_external_player())

    def _external_player_display_name(self):

        return self._EXTERNAL_PLAYER_PROVIDER_NAMES.get(
            self._configured_external_player(), "its external player"
        )

    def _external_player_provider_configured(self):

        try:
            providers = self.configuration.read(
                "providers"
            ).get("providers", [])
        except Exception:
            return False

        provider_name = self._EXTERNAL_PLAYER_PROVIDER_NAMES.get(
            self._configured_external_player(), "mpv"
        )

        return provider_name in providers

    def _external_player_detection_ready(self):

        if not self._external_player_provider_configured():
            return False

        controller = self._external_player_controller()

        if controller is None:
            return False

        try:
            return bool(controller.is_reachable())
        except Exception:
            return False

    @staticmethod
    def stremio_path():

        local_app_data = os.environ.get(
            "LOCALAPPDATA"
        )

        if not local_app_data:

            return Path()

        return (
            Path(local_app_data)
            / "Programs"
            / "Stremio"
            / "stremio-shell-ng.exe"
        )

    def is_running(self):

        try:

            processes = self.process_iter(
                ["name"]
            )

            for process in processes:

                try:

                    name = process.info.get(
                        "name"
                    )

                except (
                    psutil.NoSuchProcess,
                    psutil.AccessDenied,
                ):

                    continue

                if (
                    name
                    and "stremio-shell-ng"
                    in name.lower()
                ):

                    return True

        except (
            psutil.Error,
            OSError,
        ):

            return False

        return False

    def _running_process_ids(self):

        identifiers = set()

        try:
            processes = self.process_iter(
                ["name", "pid"]
            )

            for process in processes:
                try:
                    name = str(
                        process.info.get("name") or ""
                    ).casefold()

                    if "stremio-shell-ng" not in name:
                        continue

                    process_id = process.info.get("pid")

                    if process_id:
                        identifiers.add(int(process_id))

                    children = getattr(process, "children", None)

                    if callable(children):
                        for child in children(recursive=True):
                            identifiers.add(int(child.pid))
                except (
                    psutil.NoSuchProcess,
                    psutil.AccessDenied,
                    KeyError,
                    TypeError,
                    ValueError,
                ):
                    continue
        except (psutil.Error, OSError):
            pass

        return identifiers

    def _activate(self, process_ids=None):

        try:
            return bool(
                self.window_activator.activate(
                    process_ids=(
                        set(process_ids or ())
                        | self._running_process_ids()
                    ),
                    process_id_supplier=self._running_process_ids,
                    title_hint="Stremio",
                    timeout=10.0,
                    show_command=(
                        WindowsWindowActivator.SW_MAXIMIZE
                    ),
                )
            )
        except (OSError, RuntimeError, TypeError, ValueError):
            return False

    def status(self):

        if self.probe.debugger_available():

            return {
                "state": "ready",
                "ready": True,
                "can_launch": False,
                "message": (
                    "AIOStreams playback detection "
                    "is ready."
                ),
            }

        if self.is_running():

            if self._external_player_detection_ready():

                return {
                    "state": "ready",
                    "ready": True,
                    "can_launch": False,
                    "message": (
                        "Stremio is running, and StreamGaffer is "
                        "detecting its playback through "
                        f"{self._external_player_display_name()}."
                    ),
                }

            if self._external_player_provider_configured():

                player_name = self._external_player_display_name()
                controller = self._external_player_controller()
                outdated = getattr(controller, "outdated_version", None)

                try:
                    outdated_version = (
                        outdated() if callable(outdated) else None
                    )
                except Exception:
                    outdated_version = None

                if outdated_version:
                    return {
                        "state": "restart_required",
                        "ready": False,
                        "can_launch": False,
                        "message": controller.outdated_message(
                            outdated_version
                        ),
                    }

                return {
                    "state": "restart_required",
                    "ready": False,
                    "can_launch": False,
                    "message": (
                        f"Stremio is running, but {player_name} isn't "
                        "currently running, so StreamGaffer can't "
                        "detect its playback right now. Start or "
                        "resume playback in Stremio to restore "
                        "detection."
                    ),
                }

            return {
                "state": "restart_required",
                "ready": False,
                "can_launch": False,
                "message": (
                    "Stremio is running, but StreamGaffer can't "
                    "currently detect its playback. In Stremio's "
                    "settings, turn on External Player, set "
                    f"{self._external_player_display_name()} as "
                    "your Windows default for .m3u files, and enable "
                    f"{self._external_player_display_name()} in "
                    "Setup's player connections."
                ),
            }

        try:

            installed = self.executable.is_file()

        except OSError:

            installed = False

        if not installed:

            return {
                "state": "unavailable",
                "ready": False,
                "can_launch": False,
                "message": (
                    "StreamGaffer could not find the Stremio "
                    "application."
                ),
            }

        return {
            "state": "stopped",
            "ready": False,
            "can_launch": True,
            "message": (
                (
                    "Launch Stremio. StreamGaffer will detect its "
                    "playback through "
                    f"{self._external_player_display_name()}."
                )
                if self._external_player_provider_configured()
                else (
                    "Launch Stremio. StreamGaffer will detect its "
                    "playback automatically."
                )
            ),
        }

    def _start_audio_keepalive(self, process):
        # The new shell needs the same nudge Nuvio did: Windows lets the
        # audio endpoint go idle before anything's played, and real audio
        # then needs a manual "Test" kick to come through at all. Keeping
        # a silent stream open the whole time Stremio is running prevents
        # that idle reset in the first place - confirmed live (2026-09-25).
        if not self.audio_keepalive.start():
            return

        wait = getattr(process, "wait", None)

        if not callable(wait):
            return

        def watch():
            try:
                wait()
            except (OSError, ValueError):
                pass
            self.audio_keepalive.stop()

        threading.Thread(target=watch, daemon=True).start()

    def launch(self):

        status = self.status()
        settling = self._recently_launched_process()

        if status["ready"]:

            foregrounded = self._activate()

            return {
                "ok": True,
                "foregrounded": foregrounded,
                "message": (
                    "Stremio brought to the foreground with "
                    "AIOStreams playback detection ready."
                    if foregrounded
                    else status["message"]
                ),
            }

        if settling is not None:

            # is_running()'s process scan can lag a moment behind a
            # process we only just spawned ourselves - trust that
            # concrete process over a second click racing the scan and
            # launching a genuine duplicate (see
            # NuvioController.LAUNCH_SETTLE_SECONDS).
            foregrounded = self._activate({settling.pid})

            return {
                "ok": True,
                "foregrounded": foregrounded,
                "message": "Stremio is still starting up.",
            }

        if not status["can_launch"]:

            return {
                "ok": False,
                "message": status["message"],
            }

        # Stremio's desktop shell (stremio-shell-ng) plays through an
        # in-process WebView2/mpv stack, so playback detection rides on
        # the shell's own Chrome DevTools port. Passing
        # DEBUG_BROWSER_ARGUMENTS opens that port on 127.0.0.1 only -
        # live-verified 2026-12-28: a plain launch with this environment
        # started cleanly (Responding=True), opened port 9222, and
        # streamed live mpv playback events to StremioProbe. The
        # September hangs (ee12ac0) came from combining the same
        # environment with CREATE_NO_WINDOW and a forced-maximize
        # STARTUPINFO; both stay removed - the plain launch plus the
        # environment below is the only shape confirmed live not to
        # hang the shell. _activate() below still finds and maximizes
        # the real window after launch.
        env = dict(os.environ)
        env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = (
            self.DEBUG_BROWSER_ARGUMENTS
        )

        try:

            process = self.process_launcher(
                [str(self.executable)],
                env=env,
            )

        except (OSError, subprocess.SubprocessError):

            return {
                "ok": False,
                "message": (
                    "StreamGaffer could not launch Stremio."
                ),
            }

        self._recent_launch_process = process
        self._recent_launch_at = time.monotonic()

        process_id = getattr(process, "pid", None)
        foregrounded = self._activate(
            {process_id} if process_id else None
        )
        self._start_audio_keepalive(process)

        player_configured = self._external_player_provider_configured()
        player_name = self._external_player_display_name()

        return {
            "ok": True,
            "foregrounded": foregrounded,
            "message": (
                (
                    "Stremio launched in the foreground. StreamGaffer "
                    f"will detect its playback through {player_name}."
                    if foregrounded
                    else (
                        "Stremio launched. StreamGaffer will detect "
                        f"its playback through {player_name}."
                    )
                )
                if player_configured
                else (
                    "Stremio launched in the foreground. StreamGaffer "
                    "will detect its playback automatically."
                    if foregrounded
                    else (
                        "Stremio launched. StreamGaffer will detect "
                        "its playback automatically."
                    )
                )
            ),
        }

    def close(self):

        process_ids = self._running_process_ids()

        # Whichever external player Stremio is actually configured for,
        # not hardcoded to mpv - none of mpv/MPC-HC/MPC-BE are child
        # processes of stremio-shell-ng, so none of them die with it on
        # their own (confirmed live for mpv 2026-09-28). This used to
        # always try mpv regardless of Setup's configured choice,
        # silently leaving MPC-HC/MPC-BE running orphaned whenever
        # either was the real configured player - found and fixed
        # 2026-10-01 while extending MPC-BE support.
        configured = self._configured_external_player()

        # Closed BEFORE Stremio is terminated below - found 2026-10-01
        # while investigating Richard's live report that resuming a
        # title works if he stops playback and leaves Stremio running,
        # but not if he fully closes Stremio afterwards. This used to
        # terminate Stremio first, which meant Stremio's own process
        # was already gone by the time the external player's window
        # closed, leaving nothing running that could notice the player
        # exit and persist "Continue Watching" progress for it.
        # Unconfirmed as the real root cause - see
        # docs/stremio-resume-investigation-2026-10-01.md - but closing
        # the player first is strictly more correct regardless, since
        # the old order could never give Stremio that chance at all.
        if configured == "mpc-hc":
            player_label = "MPC-HC"
            player_closed = self.mpc_hc.close().get("ok", False)
        elif configured == "mpc-be":
            player_label = "MPC-BE"
            player_closed = self.mpc_be.close().get("ok", False)
        elif configured == "vlc":
            player_label = "VLC"
            player_closed = self.vlc.close().get("ok", False)
        else:
            player_label = "mpv"
            player_closed = self.mpv.close()

        stremio_closed = (
            sum(
                1
                for process_id in process_ids
                if self.process_terminator(process_id)
            )
            > 0
        )

        if not stremio_closed and not player_closed:
            return {
                "ok": False,
                "message": (
                    "Stremio is not running."
                    if not process_ids
                    else "StreamGaffer could not close Stremio."
                ),
            }

        self.audio_keepalive.stop()

        if stremio_closed and player_closed:
            message = f"Stremio and its {player_label} playback were closed."
        elif stremio_closed:
            message = "Stremio was closed."
        else:
            message = f"{player_label} playback was closed."

        return {
            "ok": True,
            "message": message,
        }

    def _configured_external_player(self):
        # Richard's own ask 2026-10-01: Stremio's external player is a
        # Windows-level setting, not something StreamGaffer can read
        # directly, so anything that depends on which player Stremio
        # actually hands off to has to ask Setup, never assume mpv.

        try:
            playback = (
                self.configuration.read("media").get("playback")
                or {}
            )
            configured = str(
                playback.get("stremio_external_player") or ""
            ).strip()
        except Exception:
            configured = ""

        return (
            configured
            if configured in STREMIO_EXTERNAL_PLAYER_CHOICES
            else STREMIO_EXTERNAL_PLAYER_DEFAULT
        )

    def stop_playback(self):
        """Stops playback and closes the external player's own window,
        without closing Stremio itself.

        Distinct from close() above, which hard-kills Stremio too -
        this is the "just end this title, not the launcher" action
        Richard refined 2026-10-01: the external player's window
        should actually close (not just blank out behind Stremio), so
        Stremio's own window becomes the visible thing again and he
        can pick another title from there. A separate "Close Stremio"
        action exists for leaving Stremio entirely. Dispatches to
        whichever external player Setup says Stremio is actually
        configured for, by closing it the same way its own standalone
        tile would (mpv's "quit"; MPC-HC's and MPC-BE's own WM_CLOSE -
        the same message their titlebar X button sends, confirmed live
        2026-10-01 for MPC-HC to be the only path that actually
        preserves a file's resume position - MPC-BE's own close() uses
        the identical mechanism on the assumption it behaves the same
        way, not yet separately confirmed live) rather than leaving it
        running idle or hard-killing it.
        """

        configured = self._configured_external_player()

        if configured == "mpv":
            stopped = self.mpv.close()
        elif configured == "mpc-hc":
            stopped = self.mpc_hc.close().get("ok", False)
        elif configured == "mpc-be":
            stopped = self.mpc_be.close().get("ok", False)
        elif configured == "vlc":
            stopped = self.vlc.close().get("ok", False)
        else:
            return {
                "ok": False,
                "message": (
                    "Stopping just the stream isn't supported yet for "
                    "Stremio's current external player."
                ),
            }

        if not stopped:
            return {
                "ok": False,
                "message": "StreamGaffer could not stop playback.",
            }

        # Bring Stremio's own window back to the front now that the
        # external player's window is gone, the same activation
        # _activate() already does after a launch.
        self._activate()

        return {
            "ok": True,
            "message": "Playback was stopped. Stremio is still open.",
        }
