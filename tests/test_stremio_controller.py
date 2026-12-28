import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from app import stremio_controller as stremio_controller_module
from app.stremio_controller import StremioController


print("=" * 60)
print("STREMIO CONTROLLER TEST")
print("=" * 60)
print()


class FakeProbe:

    def __init__(self, available=False):

        self.available = available

    def debugger_available(self):

        return self.available


class Activator:

    def __init__(self):
        self.calls = []

    def activate(self, **options):
        self.calls.append(options)
        return True


class FakeAudioKeepalive:

    def __init__(self):
        self.starts = 0
        self.stops = 0

    def start(self):
        self.starts += 1
        return True

    def stop(self):
        self.stops += 1
        return True


class FakeConfiguration:

    def __init__(self, providers=None, stremio_external_player=None):

        self.providers = list(providers or [])
        self.stremio_external_player = stremio_external_player

    def read(self, kind):

        if kind == "providers":
            return {"providers": list(self.providers)}

        if kind == "media":
            playback = {}

            if self.stremio_external_player is not None:
                playback["stremio_external_player"] = (
                    self.stremio_external_player
                )

            return {"playback": playback}

        raise AssertionError(f"Unexpected configuration kind: {kind!r}")


class FakeMpv:

    def __init__(self, reachable=False, close_ok=False):

        self.reachable = reachable
        self.close_ok = close_ok
        self.close_calls = 0

    def is_reachable(self):

        return self.reachable

    def close(self):

        self.close_calls += 1
        return self.close_ok


class FakeMpcHc:
    # close() returns {"ok", "message"}, unlike FakeMpv's plain bool
    # above - matches the real MpcHcController.close()'s own shape.
    # Stremio's stop_playback() calls this (not a separate
    # stop_playback() of MPC-HC's own) to actually close its window.

    def __init__(self, close_ok=False):

        self.close_ok = close_ok
        self.close_calls = 0

    def close(self):

        self.close_calls += 1
        return {
            "ok": self.close_ok,
            "message": (
                "MPC-HC was closed."
                if self.close_ok
                else "StreamGaffer could not close MPC-HC."
            ),
        }


class FakeMpcBe:
    # Same {"ok", "message"} shape as FakeMpcHc above - matches the
    # real MpcBeController.close()'s own shape.

    def __init__(self, close_ok=False, reachable=False):

        self.close_ok = close_ok
        self.close_calls = 0
        self.reachable = reachable

    def is_reachable(self):

        return self.reachable

    def close(self):

        self.close_calls += 1
        return {
            "ok": self.close_ok,
            "message": (
                "MPC-BE was closed."
                if self.close_ok
                else "StreamGaffer could not close MPC-BE."
            ),
        }


with TemporaryDirectory() as temporary_directory:

    executable = (
        Path(temporary_directory)
        / "stremio-shell-ng.exe"
    )
    executable.touch()

    launches = []
    activator = Activator()
    audio_keepalive = FakeAudioKeepalive()

    def launch(command, **options):

        launches.append((command, options))
        return SimpleNamespace(pid=321, wait=lambda: None)

    controller = StremioController(
        probe=FakeProbe(),
        process_iter=lambda attributes: [],
        process_launcher=launch,
        executable=executable,
        window_activator=activator,
        audio_keepalive=audio_keepalive,
        configuration=FakeConfiguration(),
        mpv_controller=FakeMpv(),
    )

    status = controller.status()

    assert status["state"] == "stopped"
    assert status["can_launch"] is True

    result = controller.launch()

    assert result["ok"] is True
    assert result["foregrounded"] is True
    assert 321 in activator.calls[-1]["process_ids"]
    assert (
        activator.calls[-1]["show_command"]
        == 3
    )
    assert callable(
        activator.calls[-1]["process_id_supplier"]
    )
    assert launches[0][0] == [str(executable)]
    # The new Stremio shell (stremio-shell-ng) hangs on launch if
    # StreamGaffer passes CREATE_NO_WINDOW or a forced-maximize
    # STARTUPINFO - confirmed live 2026-09-25. The debug-port
    # environment alone, on an otherwise plain launch, is confirmed
    # live 2026-12-28 not to hang and to open the port playback
    # detection needs, so it is passed now - and nothing else is.
    options = launches[0][1]
    assert options.get("env", {}).get(
        "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
    ) == StremioController.DEBUG_BROWSER_ARGUMENTS
    assert "creationflags" not in options
    assert "startupinfo" not in options
    assert (
        "automatically"
        in result["message"]
    )

    print(
        "✓ Stremio launches plain with only the debug-port environment "
        "that playback detection needs - no window flags that would "
        "hang the new shell"
    )

    assert audio_keepalive.starts == 1

    deadline = time.monotonic() + 2

    while (
        audio_keepalive.stops == 0
        and time.monotonic() < deadline
    ):
        time.sleep(0.02)

    assert audio_keepalive.stops == 1

    print(
        "✓ The audio keepalive starts on launch and stops once Stremio "
        "exits, without ever touching real Windows audio output"
    )

    running_process = SimpleNamespace(
        info={"name": "stremio-shell-ng.exe", "pid": 654}
    )

    running_controller = StremioController(
        probe=FakeProbe(),
        process_iter=(
            lambda attributes: [running_process]
        ),
        process_launcher=launch,
        executable=executable,
        window_activator=activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(),
        mpv_controller=FakeMpv(),
    )

    running_status = running_controller.status()

    assert (
        running_status["state"]
        == "restart_required"
    )
    assert running_controller.launch()["ok"] is False
    assert len(launches) == 1
    assert "turn on External" in running_status["message"]

    print("✓ Running Stremio is never terminated silently")

    mpv_configured_but_stopped_controller = StremioController(
        probe=FakeProbe(),
        process_iter=(
            lambda attributes: [running_process]
        ),
        process_launcher=launch,
        executable=executable,
        window_activator=activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(providers=["mpv"]),
        mpv_controller=FakeMpv(reachable=False),
    )

    mpv_stopped_status = (
        mpv_configured_but_stopped_controller.status()
    )

    assert mpv_stopped_status["state"] == "restart_required"
    assert mpv_stopped_status["ready"] is False
    assert "mpv isn't currently running" in mpv_stopped_status["message"]
    assert "turn on External" not in mpv_stopped_status["message"]

    print(
        "✓ mpv configured but not currently running gets a distinct "
        "message from mpv never being set up at all"
    )

    mpv_running_controller = StremioController(
        probe=FakeProbe(),
        process_iter=(
            lambda attributes: [running_process]
        ),
        process_launcher=launch,
        executable=executable,
        window_activator=activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(providers=["mpv"]),
        mpv_controller=FakeMpv(reachable=True),
    )

    mpv_running_status = mpv_running_controller.status()

    assert mpv_running_status["state"] == "ready"
    assert mpv_running_status["ready"] is True
    assert "mpv" in mpv_running_status["message"]

    print(
        "✓ Stremio running with mpv detection configured and "
        "reachable is reported healthy, not a warning"
    )

    # Found live 2026-10-02: status()/launch() and the diagnostic
    # report both used to hardcode mpv here regardless of Setup's
    # "Stremio's external player" choice - configuring MPC-BE still
    # produced a false "mpv isn't running" warning forever, since
    # nothing ever checked MPC-BE's own reachability. These two tests
    # mirror the mpv ones directly above, but with MPC-BE configured.
    # An MPC-HC that is running but too old to read (test PC, 5 October
    # 2026) is named as such, instead of the misleading "isn't currently
    # running".
    class OldMpcHc:

        def is_reachable(self):
            return False

        def outdated_version(self):
            return "2.8.1.0"

        outdated_message = staticmethod(
            lambda version: f"MPC-HC {version} is too old."
        )

    outdated_hc_controller = StremioController(
        probe=FakeProbe(),
        process_iter=(
            lambda attributes: [running_process]
        ),
        process_launcher=launch,
        executable=executable,
        window_activator=activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(
            providers=["MPC-HC"],
            stremio_external_player="mpc-hc",
        ),
        mpc_hc_controller=OldMpcHc(),
    )

    outdated_hc_status = outdated_hc_controller.status()

    assert outdated_hc_status["state"] == "restart_required"
    assert outdated_hc_status["message"] == "MPC-HC 2.8.1.0 is too old."
    assert "isn't currently running" not in outdated_hc_status["message"]

    print(
        "✓ Stremio's status says an MPC-HC that is too old is too old, "
        "not that it isn't running"
    )

    mpc_be_stopped_controller = StremioController(
        probe=FakeProbe(),
        process_iter=(
            lambda attributes: [running_process]
        ),
        process_launcher=launch,
        executable=executable,
        window_activator=activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(
            providers=["MPC-BE"],
            stremio_external_player="mpc-be",
        ),
        mpc_be_controller=FakeMpcBe(reachable=False),
    )

    mpc_be_stopped_status = mpc_be_stopped_controller.status()

    assert mpc_be_stopped_status["state"] == "restart_required"
    assert mpc_be_stopped_status["ready"] is False
    assert (
        "MPC-BE isn't currently running"
        in mpc_be_stopped_status["message"]
    )
    assert "mpv" not in mpc_be_stopped_status["message"]

    print(
        "✓ Configuring MPC-BE as Stremio's external player checks "
        "MPC-BE's own reachability, with MPC-BE named in the "
        "message - not a stale mpv-specific warning"
    )

    mpc_be_running_controller = StremioController(
        probe=FakeProbe(),
        process_iter=(
            lambda attributes: [running_process]
        ),
        process_launcher=launch,
        executable=executable,
        window_activator=activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(
            providers=["MPC-BE"],
            stremio_external_player="mpc-be",
        ),
        mpc_be_controller=FakeMpcBe(reachable=True),
    )

    mpc_be_running_status = mpc_be_running_controller.status()

    assert mpc_be_running_status["state"] == "ready"
    assert mpc_be_running_status["ready"] is True
    assert "MPC-BE" in mpc_be_running_status["message"]
    assert "mpv" not in mpc_be_running_status["message"]

    print(
        "✓ Stremio running with MPC-BE configured and reachable is "
        "reported healthy, naming MPC-BE, not mpv"
    )

    ready_controller = StremioController(
        probe=FakeProbe(available=True),
        process_iter=lambda attributes: [],
        process_launcher=launch,
        executable=executable,
        window_activator=activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(),
        mpv_controller=FakeMpv(),
    )

    ready_status = ready_controller.status()

    assert ready_status["state"] == "ready"
    assert ready_status["ready"] is True

    ready_result = ready_controller.launch()
    assert ready_result["ok"] is True
    assert ready_result["foregrounded"] is True
    assert 654 not in activator.calls[-1]["process_ids"]

    print("✓ Active metadata endpoint detected")

    not_running_controller = StremioController(
        probe=FakeProbe(),
        process_iter=lambda attributes: [],
        process_launcher=launch,
        executable=executable,
        window_activator=activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(),
        mpv_controller=FakeMpv(),
    )

    not_running_close = not_running_controller.close()

    assert not_running_close["ok"] is False
    assert "not running" in not_running_close["message"]

    print("✓ Closing Stremio when it isn't running is refused plainly")

    terminated_ids = []
    close_audio_keepalive = FakeAudioKeepalive()
    closeable_controller = StremioController(
        probe=FakeProbe(),
        process_iter=(
            lambda attributes: [running_process]
        ),
        process_launcher=launch,
        executable=executable,
        window_activator=activator,
        audio_keepalive=close_audio_keepalive,
        configuration=FakeConfiguration(),
        mpv_controller=FakeMpv(),
        process_terminator=(
            lambda process_id: terminated_ids.append(process_id)
            or True
        ),
    )

    close_result = closeable_controller.close()

    assert close_result == {
        "ok": True,
        "message": "Stremio was closed.",
    }
    assert terminated_ids == [654]
    assert close_audio_keepalive.stops == 1

    print(
        "✓ Closing a running Stremio (with mpv not playing) terminates "
        "its process and stops the audio keepalive"
    )

    failed_close_controller = StremioController(
        probe=FakeProbe(),
        process_iter=(
            lambda attributes: [running_process]
        ),
        process_launcher=launch,
        executable=executable,
        window_activator=activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(),
        mpv_controller=FakeMpv(),
        process_terminator=lambda process_id: False,
    )

    failed_close = failed_close_controller.close()

    assert failed_close["ok"] is False
    assert "could not close" in failed_close["message"]

    print(
        "✓ A termination failure is reported plainly, not claimed as "
        "success"
    )

    mpv_playing_fake = FakeMpv(close_ok=True)
    both_close_audio_keepalive = FakeAudioKeepalive()
    both_closeable_controller = StremioController(
        probe=FakeProbe(),
        process_iter=(
            lambda attributes: [running_process]
        ),
        process_launcher=launch,
        executable=executable,
        window_activator=activator,
        audio_keepalive=both_close_audio_keepalive,
        configuration=FakeConfiguration(),
        mpv_controller=mpv_playing_fake,
        process_terminator=lambda process_id: True,
    )

    both_close_result = both_closeable_controller.close()

    assert both_close_result == {
        "ok": True,
        "message": "Stremio and its mpv playback were closed.",
    }
    assert mpv_playing_fake.close_calls == 1
    assert both_close_audio_keepalive.stops == 1

    print(
        "✓ Closing Stremio while mpv is playing also closes mpv - "
        "confirmed live (2026-09-28) that mpv, launched as Stremio's "
        "external player, is never a child process of Stremio and "
        "does not die with it on its own"
    )

    orphaned_mpv_fake = FakeMpv(close_ok=True)
    orphaned_mpv_controller = StremioController(
        probe=FakeProbe(),
        process_iter=lambda attributes: [],
        process_launcher=launch,
        executable=executable,
        window_activator=activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(),
        mpv_controller=orphaned_mpv_fake,
    )

    orphaned_mpv_close = orphaned_mpv_controller.close()

    assert orphaned_mpv_close == {
        "ok": True,
        "message": "mpv playback was closed.",
    }
    assert orphaned_mpv_fake.close_calls == 1

    print(
        "✓ Stremio already closed by some other means (e.g. the user "
        "closing its window directly) but mpv left playing is still "
        "fixed - closing mpv alone is reported as a real success, not "
        "a false 'Stremio is not running'"
    )

    mpc_hc_full_close = FakeMpcHc(close_ok=True)
    mpc_hc_full_close_controller = StremioController(
        probe=FakeProbe(),
        process_iter=lambda attributes: [running_process],
        process_launcher=launch,
        executable=executable,
        window_activator=activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(
            stremio_external_player="mpc-hc"
        ),
        mpv_controller=FakeMpv(close_ok=True),
        mpc_hc_controller=mpc_hc_full_close,
        process_terminator=lambda process_id: True,
    )

    mpc_hc_full_close_result = mpc_hc_full_close_controller.close()

    assert mpc_hc_full_close_result == {
        "ok": True,
        "message": "Stremio and its MPC-HC playback were closed.",
    }
    assert mpc_hc_full_close.close_calls == 1

    print(
        "✓ Closing Stremio fully now closes MPC-HC when Stremio is "
        "configured for it, not just mpv unconditionally - found and "
        "fixed 2026-10-01: close() used to always try mpv regardless "
        "of the configured external player, silently leaving MPC-HC/"
        "MPC-BE running orphaned"
    )

    mpc_be_full_close = FakeMpcBe(close_ok=True)
    mpc_be_full_close_controller = StremioController(
        probe=FakeProbe(),
        process_iter=lambda attributes: [],
        process_launcher=launch,
        executable=executable,
        window_activator=activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(
            stremio_external_player="mpc-be"
        ),
        mpv_controller=FakeMpv(close_ok=True),
        mpc_be_controller=mpc_be_full_close,
    )

    mpc_be_full_close_result = mpc_be_full_close_controller.close()

    assert mpc_be_full_close_result == {
        "ok": True,
        "message": "MPC-BE playback was closed.",
    }
    assert mpc_be_full_close.close_calls == 1

    print(
        "✓ Closing Stremio fully closes MPC-BE the same way when "
        "Stremio is already gone but MPC-BE is still configured and "
        "playing"
    )

    ordering_events = []

    class OrderTrackingMpcHc:

        def close(self):

            ordering_events.append("player")
            return {"ok": True, "message": "MPC-HC was closed."}

    def ordering_terminator(process_id):

        ordering_events.append("stremio")
        return True

    ordering_controller = StremioController(
        probe=FakeProbe(),
        process_iter=lambda attributes: [running_process],
        process_launcher=launch,
        executable=executable,
        window_activator=activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(
            stremio_external_player="mpc-hc"
        ),
        mpv_controller=FakeMpv(close_ok=True),
        mpc_hc_controller=OrderTrackingMpcHc(),
        process_terminator=ordering_terminator,
    )

    ordering_result = ordering_controller.close()

    assert ordering_result["ok"] is True
    assert ordering_events == ["player", "stremio"]

    print(
        "✓ Closing Stremio fully closes the external player BEFORE "
        "terminating Stremio's own process, not after - found 2026-10-01 "
        "while investigating a live report that resuming a title breaks "
        "specifically when using Close Stremio but not when stopping "
        "playback and leaving Stremio open: the old order killed "
        "Stremio first, leaving nothing running to notice the external "
        "player's exit and persist its resume progress "
        "(see docs/stremio-resume-investigation-2026-10-01.md)"
    )

    # --- stop_playback(): end the title, not Stremio itself ---
    # Richard's refined design (2026-10-01): this closes the external
    # player's own window entirely (mpv's "quit", MPC-HC's process
    # termination - the same close() each already has), rather than
    # leaving it open idle, so Stremio's own window becomes the
    # visible thing again.

    soft_stop_mpv = FakeMpv(close_ok=True)
    soft_stop_activator = Activator()
    soft_stop_controller = StremioController(
        probe=FakeProbe(),
        process_iter=lambda attributes: [],
        process_launcher=launch,
        executable=executable,
        window_activator=soft_stop_activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(
            stremio_external_player="mpv"
        ),
        mpv_controller=soft_stop_mpv,
    )

    soft_stop_result = soft_stop_controller.stop_playback()

    assert soft_stop_result == {
        "ok": True,
        "message": "Playback was stopped. Stremio is still open.",
    }
    assert soft_stop_mpv.close_calls == 1
    assert len(soft_stop_activator.calls) == 1

    print(
        "✓ stop_playback() closes mpv's own window (quit, not just "
        "stop) when Stremio is configured for it, then brings "
        "Stremio's own window back to the front - a real close of the "
        "external player, never Stremio itself"
    )

    failing_soft_stop_mpv = FakeMpv(close_ok=False)
    failing_soft_stop_activator = Activator()
    failing_soft_stop_controller = StremioController(
        probe=FakeProbe(),
        process_iter=lambda attributes: [],
        process_launcher=launch,
        executable=executable,
        window_activator=failing_soft_stop_activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(
            stremio_external_player="mpv"
        ),
        mpv_controller=failing_soft_stop_mpv,
    )

    failing_soft_stop_result = (
        failing_soft_stop_controller.stop_playback()
    )

    assert failing_soft_stop_result["ok"] is False
    assert not failing_soft_stop_activator.calls

    print(
        "✓ A stop_playback() failure is reported plainly and never "
        "brings Stremio's window forward - only a real close earns "
        "the window switch"
    )

    mpc_hc_soft_stop = FakeMpcHc(close_ok=True)
    mpc_hc_soft_stop_activator = Activator()
    mpc_hc_soft_stop_controller = StremioController(
        probe=FakeProbe(),
        process_iter=lambda attributes: [],
        process_launcher=launch,
        executable=executable,
        window_activator=mpc_hc_soft_stop_activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(
            stremio_external_player="mpc-hc"
        ),
        mpv_controller=FakeMpv(close_ok=True),
        mpc_hc_controller=mpc_hc_soft_stop,
    )

    mpc_hc_soft_stop_result = (
        mpc_hc_soft_stop_controller.stop_playback()
    )

    assert mpc_hc_soft_stop_result == {
        "ok": True,
        "message": "Playback was stopped. Stremio is still open.",
    }
    assert mpc_hc_soft_stop.close_calls == 1
    assert len(mpc_hc_soft_stop_activator.calls) == 1

    print(
        "✓ stop_playback() closes MPC-HC's own window the same way "
        "when Stremio is configured for it, then re-foregrounds "
        "Stremio's own window the same as the mpv case"
    )

    failing_mpc_hc_soft_stop = FakeMpcHc(close_ok=False)
    failing_mpc_hc_soft_stop_activator = Activator()
    failing_mpc_hc_soft_stop_controller = StremioController(
        probe=FakeProbe(),
        process_iter=lambda attributes: [],
        process_launcher=launch,
        executable=executable,
        window_activator=failing_mpc_hc_soft_stop_activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(
            stremio_external_player="mpc-hc"
        ),
        mpv_controller=FakeMpv(close_ok=True),
        mpc_hc_controller=failing_mpc_hc_soft_stop,
    )

    failing_mpc_hc_soft_stop_result = (
        failing_mpc_hc_soft_stop_controller.stop_playback()
    )

    assert failing_mpc_hc_soft_stop_result["ok"] is False
    assert not failing_mpc_hc_soft_stop_activator.calls

    print(
        "✓ A failed MPC-HC close is reported plainly and never "
        "brings Stremio's window forward, same as the mpv case"
    )

    mpc_be_soft_stop = FakeMpcBe(close_ok=True)
    mpc_be_soft_stop_activator = Activator()
    mpc_be_soft_stop_controller = StremioController(
        probe=FakeProbe(),
        process_iter=lambda attributes: [],
        process_launcher=launch,
        executable=executable,
        window_activator=mpc_be_soft_stop_activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(
            stremio_external_player="mpc-be"
        ),
        mpv_controller=FakeMpv(close_ok=True),
        mpc_be_controller=mpc_be_soft_stop,
    )

    mpc_be_soft_stop_result = (
        mpc_be_soft_stop_controller.stop_playback()
    )

    assert mpc_be_soft_stop_result == {
        "ok": True,
        "message": "Playback was stopped. Stremio is still open.",
    }
    assert mpc_be_soft_stop.close_calls == 1
    assert len(mpc_be_soft_stop_activator.calls) == 1

    print(
        "✓ stop_playback() closes MPC-BE's own window the same way "
        "when Stremio is configured for it, then re-foregrounds "
        "Stremio's own window the same as the mpv/MPC-HC cases"
    )

    failing_mpc_be_soft_stop = FakeMpcBe(close_ok=False)
    failing_mpc_be_soft_stop_activator = Activator()
    failing_mpc_be_soft_stop_controller = StremioController(
        probe=FakeProbe(),
        process_iter=lambda attributes: [],
        process_launcher=launch,
        executable=executable,
        window_activator=failing_mpc_be_soft_stop_activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(
            stremio_external_player="mpc-be"
        ),
        mpv_controller=FakeMpv(close_ok=True),
        mpc_be_controller=failing_mpc_be_soft_stop,
    )

    failing_mpc_be_soft_stop_result = (
        failing_mpc_be_soft_stop_controller.stop_playback()
    )

    assert failing_mpc_be_soft_stop_result["ok"] is False
    assert not failing_mpc_be_soft_stop_activator.calls

    print(
        "✓ A failed MPC-BE close is reported plainly and never "
        "brings Stremio's window forward, same as the mpv/MPC-HC cases"
    )

    vlc_soft_stop = FakeMpcBe(close_ok=True)
    vlc_soft_stop_activator = Activator()
    vlc_soft_stop_controller = StremioController(
        probe=FakeProbe(),
        process_iter=lambda attributes: [],
        process_launcher=launch,
        executable=executable,
        window_activator=vlc_soft_stop_activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(
            providers=["VLC"], stremio_external_player="vlc"
        ),
        mpv_controller=FakeMpv(close_ok=True),
        vlc_controller=vlc_soft_stop,
    )

    assert vlc_soft_stop_controller.stop_playback() == {
        "ok": True,
        "message": "Playback was stopped. Stremio is still open.",
    }
    assert vlc_soft_stop.close_calls == 1

    vlc_full_close = FakeMpcBe(close_ok=True)
    vlc_full_close_controller = StremioController(
        probe=FakeProbe(),
        process_iter=lambda attributes: [],
        process_launcher=launch,
        executable=executable,
        window_activator=activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(stremio_external_player="vlc"),
        mpv_controller=FakeMpv(close_ok=True),
        vlc_controller=vlc_full_close,
    )

    assert vlc_full_close_controller.close() == {
        "ok": True,
        "message": "VLC playback was closed.",
    }
    assert vlc_full_close.close_calls == 1

    vlc_status_controller = StremioController(
        probe=FakeProbe(),
        process_iter=lambda attributes: [running_process],
        process_launcher=launch,
        executable=executable,
        window_activator=activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(
            providers=["VLC"], stremio_external_player="vlc"
        ),
        vlc_controller=FakeMpcBe(reachable=True),
    )

    vlc_status = vlc_status_controller.status()
    assert vlc_status["state"] == "ready" and "VLC" in vlc_status["message"]
    assert "mpv" not in vlc_status["message"]

    print(
        "✓ VLC as Stremio's external player: stop, full close and the health "
        "check all go to VLC, naming VLC, never mpv"
    )

    class InaccessibleExecutable:

        def is_file(self):

            raise PermissionError()

    inaccessible_controller = StremioController(
        probe=FakeProbe(),
        process_iter=lambda attributes: [],
        process_launcher=launch,
        executable=executable,
        window_activator=activator,
        audio_keepalive=FakeAudioKeepalive(),
        configuration=FakeConfiguration(),
        mpv_controller=FakeMpv(),
    )
    inaccessible_controller.executable = (
        InaccessibleExecutable()
    )

    inaccessible_status = (
        inaccessible_controller.status()
    )

    assert (
        inaccessible_status["state"]
        == "unavailable"
    )

    print("✓ Inaccessible install path handled safely")


class FakeProcess:

    def __init__(self, pid):
        self.pid = pid
        self._exited = False

    def poll(self):
        return None if not self._exited else 0


with TemporaryDirectory() as directory:
    executable = Path(directory) / "stremio-shell-ng.exe"
    executable.touch()

    fake_clock = [1000.0]
    original_monotonic = stremio_controller_module.time.monotonic
    stremio_controller_module.time.monotonic = lambda: fake_clock[0]

    try:
        spawned = []
        activator = Activator()
        controller = StremioController(
            probe=FakeProbe(available=False),
            # Neither the debug-port probe nor the process scan sees
            # anything yet, simulating the real gap right after a
            # fresh launch.
            process_iter=lambda attributes: [],
            process_launcher=lambda *a, **k: spawned.append(
                FakeProcess(pid=6161)
            ) or spawned[-1],
            executable=executable,
            window_activator=activator,
            audio_keepalive=FakeAudioKeepalive(),
            configuration=FakeConfiguration(),
            mpv_controller=FakeMpv(),
        )

        first = controller.launch()
        assert first["ok"] is True
        assert len(spawned) == 1

        second = controller.launch()
        assert second["ok"] is True
        assert len(spawned) == 1
        assert second["message"] == "Stremio is still starting up."
        assert 6161 in activator.calls[-1]["process_ids"]

        print(
            "✓ Stremio: a second launch while the first is still "
            "settling activates the process we just spawned instead "
            "of launching a duplicate - the same shape of hang that "
            "used to freeze the shell on a bad-flags relaunch"
        )

        fake_clock[0] += StremioController.LAUNCH_SETTLE_SECONDS + 1

        third = controller.launch()
        assert third["ok"] is True
        assert len(spawned) == 2

        print(
            "✓ Stremio: once the settle window passes, a genuinely "
            "stopped instance can be launched again normally"
        )
    finally:
        stremio_controller_module.time.monotonic = original_monotonic

print()
print("✓ Stremio controller test passed")
