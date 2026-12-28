import html
import copy
import tempfile
from pathlib import Path

from app.api import routes
from app.api.server import OrionAPIServer
from app.mpc_be_controller import MpcBeConfigurationError, MpcBeController
from app.player_detection import PlayerDetector, PlayerLocationStore
from app.player_guides import GUIDES
from app.player_guide_checks import run_checks
from app.secure_settings import SecureSettingsError, SecureSettingsStore
from app.setup_profile import SetupProfileError


print("=" * 60)
print("PLAYER SETUP PAGE: SAVE FROM THE GUIDE TEST")
print("=" * 60)
print()

# Every guide declares what can be changed on its page, and each tickable
# step has a stable name to remember it by.
for identifier, guide in GUIDES.items():
    names = {field.name for field in guide.fields}
    # A box must never share a name with the page's own fields (found with Plex).
    assert not names & {"token", "action", "ticks"}, identifier
    assert "monitoring" in names
    assert names == {
        "vlc": {"address", "password", "monitoring"},
        "jellyfin": {
            "address", "api_key", "browser_name", "monitoring", "passthrough",
        },
        "emby": {
            "address", "api_key", "browser_name", "monitoring", "display_control",
        },
        "plex": {"address", "plex_token", "browser_name", "monitoring"},
        "kodi": {"address", "username", "password", "monitoring"},
        "mpv": {"pipe", "monitoring"},
        "stremio": {"external_player", "monitoring"},
        "nuvio": {"manifest", "monitoring", "keepalive"},
        "potplayer": {"monitoring", "display", "passthrough"},
    }.get(identifier, {"port", "display", "passthrough", "monitoring"})
    keys = [step.key for step in guide.in_player]
    assert all(keys) and len(keys) == len(set(keys))
    assert [step.title for step in guide.also] == (
        [] if identifier in (
            "vlc", "jellyfin", "kodi", "potplayer", "stremio", "nuvio"
        )
        else (
            ["If you use pass-through, set Windows spatial audio to Guided"]
            if identifier in ("emby", "plex")
            else [f"If Stremio should open its films in {guide.name}"]
        )
    )
print("✓ Each guide lists its StreamGaffer settings and gives every step a "
      "stable name")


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
                    "mpc_be_audio_passthrough": True,
                    "mpc_hc_port": 24680,
                    "mpc_hc_display_refresh_managed": False,
                    "mpc_hc_audio_passthrough": False,
                },
                "audio": {},
                "display": {},
            },
            "services": [],
            "providers": ["Nuvio"],
            "provider_failover": {
                "enabled": False, "preferred": "", "backup": "",
            },
        }
        self.saves = 0

    def snapshot(self):
        return copy.deepcopy(self.profile)

    def save(self, profile, mark_complete=True):
        # The real manager refuses a bad port; so does this one.
        try:
            MpcBeController.validate_port(
                profile["media"]["playback"]["mpc_be_port"]
            )
        except MpcBeConfigurationError as error:
            raise SetupProfileError(str(error), section="Player connection settings")
        self.saves += 1
        self.profile = copy.deepcopy(profile)

    def completed(self):
        return True


class FakeServiceStatus:
    def reload(self):
        pass


class FakeSecrets:
    def __init__(self):
        self.values = {}
        self.broken = False

    def configured(self, key):
        return key in self.values

    def set(self, key, value):
        if self.broken:
            raise SecureSettingsError("The VLC password could not be saved.")
        self.values[key] = value


original = {
    name: getattr(routes, name)
    for name in (
        "player_detector", "setup_profile_manager", "service_status",
        "secure_settings_store", "jellyfin_controller", "emby_controller",
        "plex_controller", "kodi_controller", "mpv_controller",
        "potplayer_controller", "stremio_controller", "nuvio_controller",
        "mpc_hc_controller", "mpc_be_controller",
        "_nuvio_bridge_readiness",
    )
}

with tempfile.TemporaryDirectory() as raw:
    root = Path(raw)
    program_files = root / "Program Files"
    for folder, exe in (("MPC-BE", "mpc-be64.exe"), ("MPC-HC", "mpc-hc64.exe")):
        (program_files / folder).mkdir(parents=True)
        (program_files / folder / exe).write_bytes(b"x")
    store = PlayerLocationStore(root / "loc.json")
    routes.player_detector = PlayerDetector(
        store=store, environment={"ProgramFiles": str(program_files)},
        registry=False, which=lambda name: None, drives=[],
        version_reader=lambda path: "2.8.2.0" if "mpc-hc" in str(path).lower() else None,
    )
    manager = FakeProfileManager()
    routes.setup_profile_manager = manager
    routes.service_status = FakeServiceStatus()
    secrets = FakeSecrets()
    routes.secure_settings_store = secrets
    (program_files / "VideoLAN" / "VLC").mkdir(parents=True)
    (program_files / "VideoLAN" / "VLC" / "vlc.exe").write_bytes(b"x")
    manager.profile["media"]["playback"]["vlc_host"] = ""
    routes.player_detector = PlayerDetector(
        store=store, environment={"ProgramFiles": str(program_files)},
        registry=False, which=lambda name: None, drives=[],
        version_reader=lambda path: "2.8.2.0" if "mpc-hc" in str(path).lower() else None,
    )

    try:
        client = OrionAPIServer().app.test_client()
        token = routes.settings_management_token

        # The page opens with what is saved: port, switches and the tick.
        page = client.get("/players/mpc-be/guide").get_data(as_text=True)
        assert "StreamGaffer's settings for MPC-BE" in page
        assert 'name="port"' in page and 'value="24685"' in page
        assert page.count("checked") >= 1
        assert 'name="ticks"' in page
        assert 'value="turn-on-the-web-interface"' in page
        assert "Save and restart" in page and "Check again" in page
        # A restart that never completes is reported, not left on "Restarting".
        assert "has not come back after two minutes" in page
        # The buttons are named "action", so form.action would be the button, not the
        # address: the page must read the attribute (found live, 7 Oct 2026).
        assert 'form.getAttribute("action")' in page and "fetch(form.action" not in page
        # After a restart the page reloads with a fresh address (a #-only change would not).
        assert '"?back=" + Date.now()' in page
        assert "Settings inside MPC-BE" in page
        # The main tick says what it does; the two ownership boxes sit under
        # a folded "Advanced" heading, open only when one of them is ticked.
        assert "Let StreamGaffer look after MPC-BE playback" in page
        assert "Advanced: most people leave these off" in page
        assert '<details class="advanced" open>' in page  # pass-through is on
        hc_page = client.get("/players/mpc-hc/guide").get_data(as_text=True)
        assert '<details class="advanced" >' in hc_page   # both off: folded
        assert "My receiver decodes Dolby and DTS itself" in hc_page
        print("✓ The page shows the saved settings and the checklist, with Save and "
              "restart and Check again")

        # Saving changes the same saved profile Setup uses.
        form = {
            "token": token, "action": "save",
            "port": "24700", "display": "on", "monitoring": "on",
            "ticks": ["use-the-same-port", "not-a-real-step"],
        }
        response = client.post("/players/mpc-be/guide/save", data=form)
        assert response.status_code == 302
        assert "saved=1" in response.headers["Location"]
        assert "restart=1" in response.headers["Location"]
        playback = manager.profile["media"]["playback"]
        assert playback["mpc_be_port"] == "24700"
        assert playback["mpc_be_display_refresh_managed"] is True
        assert playback["mpc_be_audio_passthrough"] is False  # unticked
        assert "MPC-BE" in manager.profile["providers"]
        assert "Nuvio" in manager.profile["providers"]  # others untouched
        assert playback["mpc_hc_port"] == 24680  # the other player untouched
        assert store.ticks("mpc-be") == ["use-the-same-port"]  # unknown step dropped
        print("✓ Save writes the player's settings into the saved profile and "
              "leaves everything else alone")

        # The ticks and the typed port are there when the page is opened again.
        page = client.get(response.headers["Location"]).get_data(as_text=True)
        assert 'value="24700"' in page
        assert "Saved." in page and "uses" in page  # and a restart is offered
        assert 'value="use-the-same-port"\n                                    checked' in page
        print("✓ Saved values and ticks come back, and a restart is offered after "
              "a change")

        # Saving the same thing again changes nothing, so no restart is needed.
        again = client.post("/players/mpc-be/guide/save", data={
            **form, "action": "restart",
        })
        body = again.get_json()
        assert again.status_code == 200 and body == {
            "ok": True, "restart_needed": False,
        }
        print("✓ Saving with nothing new says no restart is needed")

        # Unticking monitoring removes the player from Playback monitoring.
        client.post("/players/mpc-be/guide/save", data={
            "token": token, "action": "save", "port": "24700",
        })
        assert "MPC-BE" not in manager.profile["providers"]
        assert manager.profile["media"]["playback"]["mpc_be_display_refresh_managed"] is False
        print("✓ Unticking 'StreamGaffer watches it' takes it off Playback monitoring")

        # A bad or empty port is refused, nothing is saved, and what was typed
        # is shown again with the reason.
        saves = manager.saves
        for bad in ("abc", "70000", ""):
            refused = client.post("/players/mpc-be/guide/save", data={
                "token": token, "action": "save", "port": bad,
                "display": "on", "ticks": "use-the-same-port",
            })
            text = refused.get_data(as_text=True)
            assert refused.status_code == 400
            assert "Not saved." in text
            assert (f'value="{bad}"' in text) or bad == ""
        assert manager.saves == saves
        assert manager.profile["media"]["playback"]["mpc_be_port"] == "24700"
        json_refusal = client.post("/players/mpc-be/guide/save", data={
            "token": token, "action": "restart", "port": "abc",
        })
        assert json_refusal.status_code == 400
        assert json_refusal.get_json()["ok"] is False
        assert "whole number" in json_refusal.get_json()["error"]
        print("✓ A bad port is refused with the reason and nothing is saved; what "
              "was typed stays on the page")

        # Needs the protected token, and only for a player that has a guide.
        assert client.post("/players/mpc-be/guide/save",
                           data={"port": "24700"}).status_code == 403
        assert client.post("/players/nothing-here/guide/save",
                           data={"token": token}).status_code == 404
        print("✓ Saving needs the protected token, and only players with a guide")

        # MPC-HC has its own settings and its own saved ticks.
        client.post("/players/mpc-hc/guide/save", data={
            "token": token, "action": "save", "port": "24690",
            "passthrough": "on", "monitoring": "on", "ticks": "check-the-version",
        })
        playback = manager.profile["media"]["playback"]
        assert playback["mpc_hc_port"] == "24690"
        assert playback["mpc_hc_audio_passthrough"] is True
        assert "MPC-HC" in manager.profile["providers"]
        assert store.ticks("mpc-hc") == ["check-the-version"]
        assert store.ticks("mpc-be") == []  # its last save ticked nothing
        print("✓ MPC-HC saves its own settings and ticks, separately from MPC-BE")

        # ---- VLC: an address, a password kept in the encrypted store, and the
        # monitoring tick.
        page = client.get("/players/vlc/guide").get_data(as_text=True)
        assert "Set up VLC" in page and 'name="address"' in page
        assert 'type="password"' in page and "Type the password" in page
        assert 'value="turn-on-the-web-interface"' in page

        # An empty address is refused; so is a refused password store, and a
        # password is never put in the saved profile.
        refused = client.post("/players/vlc/guide/save", data={
            "token": token, "action": "save", "address": "",
            "password": "hunter2",
        })
        assert refused.status_code == 400 and "Not saved." in refused.get_data(as_text=True)
        assert "hunter2" not in refused.get_data(as_text=True)
        assert secrets.values == {}
        secrets.broken = True
        refused = client.post("/players/vlc/guide/save", data={
            "token": token, "action": "save", "address": "localhost:8080",
            "password": "hunter2",
        })
        assert refused.status_code == 400
        assert "hunter2" not in refused.get_data(as_text=True)
        secrets.broken = False

        client.post("/players/vlc/guide/save", data={
            "token": token, "action": "save", "address": "localhost:8080",
            "password": "hunter2", "monitoring": "on",
            "ticks": ["show-all-settings", "close-vlc-and-open-it-again"],
        })
        assert manager.profile["media"]["playback"]["vlc_host"] == "localhost:8080"
        assert "VLC" in manager.profile["providers"]
        assert secrets.values == {SecureSettingsStore.VLC_PASSWORD: "hunter2"}
        assert "hunter2" not in str(manager.profile)
        assert store.ticks("vlc") == ["show-all-settings", "close-vlc-and-open-it-again"]
        page = client.get("/players/vlc/guide").get_data(as_text=True)
        assert 'value="localhost:8080"' in page
        assert "The password is saved" in page and "hunter2" not in page

        # Leaving the password empty keeps the saved one.
        client.post("/players/vlc/guide/save", data={
            "token": token, "action": "save", "address": "localhost:8080",
            "password": "", "monitoring": "on",
        })
        assert secrets.values == {SecureSettingsStore.VLC_PASSWORD: "hunter2"}
        print("✓ VLC's page saves its address, password (encrypted store only, "
              "never shown or put in the profile) and monitoring tick")
        # "Tick it for me" must work for every guide, not just the MPC players
        # (it crashed for the others: found 7 Oct 2026).
        providers_before = list(manager.profile["providers"])
        for guide_id, provider_name in (
            ("vlc", "VLC"), ("mpc-be", "MPC-BE"),
            ("jellyfin", "Jellyfin"), ("emby", "Emby"), ("plex", "Plex"),
            ("kodi", "Kodi"),
        ):
            manager.profile["providers"] = [
                name for name in manager.profile["providers"] if name != provider_name
            ]
            tick = client.post(f"/players/{guide_id}/guide/monitoring", data={"token": token})
            assert tick.status_code == 302, (guide_id, tick.status_code)
            assert provider_name in manager.profile["providers"], guide_id
        manager.profile["providers"] = providers_before
        print("✓ 'Tick it for me' works on every setup page")

        # The button on the page is part of the main form, so what was typed
        # is saved with it (Richard retyped everything after pressing it on
        # the Plex page, 8 Oct 2026).
        page = client.get("/players/vlc/guide").get_data(as_text=True)
        assert 'name="action" value="tick"' in page or "Tick it for me" not in page
        manager.profile["providers"] = [
            name for name in manager.profile["providers"] if name != "VLC"
        ]
        typed = client.post("/players/vlc/guide/save", data={
            "token": token, "action": "tick", "address": "localhost:8085",
            "password": "typedpass",
        })
        assert typed.status_code == 302 and "ticked=1" in typed.headers["Location"]
        assert typed.headers["Location"].endswith("#checks")
        assert manager.profile["media"]["playback"]["vlc_host"] == "localhost:8085"
        assert "VLC" in manager.profile["providers"]
        assert secrets.values[SecureSettingsStore.VLC_PASSWORD] == "typedpass"
        manager.profile["providers"] = providers_before
        client.post("/players/vlc/guide/save", data={
            "token": token, "action": "save", "address": "localhost:8080",
            "password": "hunter2", "monitoring": "on",
        })
        print("✓ Pressing 'Tick it for me' saves what was typed on the page as well")
        # When Windows opens .m3u with another program, the check says so in
        # plain words and ends with a link that opens Windows' Default apps.
        original_m3u = routes.m3u_default_application
        before_external = manager.profile["media"]["playback"].get("stremio_external_player")
        routes.m3u_default_application = lambda: "Applications\\mpv.exe"
        manager.profile["media"]["playback"]["stremio_external_player"] = "vlc"
        try:
            page = html.unescape(client.get("/players/vlc/guide").get_data(as_text=True))
        finally:
            routes.m3u_default_application = original_m3u
            manager.profile["media"]["playback"]["stremio_external_player"] = before_external
        assert "Stremio's external player is VLC, but Windows opens .m3u files with another application." in page
        assert '<a href="ms-settings:defaultapps">here</a>' in page
        assert "Applications\\mpv.exe" not in page.split("Check it works")[1]
        print("✓ A wrong .m3u default says so plainly and links to Windows' Default apps")
        # ---- Jellyfin (a server): address, API key, optional browser name, tick.
        class FakeJellyfin:
            def __init__(self):
                self.reachable = False
                self.playing = None
                self.kind = "Jellyfin"
                self.problem = None

            def is_reachable(self):
                return self.reachable

            def now_playing(self):
                return self.playing

            def identify_server(self):
                return {"kind": self.kind, "name": "x"}

            def port_problem(self):
                return self.problem

        fake_jf = FakeJellyfin()
        routes.jellyfin_controller = fake_jf
        manager.profile["media"]["playback"]["jellyfin_host"] = ""
        manager.profile["media"]["playback"]["jellyfin_device_name"] = ""
        manager.profile["media"]["playback"]["jellyfin_audio_passthrough"] = False

        page = client.get("/players/jellyfin/guide").get_data(as_text=True)
        assert "Set up Jellyfin" in page and 'name="address"' in page
        assert "Type the API key" in page and 'name="browser_name"' in page
        assert "Open the Jellyfin dashboard" in page
        assert "Make an API key" in page
        assert "has not been installed" not in page
        assert "is installed" not in page  # a server has no install check

        # A mistyped key is refused up front: nothing else is half-saved, and
        # the typed address stays on the page.
        saves_before = manager.saves
        bad_key = client.post("/players/jellyfin/guide/save", data={
            "token": token, "action": "save", "address": "localhost:8096",
            "api_key": "not-a-real-key", "monitoring": "on",
        })
        assert bad_key.status_code == 400
        assert "Enter a valid 32-character Jellyfin API key." in bad_key.get_data(as_text=True)
        assert 'value="localhost:8096"' in bad_key.get_data(as_text=True)
        assert manager.saves == saves_before
        assert manager.profile["media"]["playback"]["jellyfin_host"] == ""
        assert "Jellyfin" not in manager.profile["providers"]
        # Reloading the refused page (a GET at the save address) goes back to the guide.
        assert client.get("/players/jellyfin/guide/save").status_code == 302

        # An empty address is refused; the browser name may be empty.
        refused = client.post("/players/jellyfin/guide/save", data={
            "token": token, "action": "save", "address": "", "api_key": "k1",
        })
        assert refused.status_code == 400
        assert secrets.values.get(SecureSettingsStore.JELLYFIN_API_KEY) is None

        client.post("/players/jellyfin/guide/save", data={
            "token": token, "action": "save", "address": "localhost:8096",
            "api_key": "0123456789abcdef0123456789abcdef", "browser_name": "", "monitoring": "on",
            "passthrough": "on",
        })
        playback = manager.profile["media"]["playback"]
        assert playback["jellyfin_host"] == "localhost:8096"
        assert playback["jellyfin_device_name"] == ""
        assert playback["jellyfin_audio_passthrough"] is True
        assert "Jellyfin" in manager.profile["providers"]
        assert secrets.values[SecureSettingsStore.JELLYFIN_API_KEY] == "0123456789abcdef0123456789abcdef"
        assert "0123456789abcdef0123456789abcdef" not in str(manager.profile)
        page = client.get("/players/jellyfin/guide").get_data(as_text=True)
        assert "The API key is saved" in page and "0123456789abcdef0123456789abcdef" not in page
        assert '<details class="advanced" open>' in page  # pass-through is on

        # A browser name is saved, and cleared again when emptied.
        client.post("/players/jellyfin/guide/save", data={
            "token": token, "action": "save", "address": "localhost:8096",
            "browser_name": "Chrome", "monitoring": "on",
        })
        assert manager.profile["media"]["playback"]["jellyfin_device_name"] == "Chrome"
        assert secrets.values[SecureSettingsStore.JELLYFIN_API_KEY] == "0123456789abcdef0123456789abcdef"  # kept
        client.post("/players/jellyfin/guide/save", data={
            "token": token, "action": "save", "address": "localhost:8096",
            "browser_name": "", "monitoring": "on",
        })
        assert manager.profile["media"]["playback"]["jellyfin_device_name"] == ""

        # The checks, shown on the page.
        fake_jf.reachable, fake_jf.playing = True, None
        page = client.get("/players/jellyfin/guide").get_data(as_text=True)
        assert "StreamGaffer reaches Jellyfin and the API key works" in page
        assert "Nothing from Jellyfin is playing on this PC" in page
        fake_jf.playing = {"Id": 1}
        page = client.get("/players/jellyfin/guide").get_data(as_text=True)
        assert "StreamGaffer can see what Jellyfin is playing here." in page
        fake_jf.kind = "Emby"
        page = client.get("/players/jellyfin/guide").get_data(as_text=True)
        assert "answers as Emby, not Jellyfin" in page
        fake_jf.kind, fake_jf.reachable = "Jellyfin", False
        page = client.get("/players/jellyfin/guide").get_data(as_text=True)
        assert "Nothing useful answered at localhost:8096" in page
        print("✓ Jellyfin's page saves its address, key (encrypted store only), "
              "browser name and tick, and its checks say what they find")
        # ---- Emby: like Jellyfin, plus a "who switches the refresh rate" choice.
        fake_emby = FakeJellyfin()
        fake_emby.kind = "Emby"
        routes.emby_controller = fake_emby
        manager.profile["media"]["playback"]["emby_host"] = ""
        manager.profile["media"]["playback"]["emby_device_name"] = ""
        manager.profile["media"]["playback"]["emby_display_control"] = "streamgaffer"
        EMBY_KEY = "fedcba9876543210fedcba9876543210"

        page = client.get("/players/emby/guide").get_data(as_text=True)
        assert "Set up Emby" in page and "Emby API key" in page
        assert "Emby desktop app: who switches the screen" in page
        assert "Docker" in page and "Display Control" in page
        assert "If you use pass-through, set Windows spatial audio to Guided" in page
        # The choice defaults to StreamGaffer, so Advanced stays folded.
        assert '<details class="advanced" >' in page
        assert '<option value="streamgaffer" selected>' in page

        client.post("/players/emby/guide/save", data={
            "token": token, "action": "save", "address": "192.168.1.50:8096",
            "api_key": EMBY_KEY, "browser_name": "Chrome", "monitoring": "on",
            "display_control": "emby",
        })
        playback = manager.profile["media"]["playback"]
        assert playback["emby_host"] == "192.168.1.50:8096"
        assert playback["emby_device_name"] == "Chrome"
        assert playback["emby_display_control"] == "emby"
        assert "Emby" in manager.profile["providers"]
        assert secrets.values[SecureSettingsStore.EMBY_API_KEY] == EMBY_KEY
        page = client.get("/players/emby/guide").get_data(as_text=True)
        assert '<option value="emby" selected>' in page
        assert '<details class="advanced" open>' in page  # not the default now
        assert EMBY_KEY not in page and "The API key is saved" in page

        # A choice that is not on offer is refused, and nothing changes.
        saves_before = manager.saves
        bad = client.post("/players/emby/guide/save", data={
            "token": token, "action": "save", "address": "192.168.1.50:8096",
            "display_control": "something-else", "monitoring": "on",
        })
        assert bad.status_code == 400 and "Choose one of the options" in bad.get_data(as_text=True)
        assert manager.saves == saves_before

        # The checks: an Emby answering as Jellyfin is called out.
        fake_emby.reachable = True
        fake_emby.kind = "Jellyfin"
        page = client.get("/players/emby/guide").get_data(as_text=True)
        assert "answers as Jellyfin, not Emby" in page
        fake_emby.kind = "Emby"
        page = client.get("/players/emby/guide").get_data(as_text=True)
        assert "Emby answered at 192.168.1.50:8096 and accepted the API key." in page
        print("✓ Emby's page saves its address, key, player name, tick and refresh-rate "
              "choice, refuses an unknown choice, and calls out a swapped address")

        # ---- Plex: a token (not an API key), no display or pass-through ticks.
        fake_plex = FakeJellyfin()
        routes.plex_controller = fake_plex
        manager.profile["media"]["playback"]["plex_host"] = ""
        manager.profile["media"]["playback"]["plex_device_name"] = ""
        PLEX_TOKEN = "AbCdEf0123456789xyz"

        page = client.get("/players/plex/guide").get_data(as_text=True)
        assert "Set up Plex" in page and "Plex token" in page
        assert "Type the token" in page and 'name="browser_name"' in page
        assert 'name="plex_token"' in page
        assert "X-Plex-Token" in page and "Advanced: most people" not in page
        assert "less testing" in page  # said plainly, not hidden

        # A token of the wrong shape is refused before anything is saved.
        saves_before = manager.saves
        bad = client.post("/players/plex/guide/save", data={
            "token": token, "action": "save", "address": "localhost:32400",
            "plex_token": "no", "monitoring": "on",
        })
        assert bad.status_code == 400
        assert "Enter a valid Plex authentication token." in bad.get_data(as_text=True)
        assert manager.saves == saves_before

        client.post("/players/plex/guide/save", data={
            "token": token, "action": "save", "address": "192.168.1.50:32400",
            "plex_token": PLEX_TOKEN, "browser_name": "Chrome", "monitoring": "on",
        })
        playback = manager.profile["media"]["playback"]
        assert playback["plex_host"] == "192.168.1.50:32400"
        assert playback["plex_device_name"] == "Chrome"
        assert "Plex" in manager.profile["providers"]
        assert secrets.values[SecureSettingsStore.PLEX_TOKEN] == PLEX_TOKEN
        assert PLEX_TOKEN not in str(manager.profile)
        page = client.get("/players/plex/guide").get_data(as_text=True)
        assert "The token is saved" in page and PLEX_TOKEN not in page

        fake_plex.reachable, fake_plex.playing = True, None
        page = client.get("/players/plex/guide").get_data(as_text=True)
        assert "StreamGaffer reaches Plex and the token works" in page
        assert "Nothing from Plex is playing on this PC" in page
        fake_plex.reachable = False
        page = client.get("/players/plex/guide").get_data(as_text=True)
        assert "that the token is the right one" in page
        print("✓ Plex's page saves its address, token (encrypted store only, under its own "
              "box name), player name and tick, and its checks say 'token'")

        # ---- Kodi: optional username and password, a single-user player.
        fake_kodi = FakeJellyfin()
        routes.kodi_controller = fake_kodi
        manager.profile["media"]["playback"]["kodi_host"] = ""
        manager.profile["media"]["playback"]["kodi_username"] = ""

        page = client.get("/players/kodi/guide").get_data(as_text=True)
        assert "Set up Kodi" in page and 'name="username"' in page
        assert "found on this PC" not in page  # a server page says nothing about an app on this PC
        assert "Type the password" in page and "Advanced: most people" not in page
        assert "Allow remote control via HTTP" in page
        assert "single-user player" in page

        # No password and no username is allowed (authentication off).
        client.post("/players/kodi/guide/save", data={
            "token": token, "action": "save", "address": "localhost:8080",
            "monitoring": "on",
        })
        playback = manager.profile["media"]["playback"]
        assert playback["kodi_host"] == "localhost:8080"
        assert playback["kodi_username"] == ""
        assert "Kodi" in manager.profile["providers"]
        assert secrets.values.get(SecureSettingsStore.KODI_PASSWORD) is None
        # ...and with no password saved the check is advice, and Kodi is still tried.
        fake_kodi.reachable, fake_kodi.playing = True, None
        page = client.get("/players/kodi/guide").get_data(as_text=True)
        assert "That is fine if Kodi" in page and "authentication is off" in page
        assert "StreamGaffer reaches Kodi" in page and "Kodi and the password works" not in page
        assert "Nothing is playing in Kodi right now" in page
        assert "on this PC" not in page.split("Check it works")[1].split("Good to know")[0]
        fake_kodi.reachable = False
        page = client.get("/players/kodi/guide").get_data(as_text=True)
        assert "Check that Kodi is running and that the address is right." in page
        fake_kodi.reachable = True
        fake_kodi.playing = {"x": 1}
        page = client.get("/players/kodi/guide").get_data(as_text=True)
        assert "StreamGaffer can see what Kodi is playing." in page

        # A username and password are saved when given; the password stays private.
        client.post("/players/kodi/guide/save", data={
            "token": token, "action": "save", "address": "192.168.1.60:8080",
            "username": "kodi", "password": "p@ss word 1", "monitoring": "on",
        })
        assert manager.profile["media"]["playback"]["kodi_username"] == "kodi"
        assert secrets.values[SecureSettingsStore.KODI_PASSWORD] == "p@ss word 1"
        assert "p@ss word 1" not in str(manager.profile)
        page = client.get("/players/kodi/guide").get_data(as_text=True)
        assert "The password is saved" in page and "p@ss word 1" not in page
        # Empty keeps it.
        client.post("/players/kodi/guide/save", data={
            "token": token, "action": "save", "address": "192.168.1.60:8080",
            "username": "kodi", "monitoring": "on",
        })
        assert secrets.values[SecureSettingsStore.KODI_PASSWORD] == "p@ss word 1"
        print("✓ Kodi's page saves its address, optional username and password "
              "(encrypted store only) and tick, and its checks fit a single-user player")

        # ---- mpv: a pipe name that may be left empty, and no port or web page.
        class FakePipePlayer:
            def __init__(self):
                self.reachable = False
                self.status_message = ""

            def is_reachable(self):
                return self.reachable

            def status(self):
                return {"message": self.status_message}

        fake_mpv = FakePipePlayer()
        routes.mpv_controller = fake_mpv
        (program_files / "mpv").mkdir(parents=True, exist_ok=True)
        (program_files / "mpv" / "mpv.exe").write_bytes(b"x")
        routes.player_detector = PlayerDetector(
            store=store, environment={"ProgramFiles": str(program_files)},
            registry=False, which=lambda name: None, drives=[],
            version_reader=lambda path: "2.8.2.0" if "mpc-hc" in str(path).lower() else None,
        )
        manager.profile["media"]["playback"]["mpv_ipc"] = ""
        manager.profile["media"]["playback"]["stremio_external_player"] = "mpv"

        page = client.get("/players/mpv/guide").get_data(as_text=True)
        assert "Set up mpv" in page and 'name="pipe"' in page
        assert "input-ipc-server" in page and "Advanced: most people" not in page
        assert "mpv is installed" in page
        assert "mpv is found on this PC." in page and "was not found on this PC" not in page  # says what was really found
        pot_page = client.get("/players/potplayer/guide").get_data(as_text=True)
        assert "PotPlayer was not found on this PC" in pot_page  # nothing of it here yet
        # no port and no web page for mpv
        assert "The port is free" not in page and "web interface" not in page.split("Check it works")[1].split("Good to know")[0]
        assert "StreamGaffer can reach mpv" in page
        assert "If Stremio should open its films in mpv" in page

        client.post("/players/mpv/guide/save", data={
            "token": token, "action": "save", "pipe": "", "monitoring": "on",
        })
        assert manager.profile["media"]["playback"]["mpv_ipc"] == ""
        assert "mpv" in manager.profile["providers"]
        client.post("/players/mpv/guide/save", data={
            "token": token, "action": "save", "pipe": "\\\\.\\pipe\\mpv2", "monitoring": "on",
        })
        assert manager.profile["media"]["playback"]["mpv_ipc"] == "\\\\.\\pipe\\mpv2"
        fake_mpv.reachable = True
        page = client.get("/players/mpv/guide").get_data(as_text=True)
        assert "mpv answers on" in page
        print("✓ mpv's page saves its pipe (or leaves it empty) and tick, and its checks have no port or web page")

        # ---- PotPlayer: nothing to type, a strict version, two folded boxes.
        fake_pot = FakePipePlayer()
        routes.potplayer_controller = fake_pot
        (program_files / "Daum" / "PotPlayer").mkdir(parents=True, exist_ok=True)
        (program_files / "Daum" / "PotPlayer" / "PotPlayerMini64.exe").write_bytes(b"x")
        manager.profile["media"]["playback"]["potplayer_display_refresh_managed"] = False
        manager.profile["media"]["playback"]["potplayer_audio_passthrough"] = False
        pot_row_visible = any(
            row["id"] == "potplayer" and row["installed"]
            for row in routes._detected_players(fresh=True)
        )
        if pot_row_visible:
            page = client.get("/players/potplayer/guide").get_data(as_text=True)
            assert "Set up PotPlayer" in page and "26.08.19" in page
            assert "Advanced: most people leave these off" in page
            assert "or newer is needed" not in page  # the version must match exactly
            fake_pot.status_message = "PotPlayer 26.1 is not the tested build."
            page = client.get("/players/potplayer/guide").get_data(as_text=True)
            assert "PotPlayer 26.1 is not the tested build." in page
            assert "the only PotPlayer window open" in page
            fake_pot.reachable = True
            page = client.get("/players/potplayer/guide").get_data(as_text=True)
            assert "StreamGaffer can read the PotPlayer window." in page
        client.post("/players/potplayer/guide/save", data={
            "token": token, "action": "save", "monitoring": "on", "passthrough": "on",
        })
        assert manager.profile["media"]["playback"]["potplayer_audio_passthrough"] is True
        assert manager.profile["media"]["playback"]["potplayer_display_refresh_managed"] is False
        assert "PotPlayer" in manager.profile["providers"]
        print("✓ PotPlayer's page has nothing to type, saves its tick and two advanced boxes, and says the exact version")

        # ---- Stremio: the player it opens its films in, and the tick that
        # follows that choice (Stremio itself is never ticked).
        class FakeStremio:
            def __init__(self):
                self.state, self.message = "stopped", ""

            def status(self):
                return {"state": self.state, "message": self.message}

        fake_stremio = FakeStremio()
        routes.stremio_controller = fake_stremio
        (program_files / "Stremio").mkdir(parents=True, exist_ok=True)
        manager.profile["media"]["playback"]["stremio_external_player"] = "mpv"
        manager.profile["providers"] = []

        page = html.unescape(client.get("/players/stremio/guide").get_data(as_text=True))
        assert "Set up Stremio" in page and 'name="external_player"' in page
        assert "The player Stremio opens its films in" in page
        assert '<option value="mpc-be">MPC-BE</option>' in page or "MPC-BE</option>" in page
        assert "Turn on Stremio's External Player" in page
        assert "Advanced: most people" not in page

        client.post("/players/stremio/guide/save", data={
            "token": token, "action": "save", "external_player": "mpc-be",
            "monitoring": "on",
        })
        assert manager.profile["media"]["playback"]["stremio_external_player"] == "mpc-be"
        assert "MPC-BE" in manager.profile["providers"]
        assert "mpv" not in manager.profile["providers"]
        page = html.unescape(client.get("/players/stremio/guide").get_data(as_text=True))
        assert '<option value="mpc-be" selected>' in page

        # An unknown player is refused and nothing changes.
        saves_before = manager.saves
        bad = client.post("/players/stremio/guide/save", data={
            "token": token, "action": "save", "external_player": "winamp", "monitoring": "on",
        })
        assert bad.status_code == 400 and "Choose one of the options" in bad.get_data(as_text=True)
        assert manager.saves == saves_before
        # VLC is a real choice: saving it ticks VLC under Playback monitoring.
        manager.profile["providers"] = []
        client.post("/players/stremio/guide/save", data={
            "token": token, "action": "save", "external_player": "vlc", "monitoring": "on",
        })
        assert manager.profile["media"]["playback"]["stremio_external_player"] == "vlc"
        assert manager.profile["providers"] == ["VLC"]
        page = html.unescape(client.get("/players/stremio/guide").get_data(as_text=True))
        assert '<option value="vlc" selected>' in page
        # Choosing another player and ticking follows the choice.
        client.post("/players/stremio/guide/save", data={
            "token": token, "action": "save", "external_player": "mpv", "monitoring": "on",
        })
        assert "mpv" in manager.profile["providers"]

        # "Tick it for me" ticks the chosen player, not "Stremio".
        manager.profile["providers"] = []
        manager.profile["media"]["playback"]["stremio_external_player"] = "mpc-hc"
        tick = client.post("/players/stremio/guide/monitoring", data={"token": token})
        assert tick.status_code == 302
        assert manager.profile["providers"] == ["MPC-HC"]

        # Checks: Stremio's own state and the chosen player.
        fake_stremio.state, fake_stremio.message = "restart_required", "Turn on External Player in Stremio."
        page = html.unescape(client.get("/players/stremio/guide").get_data(as_text=True))
        assert "StreamGaffer is detecting Stremio's playback" in page
        assert "Turn on External Player in Stremio." in page
        fake_stremio.state, fake_stremio.message = "ready", "Stremio is open and detected."
        page = html.unescape(client.get("/players/stremio/guide").get_data(as_text=True))
        assert "Stremio is open and detected." in page
        print("✓ Stremio's page saves the player it uses, ticks that player (not Stremio), "
              "refuses an unknown one, and shows what Stremio's own check says")

        # ---- Nuvio: the address to copy, the tick, and the chain of checks.
        class FakeNuvio:
            def __init__(self):
                self.version, self.capture, self.confirmed = "1.1.27", False, True

            def status(self):
                return {
                    "installed": True, "version": self.version,
                    "playback_capture_active": self.capture,
                    "telemetry_confirmed": self.confirmed,
                }

        fake_nuvio = FakeNuvio()
        routes.nuvio_controller = fake_nuvio
        readiness = {
            "service_configured": True, "linked": False, "nuvio_installed": True,
            "nuvio_supported": True, "provider_enabled": False,
            "manifest_available": False, "manifest_url": "", "template_version": "",
        }
        routes._nuvio_bridge_readiness = lambda status=None: dict(readiness)
        manager.profile["providers"] = []
        manager.profile["media"]["playback"]["nuvio_audio_keepalive_enabled"] = False

        page = html.unescape(client.get("/players/nuvio/guide").get_data(as_text=True))
        assert "Set up Nuvio" in page and "StreamGaffer's address for Nuvio" in page
        assert "Not available yet" in page  # nothing to copy until linked
        assert "Your AIOStreams configuration is linked" in page
        assert "Link existing configuration" in page
        assert "Try flicker-free Nuvio episode changes" in page

        readiness.update(linked=True, manifest_available=True,
                         manifest_url="http://127.0.0.1:8765/players/nuvio/bridge/manifest.json")
        page = html.unescape(client.get("/players/nuvio/guide").get_data(as_text=True))
        assert 'value="http://127.0.0.1:8765/players/nuvio/bridge/manifest.json"' in page
        assert "data-copy-from=" in page and "readonly" in page

        client.post("/players/nuvio/guide/save", data={
            "token": token, "action": "save", "monitoring": "on", "keepalive": "on",
        })
        assert "Nuvio" in manager.profile["providers"]
        assert manager.profile["media"]["playback"]["nuvio_audio_keepalive_enabled"] is True
        assert manager.profile["media"]["playback"].get("manifest") is None  # copy boxes save nothing
        # A version StreamGaffer has not seen report playback yet gets a
        # clear on-screen note - detection stays on, nothing is gated.
        readiness.update(provider_enabled=True, nuvio_supported=True)
        fake_nuvio.confirmed = False
        page = html.unescape(client.get("/players/nuvio/guide").get_data(as_text=True))
        assert "1.1.27" in page
        assert "has not seen playback signals" in page
        assert "Detection stays on" in page
        fake_nuvio.confirmed = True
        page = html.unescape(client.get("/players/nuvio/guide").get_data(as_text=True))
        assert "Playback detection for this Nuvio" in page
        print("✓ Nuvio's page offers the address to copy once linked, saves its tick and "
              "advanced box, and notes a Nuvio version not seen to work yet")

    finally:
        for name, value in original.items():
            setattr(routes, name, value)

# VLC's checks: address, password, reachability, and the Stremio hand-off line.
class VlcController:
    def __init__(self, reachable=False, problem=None):
        self._reachable, self._problem = reachable, problem

    def is_reachable(self):
        return self._reachable

    def port_problem(self):
        return self._problem


vlc_rows = [{"id": "vlc", "name": "VLC", "installed": True, "path": r"C:\VLC\vlc.exe"}]
bare = {"providers": [], "media": {"playback": {"vlc_host": ""}}}
checks = {c["label"]: c for c in run_checks("vlc", vlc_rows, bare, VlcController(), password_saved=False)}
assert checks["VLC's address is set"]["state"] == "todo"
assert checks["The password is saved"]["state"] == "todo"
assert checks["StreamGaffer is watching it"]["state"] == "todo"
assert "The port is free" not in checks  # only ever reported when a problem exists
assert checks["Stremio hands its films to it"]["state"] == "info"  # not VLC yet
assert checks["StreamGaffer can reach the web interface"]["state"] == "info"
ready = {"providers": ["VLC"], "media": {"playback": {"vlc_host": "localhost:8080"}}}
checks = {c["label"]: c for c in run_checks("vlc", vlc_rows, ready, VlcController(reachable=True), password_saved=True)}
assert all(
    c["state"] == "ok" for label, c in checks.items() if label != "Stremio hands its films to it"
), checks
assert "localhost:8080" in checks["StreamGaffer can reach the web interface"]["detail"]
blocked = {c["label"]: c for c in run_checks(
    "vlc", vlc_rows, ready, VlcController(problem={"message": "Windows has taken port 8080."}),
    password_saved=True)}
assert blocked["The port is free"]["state"] == "todo"
print("✓ VLC's checks cover the address, password, reachability and a blocked port, and a Stremio hand-off line")

# Setup and Settings reload (or ask) when a guide page saves.
templates = Path("app/api/templates")
for name in ("setup.html", "settings.html"):
    assert '{% include "_settings_sync.html" %}' in (templates / name).read_text(encoding="utf-8")
sync = (templates / "_settings_sync.html").read_text(encoding="utf-8")
assert 'BroadcastChannel("streamgaffer-settings")' in sync
guide_page = (templates / "player_guide.html").read_text(encoding="utf-8")
assert 'BroadcastChannel("streamgaffer-settings")' in guide_page
print("✓ Setup and Settings listen for a save made on a player's page")

print()
print("✓ Player setup page save test passed")
