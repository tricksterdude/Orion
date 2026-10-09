import copy
import tempfile
from pathlib import Path

from app.api import routes
from app.api.server import OrionAPIServer
from app.mpc_be_controller import MpcBeConfigurationError, MpcBeController
from app.player_detection import PlayerDetector, PlayerLocationStore
from app.setup_profile import SetupProfileError


print("=" * 60)
print("WIZARD: SET UP YOUR PLAYERS TEST")
print("=" * 60)
print()


class FakeProfileManager:
    SUPPORTED_PROVIDERS = routes.SetupProfileManager.SUPPORTED_PROVIDERS

    def __init__(self):
        self.profile = {
            "version": 1,
            "media": {
                "playback": {
                    "player": "Stremio",
                    "mpc_be_port": 24685,
                    "mpc_be_display_refresh_managed": False,
                    "mpc_be_audio_passthrough": False,
                    "jellyfin_host": "",
                },
                "audio": {},
                "display": {},
            },
            "services": [],
            "providers": [],
            "provider_failover": {"enabled": False, "preferred": "", "backup": ""},
        }

    def snapshot(self):
        return copy.deepcopy(self.profile)

    def save(self, profile, mark_complete=True):
        try:
            MpcBeController.validate_port(profile["media"]["playback"]["mpc_be_port"])
        except MpcBeConfigurationError as error:
            raise SetupProfileError(str(error), section="Player connection settings")
        self.profile = copy.deepcopy(profile)

    def completed(self):
        return False  # still inside the wizard


class FakeServiceStatus:
    def reload(self):
        pass


class FakeMpcBe:
    def __init__(self):
        self.running, self.reachable = False, False

    def is_running(self):
        return self.running

    def is_reachable(self):
        return self.reachable

    def port_problem(self):
        return None


class FakeJellyfin:
    def is_reachable(self):
        return True

    def now_playing(self):
        return None

    def identify_server(self):
        return {"kind": "Jellyfin", "name": "x"}

    def port_problem(self):
        return None


class FakeSecrets:
    def __init__(self):
        self.values = {}

    def configured(self, key):
        return key in self.values

    def set(self, key, value):
        self.values[key] = value


original = {
    name: getattr(routes, name)
    for name in (
        "player_detector", "setup_profile_manager", "service_status",
        "secure_settings_store", "mpc_be_controller", "jellyfin_controller",
    )
}

with tempfile.TemporaryDirectory() as raw:
    root = Path(raw)
    program_files = root / "Program Files"
    (program_files / "MPC-BE").mkdir(parents=True)
    (program_files / "MPC-BE" / "mpc-be64.exe").write_bytes(b"x")
    routes.player_detector = PlayerDetector(
        store=PlayerLocationStore(root / "loc.json"),
        environment={"ProgramFiles": str(program_files)},
        registry=False, which=lambda name: None, drives=[],
    )
    manager = FakeProfileManager()
    routes.setup_profile_manager = manager
    routes.service_status = FakeServiceStatus()
    routes.secure_settings_store = FakeSecrets()
    fake_be = FakeMpcBe()
    routes.mpc_be_controller = fake_be
    routes.jellyfin_controller = FakeJellyfin()

    try:
        client = OrionAPIServer().app.test_client()
        token = routes.settings_management_token

        # The list: the player found on this PC, and the servers to choose from.
        page = client.get("/first-run/players").get_data(as_text=True)
        assert "Set up your players" in page
        assert "MPC-BE" in page and "Needs setup" in page
        assert "/players/mpc-be/guide?wizard=1" in page
        assert "Media servers" in page
        for server in ("jellyfin", "emby", "plex", "kodi"):
            assert f"/players/{server}/guide?wizard=1" in page, server
        assert "Restart StreamGaffer now" in page
        # Players that are not on this PC are not listed as rows.
        assert "/players/vlc/guide?wizard=1" not in page
        print("✓ The wizard's last step lists the players found, and the servers to choose from")

        # A guide opened from it is in wizard mode.
        guide = client.get("/players/mpc-be/guide?wizard=1").get_data(as_text=True)
        assert "Back to your players" in guide and "Save and go back" in guide
        assert 'name="wizard" value="1"' in guide
        assert 'id="save-restart-button"' not in guide and "Open Setup" not in guide
        assert "Back to the dashboard" not in guide
        normal = client.get("/players/mpc-be/guide").get_data(as_text=True)
        assert 'id="save-restart-button"' in normal and "Save and go back" not in normal
        print("✓ A guide opened from the wizard says 'Save and go back', with no restart or Setup buttons")

        # Saving from it goes back to the list; checking stays in the guide.
        saved = client.post("/players/mpc-be/guide/save", data={
            "token": token, "action": "wizard", "wizard": "1",
            "port": "24700", "monitoring": "on",
        })
        assert saved.status_code == 302
        assert saved.headers["Location"].endswith("/first-run/players")
        assert manager.profile["media"]["playback"]["mpc_be_port"] == "24700"
        assert "MPC-BE" in manager.profile["providers"]
        checked = client.post("/players/mpc-be/guide/save", data={
            "token": token, "action": "check", "wizard": "1",
            "port": "24700", "monitoring": "on",
        })
        assert "wizard=1" in checked.headers["Location"]
        assert "restart=1" not in checked.headers["Location"]  # one restart, at the end
        print("✓ Save and go back returns to the list; Check again keeps you in the wizard")

        # A refused save stays in wizard mode, with the reason.
        refused = client.post("/players/mpc-be/guide/save", data={
            "token": token, "action": "wizard", "wizard": "1",
            "port": "99999", "monitoring": "on",
        })
        text = refused.get_data(as_text=True)
        assert refused.status_code == 400 and "Not saved." in text
        assert "Back to your players" in text and "Save and go back" in text
        print("✓ A refused save explains itself and stays in the wizard")

        # Once everything checks out, the row says Ready.
        fake_be.running, fake_be.reachable = True, True
        page = client.get("/first-run/players").get_data(as_text=True)
        assert "Ready" in page and "Needs setup" not in page
        assert "Everything StreamGaffer can check is fine." in page
        print("✓ A player whose checks all pass is shown as Ready")

        # A server that already has an address is listed as a row, not a link.
        manager.profile["media"]["playback"]["jellyfin_host"] = "localhost:8096"
        page = client.get("/first-run/players").get_data(as_text=True)
        assert "Jellyfin" in page.split("Media servers")[0]  # in the player rows
        print("✓ A server that has been given an address is listed with the players")
    finally:
        for name, value in original.items():
            setattr(routes, name, value)

# The wizard's finish screen points at the list; the old before-finish links
# (which could be overwritten by the wizard's own form) are gone.
template = Path("app/api/templates/first_run.html").read_text(encoding="utf-8")
assert "home.first_run_players_route" in template
assert "Set up your players" in template
assert "They open in a new tab" not in template
assert "When you press Finish, StreamGaffer walks you" in template
print("✓ The finish screen offers 'Set up your players'; no half-way links that the finish could overwrite")

# The desktop apps of Jellyfin and Emby are set up through the server's guide:
# they must get the "found on this PC" notice and the setup link too (test PC,
# 8 October 2026: Emby Theater found, no banner).
links = routes._guided_player_links([
    {"id": "emby-theater", "name": "Emby Theater", "installed": True},
    {"id": "jellyfin-media-player", "name": "Jellyfin Media Player", "installed": True},
    {"id": "plex", "name": "Plex", "installed": True},
    {"id": "emby", "name": "Emby", "installed": True},
    {"id": "vlc", "name": "VLC", "installed": False},
])
assert links == [
    {"id": "emby", "name": "Emby Theater"},
    {"id": "jellyfin", "name": "Jellyfin Media Player"},
    {"id": "plex", "name": "Plex"},
], links
print("✓ The Emby and Jellyfin desktop apps are offered their server's setup guide")
print()
print("✓ Wizard player setup test passed")
