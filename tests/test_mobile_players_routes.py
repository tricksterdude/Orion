import time

from app.api import routes
from app.api.server import OrionAPIServer
from app.pc_input import StremioNavigator
from app.secure_settings import SecureSettingsStore
from app.mobile_tls import allow_plain_mobile_for_tests

# The running app only answers the mobile API over its encrypted port.
# This test drives those routes through Flask's plain test client, so
# it uses the tests-only opt-in (see app/mobile_tls.py).
allow_plain_mobile_for_tests()


print("=" * 60)
print("MOBILE PLAYERS ROUTE TEST")
print("=" * 60)
print()


class Player:

    def __init__(
        self,
        name,
        installed=True,
        ok=True,
        running=False,
        close_ok=True,
        stop_playback_ok=True,
        pause_ok=True,
    ):
        self.name = name
        self.installed = installed
        self.ok = ok
        self.running = running
        self.launches = 0
        self.close_ok = close_ok
        self.closes = 0
        self.stop_playback_ok = stop_playback_ok
        self.stop_playback_calls = 0
        self.pause_ok = pause_ok
        self.pause_toggles = 0
        self.audio_calls = []
        self.subtitle_calls = []

    def set_audio_track(self, index):
        self.audio_calls.append(index)
        return True

    def set_subtitle_track(self, index):
        self.subtitle_calls.append(index)
        return True

    def toggle_pause(self):
        self.pause_toggles += 1
        return self.pause_ok

    def status(self):
        return {
            "state": "stopped" if self.installed else "unavailable",
            "installed": self.installed,
            "can_launch": self.installed,
            "running": self.running,
        }

    def launch(self):
        self.launches += 1
        return {
            "ok": self.ok,
            "message": (
                f"{self.name} launched."
                if self.ok
                else f"{self.name} could not be launched."
            ),
        }

    def close(self):
        self.closes += 1
        return {
            "ok": self.close_ok,
            "message": (
                f"{self.name} was closed."
                if self.close_ok
                else f"StreamGaffer could not close {self.name}."
            ),
        }

    def stop_playback(self):
        self.stop_playback_calls += 1
        return {
            "ok": self.stop_playback_ok,
            "message": (
                f"Playback was stopped. {self.name} is still open."
                if self.stop_playback_ok
                else "StreamGaffer could not stop playback."
            ),
        }


class TrackPlayer:

    def __init__(
        self,
        name,
        audio_ok=True,
        subtitle_ok=True,
        track_list=None,
        close_ok=True,
        pause_ok=True,
        now_playing_result=None,
        configured=True,
        reachable=True,
        can_launch=False,
        launch_ok=True,
        playing_delay=0,
    ):
        self.name = name
        self.audio_ok = audio_ok
        self.subtitle_ok = subtitle_ok
        self.audio_calls = []
        self.subtitle_calls = []
        self.track_list = track_list
        self.close_ok = close_ok
        self.closes = 0
        self.pause_ok = pause_ok
        self.pause_toggles = 0
        self.now_playing_result = now_playing_result
        self.now_playing_timeouts = []
        # Only set by the dedicated concurrency test below - lets a
        # single fake simulate a slow now_playing() without adding a
        # real delay to every other test in this file.
        self.playing_delay = playing_delay
        # Only the Kodi catalog row reads these - Kodi has no
        # installed-app detection of its own, just a saved host/IP, so
        # its catalog row is built from is_configured()/is_reachable()
        # rather than player_capability_registry's usual status().
        self.configured = configured
        self.reachable = reachable
        self.can_launch = can_launch
        self.launch_ok = launch_ok
        self.launches = 0

    def is_configured(self):
        return self.configured

    def is_reachable(self, timeout=None):
        return self.reachable

    def cached_is_reachable(self, timeout=None, max_age=None):
        return self.reachable

    def can_launch_locally(self):
        return self.can_launch

    def launch(self):
        self.launches += 1
        return {
            "ok": self.launch_ok,
            "message": (
                "Kodi was launched."
                if self.launch_ok
                else "StreamGaffer could not launch Kodi."
            ),
        }

    def set_audio_track(self, index):
        self.audio_calls.append(index)
        return self.audio_ok

    def set_subtitle_track(self, index):
        self.subtitle_calls.append(index)
        return self.subtitle_ok

    def tracks(self):
        return self.track_list

    def now_playing(self, timeout=None):
        self.now_playing_timeouts.append(timeout)
        if self.playing_delay:
            time.sleep(self.playing_delay)
        return self.now_playing_result

    def close(self):
        self.closes += 1
        return {
            "ok": self.close_ok,
            "message": (
                f"{self.name} was stopped."
                if self.close_ok
                else f"StreamGaffer could not stop {self.name}."
            ),
        }

    def toggle_pause(self):
        self.pause_toggles += 1
        return self.pause_ok

    def quit_application(self):
        self.quits = getattr(self, "quits", 0) + 1
        return {
            "ok": self.close_ok,
            "message": (
                f"{self.name} was closed."
                if self.close_ok
                else f"StreamGaffer could not close {self.name}."
            ),
        }


class FakeSecureSettingsStore:

    def __init__(self, token=None):
        self.token = token
        self.connected = False

    def get(self, key, default=None):
        if key == SecureSettingsStore.MOBILE_API_TOKEN:
            return self.token
        if key == SecureSettingsStore.MOBILE_API_CONNECTED:
            return "connected" if self.connected else None
        return default

    def set(self, key, value):
        if key == SecureSettingsStore.MOBILE_API_TOKEN:
            self.token = value
        if key == SecureSettingsStore.MOBILE_API_CONNECTED:
            self.connected = True


def profile_with(
    mobile_api_enabled=True,
    network_access_enabled=True,
    remote_control=True,
):
    return {
        "media": {
            "playback": {
                "player": "Stremio",
                "network_access_enabled": network_access_enabled,
                "mobile_api_enabled": mobile_api_enabled,
                "mobile_remote_control_enabled": remote_control,
            }
        }
    }


original_stremio = routes.stremio_controller
original_nuvio = routes.nuvio_controller
original_mpc_hc = routes.mpc_hc_controller
original_mpc_be = routes.mpc_be_controller
original_mpv = routes.mpv_controller
original_kodi = routes.kodi_controller
original_jellyfin = routes.jellyfin_controller
original_emby = routes.emby_controller
original_jellyfin_media_player = routes.jellyfin_media_player
original_emby_theater = routes.emby_theater
original_plex_desktop = routes.plex_desktop
original_vlc_desktop = routes.vlc_desktop
original_receiver = routes.receiver_coordinator
original_snapshot = routes.setup_profile_manager.snapshot
original_store = routes.secure_settings_store

stremio = Player("Stremio")
nuvio = Player("Nuvio")
mpc_hc = Player("MPC-HC")
mpc_be = Player("MPC-BE", ok=False)
mpv = TrackPlayer("mpv")
kodi = TrackPlayer("Kodi")
jellyfin = TrackPlayer("Jellyfin")
emby = TrackPlayer("Emby", audio_ok=False)

jellyfin_media_player = Player("Jellyfin Media Player")
emby_theater = Player("Emby Theater")
plex_desktop = Player("Plex")
vlc_desktop = Player("VLC")

routes.stremio_controller = stremio
routes.nuvio_controller = nuvio
routes.mpc_hc_controller = mpc_hc
routes.mpc_be_controller = mpc_be
routes.mpv_controller = mpv
routes.kodi_controller = kodi
routes.jellyfin_controller = jellyfin
routes.emby_controller = emby
# Faked for the same reason as the launchable players above - without
# this, the real DesktopClientLauncher would check the real filesystem
# of whatever machine happens to run this test, making the catalog
# assertion below non-deterministic.
routes.jellyfin_media_player = jellyfin_media_player
routes.emby_theater = emby_theater
routes.plex_desktop = plex_desktop
routes.vlc_desktop = vlc_desktop
routes.receiver_coordinator = type(
    "R", (), {"begin": lambda self: {"status": "observe"}}
)()

fake_store = FakeSecureSettingsStore(token="a-real-token-value-1234567890ab")
routes.secure_settings_store = fake_store
routes.setup_profile_manager.snapshot = lambda: profile_with()

try:

    client = OrionAPIServer().app.test_client()
    AUTH = {"Authorization": "Bearer a-real-token-value-1234567890ab"}

    # --- Auth gating ---

    response = client.get("/api/mobile/players")
    assert response.status_code == 403

    response = client.post("/api/mobile/players/stremio/launch")
    assert response.status_code == 403
    assert stremio.launches == 0

    print("✓ Missing bearer token is refused for both routes")

    # --- Catalog ---

    response = client.get("/api/mobile/players", headers=AUTH)

    assert response.status_code == 200
    body = response.get_json()
    assert body["players"] == [
        {"id": "stremio", "name": "Stremio", "available": True, "can_open": True, "running": False, "track_switch_id": "mpv", "pause_id": "mpv", "stop_id": "stremio", "stop_kind": "close", "soft_stop_id": "stremio", "close_id": None, "playing": False, "navigate_id": "stremio"},
        {"id": "nuvio", "name": "Nuvio", "available": True, "can_open": True, "running": False, "track_switch_id": None, "pause_id": None, "stop_id": None, "stop_kind": None, "soft_stop_id": None, "close_id": None, "playing": False, "navigate_id": "pc"},
        {"id": "mpc-hc", "name": "MPC-HC", "available": True, "can_open": True, "running": False, "track_switch_id": "mpc-hc", "pause_id": "mpc-hc", "stop_id": "mpc-hc", "stop_kind": "close", "soft_stop_id": None, "close_id": None, "playing": False, "navigate_id": "pc"},
        {"id": "mpc-be", "name": "MPC-BE", "available": True, "can_open": True, "running": False, "track_switch_id": "mpc-be", "pause_id": "mpc-be", "stop_id": "mpc-be", "stop_kind": "close", "soft_stop_id": None, "close_id": None, "playing": False, "navigate_id": "pc"},
        {"id": "jellyfin-media-player", "name": "Jellyfin Media Player", "available": True, "can_open": True, "running": False, "track_switch_id": "jellyfin", "pause_id": "jellyfin", "stop_id": "jellyfin", "stop_kind": "stop", "soft_stop_id": None, "close_id": "jellyfin-media-player", "playing": False, "navigate_id": "pc"},
        {"id": "emby-theater", "name": "Emby Theater", "available": True, "can_open": True, "running": False, "track_switch_id": "emby", "pause_id": "emby", "stop_id": "emby", "stop_kind": "stop", "soft_stop_id": None, "close_id": "emby-theater", "playing": False, "navigate_id": "pc"},
        {"id": "plex", "name": "Plex", "available": True, "can_open": True, "running": False, "track_switch_id": None, "pause_id": "plex", "stop_id": "plex", "stop_kind": "stop", "soft_stop_id": None, "close_id": "plex", "playing": False, "navigate_id": "pc"},
        {"id": "vlc", "name": "VLC", "available": True, "can_open": True, "running": False, "track_switch_id": None, "pause_id": "vlc", "stop_id": "vlc", "stop_kind": "stop", "soft_stop_id": None, "close_id": "vlc", "playing": False, "navigate_id": "pc"},
        {"id": "kodi", "name": "Kodi", "available": True, "can_open": False, "running": True, "track_switch_id": "kodi", "pause_id": "kodi", "stop_id": "kodi", "stop_kind": "stop", "soft_stop_id": None, "close_id": "kodi", "playing": False, "navigate_id": "kodi"},
    ]

    print(
        "✓ The catalog reports the same available/can_open flags the "
        "PC homepage already uses"
    )

    # VLC and Plex cannot switch tracks, but the phone keeps Pause/Stop
    # greyed out until a row says "playing" - found live 2026-10-10.
    original_vlc_for_playing = routes.vlc_controller
    original_plex_for_playing = routes.plex_controller
    routes.vlc_controller = TrackPlayer("VLC", now_playing_result={"file": "x"})
    routes.plex_controller = TrackPlayer("Plex", now_playing_result={"x": 1})

    try:
        playing_rows = {
            row["id"]: row["playing"]
            for row in client.get(
                "/api/mobile/players", headers=AUTH
            ).get_json()["players"]
        }
        assert playing_rows["vlc"] is True
        assert playing_rows["plex"] is True

        routes.vlc_controller = TrackPlayer("VLC", now_playing_result=None)
        routes.plex_controller = TrackPlayer("Plex", now_playing_result=None)
        idle_rows = {
            row["id"]: row["playing"]
            for row in client.get(
                "/api/mobile/players", headers=AUTH
            ).get_json()["players"]
        }
        assert idle_rows["vlc"] is False
        assert idle_rows["plex"] is False
    finally:
        routes.vlc_controller = original_vlc_for_playing
        routes.plex_controller = original_plex_for_playing

    print(
        "✓ VLC and Plex rows say playing while their own now_playing() "
        "finds a film, so the phone's Pause/Stop are no longer greyed out"
    )

    assert 0.5 in jellyfin.now_playing_timeouts
    assert 0.5 in emby.now_playing_timeouts
    assert 0.5 in kodi.now_playing_timeouts
    assert None in mpv.now_playing_timeouts

    print(
        "✓ The catalog's own 'playing' check passes a short timeout "
        "override for Kodi/Jellyfin/Emby's own now_playing() - found "
        "live 2026-10-02 that an unreachable one of these paid its "
        "full, multi-second REQUEST_TIMEOUT on every single poll, "
        "one of several contributors to an ~8s Quick Launch load. "
        "mpv has no such override (a local named pipe, not a network "
        "call with a configurable timeout to begin with)"
    )

    PLAYING_CHECK_DELAY = 0.2

    for player in (mpv, kodi, jellyfin, emby):
        player.playing_delay = PLAYING_CHECK_DELAY

    playing_check_start = time.monotonic()
    client.get("/api/mobile/players", headers=AUTH)
    playing_check_elapsed = time.monotonic() - playing_check_start

    for player in (mpv, kodi, jellyfin, emby):
        player.playing_delay = 0

    assert playing_check_elapsed < 4 * PLAYING_CHECK_DELAY

    print(
        "✓ The catalog's own 'playing' check runs for every row at "
        f"once, not one after another - 4 players each taking "
        f"{PLAYING_CHECK_DELAY}s finished in "
        f"{playing_check_elapsed:.3f}s, not {4 * PLAYING_CHECK_DELAY}s+"
        " - found live 2026-10-02 that doing these one after another "
        "was a real, meaningful contributor to the mobile apps' Quick "
        "Launch menu taking several seconds to load, even after each "
        "individual check's own timeout was already bounded"
    )

    print(
        "✓ Kodi gets its own catalog row too, built from "
        "is_configured()/is_reachable() rather than the launchable-app "
        "registry every other row comes from - Richard's own ask "
        "2026-10-02 after finding Kodi had no button in either app"
    )
    print(
        "✓ stop_kind tells clients what stop_id actually does - "
        "'close' for Stremio/MPC-HC (the whole app exits), 'stop' for "
        "Jellyfin/Emby (only playback ends) - both the Android and "
        "iOS peer sessions independently asked for this 2026-10-01 "
        "rather than each hardcoding their own guess"
    )
    print(
        "✓ Each entry also reports which id to actually call for track "
        "switching - Stremio aliases to mpv (its own external-player "
        "launch, documented in docs/mpv.md), Nuvio reports null since "
        "its mpv path is only optional/unconfirmed, not a documented "
        "fact the way Stremio's is - live-reported 2026-09-29 that "
        "guessing mpv for Nuvio produced 'No active session' errors"
    )
    print(
        "✓ Jellyfin Media Player/Emby Theater now resolve track_switch_id/"
        "pause_id/stop_id through their session controller (jellyfin/"
        "emby) instead of coming back null for every control - found "
        "live 2026-10-01 (Richard: Jellyfin Media Player stayed "
        "'Running' with no Stop button reachable)"
    )
    print(
        "✓ stop_id uses its own alias, separate from track_switch_id/"
        "pause_id - Stremio stops itself (stop_id 'stremio'), not the "
        "mpv session it plays tracks through (track_switch_id 'mpv')"
    )

    nuvio.running = True

    response = client.get("/api/mobile/players", headers=AUTH)
    running_body = response.get_json()
    nuvio_entry = next(
        player for player in running_body["players"] if player["id"] == "nuvio"
    )
    assert nuvio_entry["running"] is True

    nuvio.running = False

    print(
        "✓ The catalog reports whether a player is actually running, "
        "not just whether it's installed"
    )

    mpv.now_playing_result = {"path": r"C:\Media\Film.mkv"}

    response = client.get("/api/mobile/players", headers=AUTH)
    playing_body = response.get_json()
    stremio_entry = next(
        player for player in playing_body["players"] if player["id"] == "stremio"
    )
    assert stremio_entry["playing"] is True

    mpv.now_playing_result = None

    response = client.get("/api/mobile/players", headers=AUTH)
    idle_body = response.get_json()
    idle_stremio_entry = next(
        player for player in idle_body["players"] if player["id"] == "stremio"
    )
    assert idle_stremio_entry["playing"] is False

    print(
        "✓ The catalog's 'playing' field reflects whether the "
        "resolved controller (mpv, for Stremio) actually has a file "
        "loaded right now, not just whether the app is running - "
        "Richard's own ask 2026-10-01, so the apps can grey out Play/"
        "Pause/Stop until there's really something to control"
    )

    # --- Successful launch ---

    response = client.post(
        "/api/mobile/players/stremio/launch", headers=AUTH
    )

    assert response.status_code == 200
    assert response.get_json()["message"] == "Stremio launched."
    assert stremio.launches == 1

    print("✓ A known player launches and returns its result")

    # --- Unknown player ---

    response = client.post(
        "/api/mobile/players/plex-desktop/launch", headers=AUTH
    )

    assert response.status_code == 404
    assert "not available" in response.get_json()["error"]

    print("✓ An unknown player id is refused with a 404, not a crash")

    # --- Launch failure reported as 409, not a silent 200 ---

    response = client.post(
        "/api/mobile/players/mpc-be/launch", headers=AUTH
    )

    assert response.status_code == 409
    assert response.get_json()["ok"] is False
    assert mpc_be.launches == 1

    print(
        "✓ A player that failed to launch reports 409 with ok=false, "
        "not a false-positive 200"
    )

    # --- Stop is allow-listed, enforced server-side ---

    no_token_stop = client.post("/api/mobile/players/stremio/stop")
    assert no_token_stop.status_code == 403
    assert stremio.closes == 0

    print("✓ Missing bearer token is refused for the stop route too")

    response = client.post(
        "/api/mobile/players/stremio/stop", headers=AUTH
    )

    assert response.status_code == 200
    assert response.get_json()["message"] == "Stremio was closed."
    assert stremio.closes == 1

    print("✓ Stopping Stremio closes it and returns its result")

    stremio.close_ok = False

    failed_stop = client.post(
        "/api/mobile/players/stremio/stop", headers=AUTH
    )

    assert failed_stop.status_code == 409
    assert failed_stop.get_json()["ok"] is False
    assert stremio.closes == 2

    print(
        "✓ A close failure reports 409 with ok=false, not a "
        "false-positive 200"
    )

    for other_id in ("nuvio", "plex-desktop"):

        refused_stop = client.post(
            f"/api/mobile/players/{other_id}/stop", headers=AUTH
        )

        assert refused_stop.status_code == 404
        assert "isn't supported" in refused_stop.get_json()["error"]

    assert nuvio.closes == 0
    # Still 2 from the Stremio-only calls above - never touched again
    # by any of the refused attempts.
    assert stremio.closes == 2

    print(
        "✓ Stopping a player not on the allow-list is refused with a "
        "clear error, enforced server-side - not silently no-op'd, "
        "and not left for the client to gate on its own"
    )

    mpc_hc_stop = client.post(
        "/api/mobile/players/mpc-hc/stop", headers=AUTH
    )

    assert mpc_hc_stop.status_code == 200
    assert mpc_hc_stop.get_json()["message"] == "MPC-HC was closed."
    assert mpc_hc.closes == 1

    mpc_be_stop = client.post(
        "/api/mobile/players/mpc-be/stop", headers=AUTH
    )

    assert mpc_be_stop.status_code == 200
    assert mpc_be_stop.get_json()["message"] == "MPC-BE was closed."
    assert mpc_be.closes == 1

    print(
        "✓ Stopping MPC-BE closes it and returns its result, now on "
        "the same allow-list as MPC-HC"
    )

    print(
        "✓ MPC-HC is also on the stop allow-list, confirmed safe by "
        "its own separate live test"
    )

    jellyfin_stop = client.post(
        "/api/mobile/players/jellyfin/stop", headers=AUTH
    )

    assert jellyfin_stop.status_code == 200
    assert jellyfin_stop.get_json()["message"] == "Jellyfin was stopped."
    assert jellyfin.closes == 1

    emby.close_ok = False

    emby_stop_failed = client.post(
        "/api/mobile/players/emby/stop", headers=AUTH
    )

    assert emby_stop_failed.status_code == 409
    assert emby_stop_failed.get_json()["ok"] is False
    assert emby.closes == 1

    print(
        "✓ Jellyfin and Emby are also on the stop allow-list - a "
        "native Playing/Stop command, not a hard kill, so a failure "
        "still reports 409 cleanly rather than a false-positive 200"
    )

    kodi_stop = client.post(
        "/api/mobile/players/kodi/stop", headers=AUTH
    )

    assert kodi_stop.status_code == 200
    assert kodi_stop.get_json()["message"] == "Kodi was stopped."
    assert kodi.closes == 1

    kodi.close_ok = False

    kodi_stop_failed = client.post(
        "/api/mobile/players/kodi/stop", headers=AUTH
    )

    assert kodi_stop_failed.status_code == 409
    assert kodi_stop_failed.get_json()["ok"] is False
    assert kodi.closes == 2

    print(
        "✓ Kodi is also on the stop allow-list - its own native "
        "Player.Stop command, not a hard kill, same shape as Jellyfin "
        "and Emby"
    )

    # --- Track switching ---

    no_token_track = client.post("/api/mobile/players/mpv/audio-track")
    assert no_token_track.status_code == 403
    assert mpv.audio_calls == []

    print("✓ Missing bearer token is refused for track switching too")

    response = client.post(
        "/api/mobile/players/mpv/audio-track",
        headers=AUTH,
        json={"index": 2},
    )

    assert response.status_code == 200
    assert response.get_json()["ok"] is True
    assert mpv.audio_calls == [2]

    response = client.post(
        "/api/mobile/players/kodi/subtitle-track",
        headers=AUTH,
        json={"index": -1},
    )

    assert response.status_code == 200
    assert response.get_json()["ok"] is True
    assert kodi.subtitle_calls == [-1]

    response = client.post(
        "/api/mobile/players/jellyfin/audio-track",
        headers=AUTH,
        json={"index": 1},
    )

    assert response.status_code == 200
    assert jellyfin.audio_calls == [1]

    print(
        "✓ mpv, Kodi and Jellyfin all switch tracks through the same "
        "player-scoped route, dispatched to each one's own controller"
    )

    # --- Pause: a single toggle button, not separate pause/resume ---

    no_token_pause = client.post("/api/mobile/players/mpv/pause")
    assert no_token_pause.status_code == 403
    assert mpv.pause_toggles == 0

    print("✓ Missing bearer token is refused for pause too")

    # --- D-pad navigation and the pointer ---

    class FakePcInput:

        def __init__(self):
            self.calls = []

        def navigate(self, direction):
            self.calls.append(("key", direction))
            return True

        def press(self, name):
            self.calls.append(("press", name))
            return True

        def move(self, dx, dy):
            self.calls.append(("move", dx, dy))
            return isinstance(dx, int) and isinstance(dy, int)

        def click(self, button="left"):
            self.calls.append(("click", button))
            return button in ("left", "right")

        def scroll(self, amount):
            self.calls.append(("scroll", amount))
            return isinstance(amount, int)

    kodi_navigations = []
    kodi.navigate = lambda direction: (
        kodi_navigations.append(direction) or kodi_navigate_ok[0]
    )
    kodi_navigate_ok = [True]
    original_pc_input = routes.pc_input
    original_stremio_navigator = routes.stremio_navigator
    fake_pc_input = FakePcInput()
    routes.pc_input = fake_pc_input
    # Stremio's navigator must press the fake's keys too, never the
    # real keyboard of whichever PC runs this test.
    stremio_keys = FakePcInput()
    routes.stremio_navigator = StremioNavigator(stremio_keys)

    try:
        for direction in ("up", "select", "back"):
            response = client.post(
                "/api/mobile/players/stremio/navigate",
                headers=AUTH,
                json={"direction": direction},
            )
            assert response.status_code == 200

        assert stremio_keys.calls == [
            ("press", "up"), ("press", "select"), ("press", "backspace"),
        ]
        assert client.post(
            "/api/mobile/players/stremio/navigate",
            headers=AUTH,
            json={"direction": "backspace"},
        ).status_code == 400
        assert len(stremio_keys.calls) == 3

        print(
            "✓ Stremio's Back presses Backspace, its own go-back key; "
            "everything else is the same six keys, and the phone "
            "still cannot ask for Backspace by name"
        )

        for path, body in (
            ("/api/mobile/players/pc/navigate", {"direction": "up"}),
            ("/api/mobile/pointer", {"action": "click"}),
        ):
            assert client.post(path, json=body).status_code == 403

        assert fake_pc_input.calls == []

        print(
            "✓ Missing bearer token is refused for navigation and the "
            "pointer too"
        )

        for direction in ("up", "down", "left", "right", "select", "back"):
            response = client.post(
                "/api/mobile/players/pc/navigate",
                headers=AUTH,
                json={"direction": direction},
            )
            assert response.status_code == 200
            assert response.get_json() == {"ok": True}

        assert [call[1] for call in fake_pc_input.calls] == [
            "up", "down", "left", "right", "select", "back",
        ]

        response = client.post(
            "/api/mobile/players/kodi/navigate",
            headers=AUTH,
            json={"direction": "select"},
        )
        assert response.status_code == 200
        assert kodi_navigations == ["select"]
        assert len(fake_pc_input.calls) == 6

        print(
            "✓ The D-pad presses this PC's own keys for every player "
            "except Kodi, which is driven through its own commands"
        )

        for body in ({"direction": "home"}, {}, {"direction": 4}):
            response = client.post(
                "/api/mobile/players/pc/navigate", headers=AUTH, json=body
            )
            assert response.status_code == 400
            assert "direction must be one of" in (
                response.get_json()["error"]
            )

        assert client.post(
            "/api/mobile/players/plex/navigate",
            headers=AUTH,
            json={"direction": "up"},
        ).status_code == 404
        assert len(fake_pc_input.calls) == 6

        kodi_navigate_ok[0] = False
        assert client.post(
            "/api/mobile/players/kodi/navigate",
            headers=AUTH,
            json={"direction": "up"},
        ).status_code == 409

        print(
            "✓ An unknown direction or player is refused before any "
            "key is pressed, and a Kodi that did not answer reports 409"
        )

        fake_pc_input.calls.clear()

        for body in (
            {"action": "move", "dx": 12, "dy": -7},
            {"action": "click"},
            {"action": "click", "button": "right"},
            {"action": "scroll", "amount": -2},
        ):
            response = client.post(
                "/api/mobile/pointer", headers=AUTH, json=body
            )
            assert response.status_code == 200
            assert response.get_json() == {"ok": True}

        assert fake_pc_input.calls == [
            ("move", 12, -7),
            ("click", "left"),
            ("click", "right"),
            ("scroll", -2),
        ]

        for body in (
            {"action": "type", "text": "hello"},
            {},
            {"action": "move", "dx": "far"},
            {"action": "click", "button": "middle"},
            {"action": "scroll"},
        ):
            assert client.post(
                "/api/mobile/pointer", headers=AUTH, json=body
            ).status_code == 400

        print(
            "✓ The pointer moves, clicks and scrolls, and refuses "
            "anything else - there is no way to type text"
        )

        # --- Setup's remote-control switch, off ---

        assert client.get(
            "/api/mobile/players", headers=AUTH
        ).get_json()["remote_control_enabled"] is True

        for snapshot in (
            lambda: profile_with(remote_control=False),
            # A profile saved before the switch existed has no value
            # for it at all - that must read as off, not on.
            lambda: {
                "media": {
                    "playback": {
                        "network_access_enabled": True,
                        "mobile_api_enabled": True,
                    }
                }
            },
        ):
            routes.setup_profile_manager.snapshot = snapshot
            fake_pc_input.calls.clear()
            stremio_keys.calls.clear()
            kodi_navigations.clear()

            off = client.get("/api/mobile/players", headers=AUTH).get_json()

            assert off["remote_control_enabled"] is False
            assert off["players"]
            assert all(
                player["navigate_id"] is None for player in off["players"]
            )
            # Nothing else about the rows changes.
            assert any(player["pause_id"] for player in off["players"])

            for path, body in (
                ("/api/mobile/players/pc/navigate", {"direction": "up"}),
                ("/api/mobile/players/stremio/navigate", {"direction": "back"}),
                ("/api/mobile/players/kodi/navigate", {"direction": "select"}),
                ("/api/mobile/pointer", {"action": "click"}),
                ("/api/mobile/pointer", {"action": "move", "dx": 5, "dy": 5}),
            ):
                response = client.post(path, headers=AUTH, json=body)

                assert response.status_code == 403
                assert response.get_json()["code"] == (
                    "remote_control_disabled"
                )
                assert response.get_json()["error"] == (
                    "Basic controls only. Full control can be turned "
                    "on in StreamGaffer's Setup on your PC."
                )

            assert fake_pc_input.calls == []
            assert stremio_keys.calls == []
            assert kodi_navigations == []

        routes.setup_profile_manager.snapshot = lambda: profile_with()

        print(
            "✓ With Setup's remote-control switch off (or never set), "
            "no key is pressed and the pointer does not move; the "
            "phone is told why, and the rows' other controls are "
            "untouched"
        )

    finally:
        routes.pc_input = original_pc_input
        routes.stremio_navigator = original_stremio_navigator

    pause_response = client.post(
        "/api/mobile/players/mpv/pause", headers=AUTH
    )
    assert pause_response.status_code == 200
    assert pause_response.get_json()["ok"] is True
    assert mpv.pause_toggles == 1

    kodi_pause = client.post(
        "/api/mobile/players/kodi/pause", headers=AUTH
    )
    assert kodi_pause.status_code == 200
    assert kodi.pause_toggles == 1

    jellyfin_pause = client.post(
        "/api/mobile/players/jellyfin/pause", headers=AUTH
    )
    assert jellyfin_pause.status_code == 200
    assert jellyfin.pause_toggles == 1

    mpc_hc_pause = client.post(
        "/api/mobile/players/mpc-hc/pause", headers=AUTH
    )
    assert mpc_hc_pause.status_code == 200
    assert mpc_hc.pause_toggles == 1

    mpc_be_pause = client.post(
        "/api/mobile/players/mpc-be/pause", headers=AUTH
    )
    assert mpc_be_pause.status_code == 200
    assert mpc_be.pause_toggles == 1

    emby_pause = client.post(
        "/api/mobile/players/emby/pause", headers=AUTH
    )
    assert emby_pause.status_code == 200
    assert emby.pause_toggles == 1

    print(
        "✓ mpv, Kodi, Jellyfin, MPC-HC, MPC-BE and Emby all toggle "
        "pause through the same player-scoped route, one button "
        "either pausing or resuming depending on the player's own "
        "current state - MPC-HC's own ID_PLAY_PLAYPAUSE (889) "
        "confirmed live 2026-10-01, after a first guess (902) turned "
        "out to be a different, momentary command; MPC-BE's own 889 "
        "and Emby's own Pause/Unpause are each read from/modelled on "
        "their own real source but not yet separately live-confirmed"
    )

    jellyfin.pause_ok = False

    failed_pause = client.post(
        "/api/mobile/players/jellyfin/pause", headers=AUTH
    )
    assert failed_pause.status_code == 409
    assert failed_pause.get_json()["ok"] is False

    print(
        "✓ A pause failure reports 409 with ok=false, not a "
        "false-positive 200"
    )

    unsupported_pause = client.post(
        "/api/mobile/players/nuvio/pause", headers=AUTH
    )
    assert unsupported_pause.status_code == 404
    assert (
        "isn't supported" in unsupported_pause.get_json()["error"]
    )

    print(
        "✓ Pausing a player not on the allow-list is refused with a "
        "clear error - VLC still needs its own pause command "
        "confirmed first, not assumed from this shape"
    )

    # --- Soft stop: just the stream, not the app ---

    no_token_soft_stop = client.post(
        "/api/mobile/players/stremio/soft-stop"
    )
    assert no_token_soft_stop.status_code == 403
    assert stremio.stop_playback_calls == 0

    print("✓ Missing bearer token is refused for soft stop too")

    soft_stop_response = client.post(
        "/api/mobile/players/stremio/soft-stop", headers=AUTH
    )
    assert soft_stop_response.status_code == 200
    assert soft_stop_response.get_json()["ok"] is True
    assert stremio.stop_playback_calls == 1

    print(
        "✓ Soft-stopping Stremio stops just the stream and reports "
        "its result, a separate action from the stop route's hard "
        "close above"
    )

    stremio.stop_playback_ok = False

    failed_soft_stop = client.post(
        "/api/mobile/players/stremio/soft-stop", headers=AUTH
    )
    assert failed_soft_stop.status_code == 409
    assert failed_soft_stop.get_json()["ok"] is False

    print(
        "✓ A soft-stop failure reports 409 with ok=false, not a "
        "false-positive 200"
    )

    mpc_hc_unsupported_soft_stop = client.post(
        "/api/mobile/players/mpc-hc/soft-stop", headers=AUTH
    )
    assert mpc_hc_unsupported_soft_stop.status_code == 404

    print(
        "✓ MPC-HC has no standalone soft-stop of its own - its real "
        "ID_PLAY_STOP command (890) was confirmed live 2026-10-01 to "
        "reset a file's saved resume position to 0 rather than "
        "preserving it, so it's never offered as a selectable action; "
        "Stremio's own soft-stop still reaches MPC-HC through its "
        "proper close() instead, which does preserve it"
    )

    unsupported_soft_stop = client.post(
        "/api/mobile/players/jellyfin/soft-stop", headers=AUTH
    )
    assert unsupported_soft_stop.status_code == 404
    assert (
        "isn't supported" in unsupported_soft_stop.get_json()["error"]
    )

    print(
        "✓ Soft-stopping a player not on the allow-list is refused "
        "with a clear error - Jellyfin/Emby already have a real soft "
        "stop through their existing stop_id, so they don't need a "
        "second one, and nothing else has a confirmed soft-stop "
        "command yet"
    )

    # --- Close: the GUI client app itself, not just the stream ---

    no_token_close = client.post(
        "/api/mobile/players/jellyfin-media-player/close"
    )
    assert no_token_close.status_code == 403
    assert jellyfin_media_player.closes == 0

    print("✓ Missing bearer token is refused for close too")

    jmp_close = client.post(
        "/api/mobile/players/jellyfin-media-player/close", headers=AUTH
    )
    assert jmp_close.status_code == 200
    assert (
        jmp_close.get_json()["message"]
        == "Jellyfin Media Player was closed."
    )
    assert jellyfin_media_player.closes == 1

    print(
        "✓ Closing Jellyfin Media Player closes the GUI app itself, "
        "separate from stop_id's existing stream-only stop"
    )

    emby_theater.close_ok = False

    failed_emby_close = client.post(
        "/api/mobile/players/emby-theater/close", headers=AUTH
    )
    assert failed_emby_close.status_code == 409
    assert failed_emby_close.get_json()["ok"] is False
    assert emby_theater.closes == 1

    print(
        "✓ A close failure for Emby Theater reports 409 with "
        "ok=false, not a false-positive 200"
    )

    kodi.close_ok = True
    kodi_closes_before = kodi.closes
    kodi_exit = client.post("/api/mobile/players/kodi/close", headers=AUTH)
    assert kodi_exit.status_code == 200, (kodi_exit.status_code, kodi_exit.get_json())
    assert kodi_exit.get_json()["message"] == "Kodi was closed."
    assert kodi.quits == 1
    assert kodi.closes == kodi_closes_before, "Exit closes the app; it must not be the stop-playback call"

    kodi.close_ok = False
    failed_kodi_exit = client.post("/api/mobile/players/kodi/close", headers=AUTH)
    assert failed_kodi_exit.status_code == 409
    assert failed_kodi_exit.get_json()["ok"] is False
    kodi.close_ok = True

    print(
        "✓ Kodi has an Exit: POST /api/mobile/players/kodi/close quits the Kodi "
        "app (not just the film), reports 409 on failure, and its catalog row "
        "carries close_id \"kodi\""
    )

    for new_player, fake in (("plex", plex_desktop), ("vlc", vlc_desktop)):
        launched = client.post(
            f"/api/mobile/players/{new_player}/launch", headers=AUTH
        )
        assert launched.status_code == 200 and fake.launches == 1
        closed = client.post(
            f"/api/mobile/players/{new_player}/close", headers=AUTH
        )
        assert closed.status_code == 200 and fake.closes == 1

    print("✓ Plex and VLC can be launched and exited from the phone")

    original_vlc_controller = routes.vlc_controller
    original_media_key_pauser = routes.media_key_pauser
    original_plex_for_keys = routes.plex_controller
    fake_vlc = Player("VLC")
    fake_media_key = Player("Plex")
    routes.vlc_controller = fake_vlc
    routes.media_key_pauser = fake_media_key
    routes.plex_controller = TrackPlayer(
        "Plex", now_playing_result={"film": 1}
    )

    try:
        vlc_pause = client.post(
            "/api/mobile/players/vlc/pause", headers=AUTH
        )
        assert vlc_pause.status_code == 200 and fake_vlc.pause_toggles == 1
        plex_pause = client.post(
            "/api/mobile/players/plex/pause", headers=AUTH
        )
        assert (
            plex_pause.status_code == 200
            and fake_media_key.pause_toggles == 1
        )
        vlc_stop = client.post(
            "/api/mobile/players/vlc/stop", headers=AUTH
        )
        assert vlc_stop.status_code == 200
        assert fake_vlc.stop_playback_calls == 1
        assert fake_vlc.closes == 0
        fake_vlc.stop_playback_ok = False
        failed_vlc_stop = client.post(
            "/api/mobile/players/vlc/stop", headers=AUTH
        )
        assert failed_vlc_stop.status_code == 409
        fake_vlc.pause_ok = False
        failed_vlc_pause = client.post(
            "/api/mobile/players/vlc/pause", headers=AUTH
        )
        assert failed_vlc_pause.status_code == 409
        # Plex's Stop is the Stop media key, and it never closes Plex.
        plex_stop = client.post(
            "/api/mobile/players/plex/stop", headers=AUTH
        )
        assert plex_stop.status_code == 200
        assert fake_media_key.stop_playback_calls == 1
        assert fake_media_key.closes == 0
        fake_media_key.stop_playback_ok = False
        assert (
            client.post(
                "/api/mobile/players/plex/stop", headers=AUTH
            ).status_code
            == 409
        )
        # With nothing playing in Plex the media keys are never sent,
        # so Spotify or a browser tab cannot be paused by mistake.
        routes.plex_controller = TrackPlayer("Plex", now_playing_result=None)
        pauses_before = fake_media_key.pause_toggles
        stops_before = fake_media_key.stop_playback_calls
        assert (
            client.post(
                "/api/mobile/players/plex/pause", headers=AUTH
            ).status_code
            == 409
        )
        assert (
            client.post(
                "/api/mobile/players/plex/stop", headers=AUTH
            ).status_code
            == 409
        )
        assert fake_media_key.pause_toggles == pauses_before
        assert fake_media_key.stop_playback_calls == stops_before
    finally:
        routes.vlc_controller = original_vlc_controller
        routes.media_key_pauser = original_media_key_pauser
        routes.plex_controller = original_plex_for_keys

    print(
        "✓ VLC pauses and stops (leaving VLC open) and Plex pauses "
        "and stops (media keys) from the phone"
    )

    unsupported_close = client.post(
        "/api/mobile/players/jellyfin/close", headers=AUTH
    )
    assert unsupported_close.status_code == 404
    assert (
        "isn't supported" in unsupported_close.get_json()["error"]
    )

    print(
        "✓ Closing a player not on the allow-list is refused with a "
        "clear error - the session controllers (jellyfin/emby) have "
        "no window of their own to close, only their GUI clients do"
    )

    response = client.post(
        "/api/mobile/players/emby/audio-track",
        headers=AUTH,
        json={"index": 3},
    )

    assert response.status_code == 409
    assert response.get_json()["ok"] is False

    print(
        "✓ A track switch the player itself refused reports 409 with "
        "ok=false, not a false-positive 200"
    )

    response = client.post(
        "/api/mobile/players/mpv/audio-track",
        headers=AUTH,
        json={},
    )

    assert response.status_code == 400
    assert "index is required" in response.get_json()["error"]
    assert mpv.audio_calls == [2]

    print(
        "✓ A missing index is refused with a 400 before touching any "
        "controller, not silently defaulted"
    )

    response = client.post(
        "/api/mobile/players/plex/audio-track",
        headers=AUTH,
        json={"index": 0},
    )

    assert response.status_code == 404
    assert "isn't supported" in response.get_json()["error"]

    print(
        "✓ A player not on the track-switch allow-list (Plex has no "
        "track-switch API at all) is refused with a clear error"
    )

    # --- Listing tracks ---

    mpv.track_list = {
        "audio": [
            {"index": 1, "label": "English TrueHD 7.1"},
            {"index": 2, "label": "English AC3 5.1"},
        ],
        "subtitle": [{"index": 1, "label": "English (SDH)"}],
    }

    response = client.get(
        "/api/mobile/players/mpv/tracks", headers=AUTH
    )

    assert response.status_code == 200
    assert response.get_json() == {
        "audio": [
            {"index": 1, "label": "Dolby TrueHD"},
            {"index": 2, "label": "Dolby Digital"},
        ],
        "subtitle": [{"index": 1, "label": "English - SDH"}],
    }
    # The player's own list is never modified, only what's sent out.
    assert mpv.track_list["audio"][0]["label"] == "English TrueHD 7.1"
    assert mpv.track_list["subtitle"][0]["label"] == "English (SDH)"

    print(
        "✓ Listing tracks returns each type's real tracks for a "
        "supported player, with audio names cleaned down to just the "
        "format and subtitle names to just the language (Richard's "
        "own asks 2026-10-02)"
    )

    kodi.track_list = None

    response = client.get(
        "/api/mobile/players/kodi/tracks", headers=AUTH
    )

    assert response.status_code == 409
    assert "No active session" in response.get_json()["error"]

    print(
        "✓ Listing tracks with no active session is refused with a "
        "409, not a false-positive empty list"
    )

    response = client.get(
        "/api/mobile/players/plex/tracks", headers=AUTH
    )

    assert response.status_code == 404
    assert "isn't supported" in response.get_json()["error"]

    print(
        "✓ Listing tracks for a player not on the allow-list is "
        "refused with a clear error, same as switching"
    )

    no_token_tracks = client.get("/api/mobile/players/mpv/tracks")
    assert no_token_tracks.status_code == 403

    print("✓ Missing bearer token is refused for listing tracks too")

    # --- Stremio's external player is a Setup choice, not a hardcoded
    # guess - found live 2026-10-01 after a Windows file-association
    # change made it look like Stremio had stopped using mpv at all. If
    # a user genuinely configures Stremio to use a different external
    # player, StreamGaffer must follow that choice rather than keep
    # trying to control mpv. ---

    class FakeLocalConfiguration:

        def __init__(self, playback):
            self.playback = playback

        def read(self, kind):
            assert kind == "media"
            return {"playback": self.playback}

    original_local_configuration = routes.local_configuration

    try:
        routes.local_configuration = FakeLocalConfiguration(
            {"stremio_external_player": "mpc-hc"}
        )

        response = client.get("/api/mobile/players", headers=AUTH)
        stremio_entry = next(
            player
            for player in response.get_json()["players"]
            if player["id"] == "stremio"
        )

        assert stremio_entry["track_switch_id"] == "mpc-hc"
        # MPC-HC's own real pause command (confirmed live 2026-10-01)
        # is in _PAUSE_CONTROLLERS now, so choosing it for Stremio
        # correctly reaches it too.
        assert stremio_entry["pause_id"] == "mpc-hc"
        # Stop never follows this alias - Stremio always stops itself,
        # regardless of which player it hands playback off to.
        assert stremio_entry["stop_id"] == "stremio"

        print(
            "✓ Choosing MPC-HC as Stremio's external player in Setup "
            "changes its track_switch_id and pause_id to mpc-hc too, "
            "and leaves stop_id as 'stremio' (stopping Stremio never "
            "means stopping whatever it's playing through)"
        )

        routes.local_configuration = FakeLocalConfiguration(
            {"stremio_external_player": "not-a-real-choice"}
        )

        response = client.get("/api/mobile/players", headers=AUTH)
        stremio_entry = next(
            player
            for player in response.get_json()["players"]
            if player["id"] == "stremio"
        )

        assert stremio_entry["track_switch_id"] == "mpv"
        assert stremio_entry["pause_id"] == "mpv"

        print(
            "✓ An invalid/corrupted stremio_external_player value "
            "falls back to mpv rather than breaking the catalog"
        )
    finally:
        routes.local_configuration = original_local_configuration

    # --- Kodi's own catalog row ---

    kodi.configured = False

    response = client.get("/api/mobile/players", headers=AUTH)
    ids = [player["id"] for player in response.get_json()["players"]]

    assert "kodi" not in ids

    print(
        "✓ Kodi has no catalog row at all until a host is actually "
        "configured - nothing useful to show a mobile client before "
        "then"
    )

    kodi.configured = True
    kodi.reachable = False

    response = client.get("/api/mobile/players", headers=AUTH)
    kodi_entry = next(
        player
        for player in response.get_json()["players"]
        if player["id"] == "kodi"
    )

    assert kodi_entry["available"] is True
    assert kodi_entry["running"] is False
    assert kodi_entry["can_open"] is False

    print(
        "✓ A configured but unreachable, not-locally-launchable Kodi "
        "still gets a row - 'available' only means configured, "
        "'running' reflects whether it's actually reachable right now"
    )

    kodi.can_launch = True

    response = client.get("/api/mobile/players", headers=AUTH)
    kodi_entry = next(
        player
        for player in response.get_json()["players"]
        if player["id"] == "kodi"
    )

    assert kodi_entry["running"] is False
    assert kodi_entry["can_open"] is True

    print(
        "✓ can_open turns true once Kodi genuinely needs launching AND "
        "StreamGaffer could plausibly do it (configured host is this "
        "PC, a local install exists) - Richard's own ask 2026-10-02, "
        "once he confirmed his real Kodi runs on the same PC"
    )

    kodi.reachable = True

    response = client.get("/api/mobile/players", headers=AUTH)
    kodi_entry = next(
        player
        for player in response.get_json()["players"]
        if player["id"] == "kodi"
    )

    assert kodi_entry["running"] is True
    assert kodi_entry["can_open"] is False

    print(
        "✓ can_open goes back to false once Kodi is actually reachable "
        "- even though local launch is possible, there's nothing left "
        "to launch (found live 2026-10-02, iOS message 046: a "
        "reachable-but-can_open-true row told clients a launch tap "
        "was safe when it wasn't - this is the fix for that, now that "
        "can_open has a real meaning rather than always being false)"
    )

    kodi.can_launch = False

    no_token_kodi_launch = client.post(
        "/api/mobile/players/kodi/launch"
    )
    assert no_token_kodi_launch.status_code == 403
    assert kodi.launches == 0

    kodi_launch = client.post(
        "/api/mobile/players/kodi/launch", headers=AUTH
    )

    assert kodi_launch.status_code == 200
    assert kodi_launch.get_json()["message"] == "Kodi was launched."
    assert kodi.launches == 1

    kodi.launch_ok = False

    kodi_launch_failed = client.post(
        "/api/mobile/players/kodi/launch", headers=AUTH
    )

    assert kodi_launch_failed.status_code == 409
    assert kodi_launch_failed.get_json()["ok"] is False
    assert kodi.launches == 2

    print(
        "✓ Kodi's own launch route works through the same generic "
        "/api/mobile/players/<id>/launch endpoint every other "
        "launchable player uses, via its own small fallback since "
        "Kodi isn't registered in player_capability_registry"
    )

finally:

    routes.stremio_controller = original_stremio
    routes.nuvio_controller = original_nuvio
    routes.mpc_hc_controller = original_mpc_hc
    routes.mpc_be_controller = original_mpc_be
    routes.mpv_controller = original_mpv
    routes.kodi_controller = original_kodi
    routes.jellyfin_controller = original_jellyfin
    routes.emby_controller = original_emby
    routes.jellyfin_media_player = original_jellyfin_media_player
    routes.emby_theater = original_emby_theater
    routes.plex_desktop = original_plex_desktop
    routes.vlc_desktop = original_vlc_desktop
    routes.receiver_coordinator = original_receiver
    routes.setup_profile_manager.snapshot = original_snapshot
    routes.secure_settings_store = original_store

print()
print("✓ Mobile players route test passed")
