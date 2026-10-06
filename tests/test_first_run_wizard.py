import copy
import re

from app.api import routes
from app.api.server import OrionAPIServer
from app.televisions.base import TelevisionPairingError


print("=" * 60)
print("FIRST-RUN WIZARD TEST")
print("=" * 60)
print()


BASE_PROFILE = {
    "version": 1,
    "media": {
        "display": {
            "name": "Primary display",
            "resolution": "1920x1080",
            "desktop_refresh_rate": 60,
            "hdr": False,
            "television_adapter": "none",
            "television_host": "",
            "monitor_id": "",
        },
        "display_profiles": [],
        "active_display_profile_id": "",
        "audio": {
            "receiver": "Not configured",
            "preferred_format": "Automatic",
            "receiver_adapter": "none",
            "receiver_host": "",
            "spatial_control": "guided",
            "receiver_control": "observe",
            "receiver_power_control": False,
            "receiver_input_control": False,
            "receiver_input": "",
            "receiver_unmute_control": False,
        },
        "playback": {
            "player": "Stremio",
            "restore_desktop_after_playback": True,
            "state_healing_enabled": False,
            "jellyfin_host": "",
            "jellyfin_device_name": "",
            "plex_host": "",
            "plex_device_name": "",
            "kodi_host": "",
            "kodi_username": "",
            "mpc_hc_port": 13579,
            "mpc_hc_display_refresh_managed": False,
            "mpc_hc_audio_passthrough": False,
            "mpc_be_port": 13579,
            "mpc_be_display_refresh_managed": False,
            "mpc_be_audio_passthrough": False,
            "potplayer_display_refresh_managed": False,
            "potplayer_audio_passthrough": False,
        },
    },
    "services": [],
    "providers": [],
    "provider_failover": {
        "enabled": False,
        "preferred": "",
        "backup": "",
    },
}

PLAYERS = [
    {
        "id": "stremio",
        "name": "Stremio",
        "profile_name": "Stremio",
        "provider": "AIOStreams",
        "launch_endpoint": "home.stremio_launch_route",
        "state": "stopped",
        "installed": True,
        "running": False,
        "available": True,
        "can_open": True,
    },
    {
        "id": "nuvio",
        "name": "Nuvio",
        "profile_name": "Nuvio Desktop",
        "provider": "Nuvio",
        "launch_endpoint": "home.nuvio_launch_route",
        "state": "not_installed",
        "installed": False,
        "running": False,
        "available": False,
        "can_open": False,
    },
    {
        "id": "mpc-hc",
        "name": "MPC-HC",
        "profile_name": "MPC-HC",
        "provider": "MPC-HC",
        "launch_endpoint": "home.mpc_hc_launch_route",
        "state": "setup_required",
        "installed": True,
        "running": False,
        "available": True,
        "can_open": True,
    },
]


class FakeDisplay:
    def __init__(
        self,
        monitor_id,
        friendly_name,
        width,
        height,
        refresh,
        primary=False,
        connection="",
        ambiguous=False,
    ):
        self.monitor_id = monitor_id
        self.friendly_name = friendly_name
        self.width = width
        self.height = height
        self.refresh = refresh
        self.primary = primary
        self.connection = connection
        self.ambiguous = ambiguous


DISPLAYS = [
    FakeDisplay("MONITOR-A", "Living room OLED", 3840, 2160, 60, primary=True),
]


class FakeSetupProfileManager:

    def __init__(self):
        self._profile = copy.deepcopy(BASE_PROFILE)
        self._completed = False
        self.saved = []

    def snapshot(self):
        return copy.deepcopy(self._profile)

    def save(self, profile, mark_complete=True):
        self.saved.append(copy.deepcopy(profile))
        self._profile = copy.deepcopy(profile)
        if mark_complete:
            self._completed = True

    def completed(self):
        return self._completed

    def mark_incomplete(self):
        self._completed = False


class FakePlayerCapabilityRegistry:
    def snapshot(self):
        return copy.deepcopy(PLAYERS)


class FakeDisplayRegistry:
    def list_displays(self):
        return list(DISPLAYS)

    def find_by_monitor_id(self, monitor_id):
        matches = [d for d in DISPLAYS if d.monitor_id == monitor_id]
        if len(matches) != 1 or matches[0].ambiguous:
            return None
        return matches[0]


class FakeAdapter:

    adapter_name = "Fake"


class FakeTelevisionManager:
    def __init__(self, outcome="success", requires_code=False):
        self.outcome = outcome
        self.requires_code = requires_code
        self.pair_calls = 0
        self.start_pairing_calls = 0
        self.pending = False

    def pair(self):
        self.pair_calls += 1
        if self.outcome == "success":
            return True
        raise TelevisionPairingError("The television did not respond.")

    def pairing_requires_code(self):
        return self.requires_code

    def start_pairing(self):
        self.start_pairing_calls += 1
        if self.outcome == "success":
            self.pending = True
            return ("Living Room TV", "aa:bb:cc")
        raise TelevisionPairingError("The television did not respond.")

    def pairing_pending(self):
        return self.pending

    def configured(self):
        return FakeAdapter()


class FakeReceiverManager:
    def __init__(self, outcome="connected"):
        self.outcome = outcome
        self.observe_calls = 0

    def observe(self, request=None):
        self.observe_calls += 1
        if self.outcome == "connected":
            return {
                "adapter": "denon_marantz",
                "name": "Denon AVR",
                "host": "192.168.1.50",
                "available": True,
                "power": "on",
                "selected_input": "AUX1",
                "error": None,
            }
        if self.outcome == "failed":
            return {"available": False, "error": "Could not reach the receiver."}
        return None


originals = {
    "setup_profile_manager": routes.setup_profile_manager,
    "player_capability_registry": routes.player_capability_registry,
    "display_registry": routes.display_registry,
    "television_manager": routes.television_manager,
    "receiver_manager": routes.receiver_manager,
    "_detected_players": routes._detected_players,
}

try:
    # What is installed must not depend on the PC running the test: say
    # nothing is found on disk, so only the fake registry's own players
    # (Stremio and MPC-HC available, Nuvio not) decide what is offered.
    routes._detected_players = lambda: []
    fake_profile_manager = FakeSetupProfileManager()
    routes.setup_profile_manager = fake_profile_manager
    routes.player_capability_registry = FakePlayerCapabilityRegistry()
    routes.display_registry = FakeDisplayRegistry()
    routes.television_manager = FakeTelevisionManager()
    routes.receiver_manager = FakeReceiverManager()

    client = OrionAPIServer().app.test_client()

    redirected = client.get("/")
    assert redirected.status_code == 302
    assert redirected.location.endswith("/first-run")
    print("✓ An unfinished profile redirects the dashboard to the wizard")

    fake_profile_manager._completed = True
    completed_home = client.get("/")
    assert completed_home.status_code == 200
    fake_profile_manager._completed = False
    print("✓ A completed profile opens the dashboard as usual")

    wizard_page = client.get("/first-run")
    page = wizard_page.get_data(as_text=True)
    assert wizard_page.status_code == 200
    assert 'data-step="1"' in page
    assert 'data-step="2"' in page
    assert 'data-step="3"' in page
    assert 'data-step="4"' in page
    assert 'data-step="5"' in page
    assert 'value="Stremio"' in page
    # Nuvio is not installed (fake registry), so it is not offered at all.
    assert 'value="Nuvio Desktop"' not in page
    assert 'value="MPC-HC"' in page
    assert 'name="mpc_hc_port"' in page
    # A fresh install is offered ports Windows is unlikely to reserve, and
    # example addresses are plainly labelled as examples.
    assert 'value="24680"' in page and 'value="24685"' in page
    assert 'value="13579"' not in page
    assert 'placeholder="e.g. 192.168.1.50:8096"' in page
    assert 'placeholder="192.168.1.50:8096"' not in page
    assert "restrict it to localhost" in page
    assert 'name="mpc_hc_display_refresh_managed"' in page
    assert 'name="mpc_hc_audio_passthrough"' in page
    assert 'name="mpc_be_port"' in page
    assert "different port than MPC-HC" in page
    assert 'name="mpc_be_display_refresh_managed"' in page
    assert 'name="mpc_be_audio_passthrough"' in page
    assert 'name="potplayer_display_refresh_managed"' in page
    assert 'name="potplayer_audio_passthrough"' in page
    assert "default track" in page
    assert "Living room OLED" in page
    assert routes.settings_management_token in page
    assert 'name="spatial_control"' in page
    assert "Automatic (recommended)" in page
    assert "your_username" not in page
    assert "Check again" in page
    assert 'id="spatial-tools-required-warning"' in page
    assert "TruMotion" in page
    assert "Auto Motion Plus" in page
    assert "motion smoothing" in page.lower()

    def spatial_option(option_page, value):

        # Scoped to the spatial-control select specifically - the AVR
        # coordination select added alongside it also has an
        # value="automatic" option, so a page-wide search would collide.
        select_match = re.search(
            r'<select id="spatial-control"[^>]*>.*?</select>',
            option_page,
            re.DOTALL,
        )
        assert select_match, "no #spatial-control select found"

        match = re.search(
            r'<option\s+value="' + value + r'"[^>]*>',
            select_match.group(0),
        )
        assert match, f"no <option value=\"{value}\"> found"

        return "selected" in match.group(0)

    # BASE_PROFILE's own stored value is "guided" (the app's baked-in
    # default for a profile nobody has touched yet), but a fresh,
    # not-yet-completed wizard must still default to Automatic - it
    # cannot be told apart from a real, deliberate Guided choice by the
    # stored value alone.
    assert spatial_option(page, "automatic") is True
    assert spatial_option(page, "guided") is False

    assert "Who switches refresh rate for the Emby desktop app?" in page
    assert "Settings → Display Control" in page
    assert "automatic refresh switching off" in page
    assert "published Emby server session API does not expose" in page
    print("✓ The wizard renders all five steps with detected players and displays")

    assert "Connect StreamGaffer mobile app" in page
    assert 'name="network_access_enabled"' in page
    assert "Allow Setup and the dashboard from other devices" in page
    assert 'name="mobile_api_enabled"' in page
    assert "Allow a StreamGaffer mobile app to connect" in page
    assert "the next time you open the dashboard" in page
    print("✓ The mobile app gets its own step, not a buried checkbox")

    assert 'id="receiver-input"' in page
    assert 'id="receiver-input-detect"' in page
    assert 'id="receiver"' in page
    assert 'id="receiver-output-detect"' in page
    print(
        "✓ The wizard offers Detect buttons for the cinema input and "
        "the Windows audio output name, alongside the receiver's address"
    )

    # Every registered receiver adapter is offered here, not just the
    # hardware-verified ones - a deliberate 2026-09-27 reversal so
    # wizard-specific bugs surface for every brand, not just Denon/Marantz.
    assert "Yamaha" in page
    assert "Onkyo / Pioneer / Integra" in page
    assert "NAD" in page
    assert "Rotel" in page
    assert "Anthem" in page
    assert "Sony (mainstream, Songpal - not ES)" in page
    print("✓ The wizard offers every registered receiver brand, not just Denon/Marantz")

    assert 'name="hdr"' in page
    assert "HDR-capable display" in page
    assert 'id="receiver-control"' in page
    assert 'id="receiver-actions"' in page
    assert 'name="receiver_power_control"' in page
    assert 'name="receiver_input_control"' in page
    assert 'name="receiver_unmute_control"' in page
    assert "never changes anything on it" in page
    assert "a manual change you make" in page
    assert "is always respected" in page
    print(
        "✓ The wizard offers HDR and AVR coordination/actions, not just "
        "the connection fields"
    )
    print("✓ ...and explains what each one actually does")

    assert 'name="network_access_enabled"' in page
    assert "Allow Setup and the dashboard from other devices" in page
    assert 'name="mobile_api_enabled"' in page
    assert "Allow a StreamGaffer mobile app to connect" in page
    print("✓ The wizard offers network access and the mobile app toggle too")

    denied = client.post("/first-run/finish", data={"token": "wrong"})
    assert denied.status_code == 403
    assert fake_profile_manager.saved == []
    print("✓ Finishing the wizard requires the protected form token")

    cloned_display = FakeDisplay(
        "MONITOR-CLONED",
        "DENON-AVR",
        3840,
        2160,
        120,
        connection="HDMI",
        ambiguous=True,
    )
    DISPLAYS.append(cloned_display)
    cloned_page = client.get("/first-run").get_data(as_text=True)
    assert "duplicated in Windows; choose Extend" in cloned_page

    cloned_submission = client.post(
        "/first-run/finish",
        data={
            "token": routes.settings_management_token,
            "monitor_id": "MONITOR-CLONED",
        },
    )
    DISPLAYS.remove(cloned_display)

    assert cloned_submission.status_code == 200
    assert "cannot safely target that screen" in (
        cloned_submission.get_data(as_text=True)
    )
    assert fake_profile_manager.saved == []
    print("✓ The wizard refuses a duplicated Windows display target")

    full_submission = client.post(
        "/first-run/finish",
        data={
            "token": routes.settings_management_token,
            "player": "Nuvio Desktop",
            "jellyfin_host": "192.168.1.20:8096",
            "emby_host": "192.168.1.20:8097",
            "emby_device_name": "Chrome",
            "emby_display_control": "emby",
            "monitor_id": "MONITOR-A",
            "hdr": "on",
            "television_adapter": "lg_webos",
            "television_host": "192.168.1.40",
            "receiver_adapter": "denon_marantz",
            "receiver_host": "192.168.1.50",
            "receiver_input": "AUX1",
            "receiver": "DENON-AVR",
            "receiver_control": "automatic",
            "receiver_power_control": "on",
            "receiver_input_control": "on",
            "receiver_unmute_control": "on",
            "spatial_control": "automatic",
            "network_access_enabled": "on",
            "mobile_api_enabled": "on",
            "potplayer_display_refresh_managed": "on",
            "potplayer_audio_passthrough": "on",
        },
    )
    assert full_submission.status_code == 200
    saved = fake_profile_manager.saved[-1]
    assert saved["media"]["playback"]["player"] == "Nuvio Desktop"
    assert saved["media"]["playback"]["jellyfin_host"] == "192.168.1.20:8096"
    assert saved["media"]["playback"]["emby_host"] == "192.168.1.20:8097"
    assert saved["media"]["playback"]["emby_device_name"] == "Chrome"
    assert saved["media"]["playback"]["emby_display_control"] == "emby"
    assert saved["media"]["display"]["monitor_id"] == "MONITOR-A"
    assert saved["media"]["display"]["resolution"] == "3840x2160"
    assert saved["media"]["display"]["desktop_refresh_rate"] == 60
    assert saved["media"]["display"]["television_adapter"] == "lg_webos"
    assert saved["media"]["display"]["hdr"] is True
    assert saved["media"]["audio"]["receiver_adapter"] == "denon_marantz"
    assert saved["media"]["audio"]["receiver_input"] == "AUX1"
    assert saved["media"]["audio"]["receiver"] == "DENON-AVR"
    assert saved["media"]["audio"]["receiver_control"] == "automatic"
    assert saved["media"]["audio"]["receiver_power_control"] is True
    assert saved["media"]["audio"]["receiver_input_control"] is True
    assert saved["media"]["audio"]["receiver_unmute_control"] is True
    assert saved["media"]["audio"]["spatial_control"] == "automatic"
    assert saved["media"]["playback"]["network_access_enabled"] is True
    assert saved["media"]["playback"]["mobile_api_enabled"] is True
    assert fake_profile_manager.completed()
    assert saved["media"]["playback"][
        "potplayer_display_refresh_managed"
    ] is True
    assert saved["media"]["playback"]["potplayer_audio_passthrough"] is True
    assert routes.television_manager.pair_calls == 1
    assert routes.receiver_manager.observe_calls == 1

    confirmation = full_submission.get_data(as_text=True)
    assert "Connected to Denon AVR" in confirmation
    assert "power: on" in confirmation
    assert "Go to Dashboard" in confirmation
    print("✓ A full submission saves the merged profile and shows live results")

    # Network access and the phone's encrypted port are only read at
    # start-up, so turning them on here has to offer the restart.
    assert "Restart needed" in confirmation
    assert 'id="restart-button"' in confirmation
    assert "/setup/restart" in confirmation
    print("✓ Turning on the phone app offers a restart straight away")

    # The folders the helper tools go in are explained before any mention
    # of the Dolby and DTS apps, so nobody reads "install Dolby" first.
    assert page.index("Extract each one into its own folder") < page.index(
        "Dolby Access"
    )
    assert page.index("Check again") < page.index("Dolby Access")
    print("✓ The folder instructions come before the Dolby and DTS apps")

    fake_profile_manager._completed = False
    routes.television_manager = FakeTelevisionManager(outcome="failure")
    routes.receiver_manager = FakeReceiverManager(outcome="failed")

    failing_submission = client.post(
        "/first-run/finish",
        data={
            "token": routes.settings_management_token,
            "television_adapter": "lg_webos",
            "television_host": "192.168.1.40",
            "receiver_adapter": "denon_marantz",
            "receiver_host": "192.168.1.50",
        },
    )
    failing_page = failing_submission.get_data(as_text=True)
    assert "The television did not respond." in failing_page
    assert "Could not reach the receiver." in failing_page
    print("✓ TV pairing and receiver connection failures are shown, not hidden")

    assert "Restart needed" not in failing_page
    print("✓ No restart is offered when the phone app was not turned on")

    # Finishing the wizard leaves StreamGaffer watching the players this PC
    # has, and Stremio pointed at an external player that is installed.
    def found(*identifiers):
        return [
            {"id": identifier, "name": identifier, "installed": True,
             "path": "x", "source": "default", "kind": "player",
             "problem": None}
            for identifier in identifiers
        ]

    routes._detected_players = lambda: found("stremio", "nuvio", "mpc-be", "vlc")
    fake_profile_manager._completed = False
    fake_profile_manager._profile["providers"] = []
    for field in ("jellyfin_host", "emby_host", "plex_host", "kodi_host",
                  "vlc_host", "mpv_ipc"):
        fake_profile_manager._profile["media"]["playback"][field] = ""
    fake_profile_manager._profile["media"]["playback"][
        "stremio_external_player"
    ] = "mpv"

    defaults_submission = client.post(
        "/first-run/finish",
        data={"token": routes.settings_management_token},
    )
    assert defaults_submission.status_code == 200
    saved = fake_profile_manager.saved[-1]
    # Nuvio and MPC-BE need nothing more than being installed. VLC needs an
    # address and none was typed, so it is not ticked.
    assert saved["providers"] == ["Nuvio", "MPC-BE"], saved["providers"]
    assert saved["media"]["playback"]["stremio_external_player"] == "mpc-be"
    print("✓ Finishing the wizard ticks the installed players for monitoring "
          "and points Stremio at an installed external player")

    fake_profile_manager._completed = False
    routes._detected_players = lambda: found("stremio", "mpv", "mpc-hc")
    fake_profile_manager._profile["media"]["playback"][
        "stremio_external_player"
    ] = "mpc-hc"
    keep = client.post(
        "/first-run/finish",
        data={
            "token": routes.settings_management_token,
            "vlc_host": "192.168.1.70:8080",
        },
    )
    assert keep.status_code == 200
    saved = fake_profile_manager.saved[-1]
    # A saved choice that is installed is kept; mpv has no pipe name typed.
    assert saved["media"]["playback"]["stremio_external_player"] == "mpc-hc"
    assert "MPC-HC" in saved["providers"] and "mpv" not in saved["providers"]
    print("✓ A saved external player that is installed is left alone")

    routes._detected_players = lambda: []

    fake_profile_manager._completed = False
    routes.television_manager = FakeTelevisionManager(requires_code=True)
    routes.receiver_manager = FakeReceiverManager()

    code_submission = client.post(
        "/first-run/finish",
        data={
            "token": routes.settings_management_token,
            "television_adapter": "android_tv",
            "television_host": "192.168.1.60",
        },
    )
    assert code_submission.status_code == 200
    code_page = code_submission.get_data(as_text=True)
    assert routes.television_manager.pair_calls == 0
    assert routes.television_manager.start_pairing_calls == 1
    assert "Action needed" in code_page
    assert "Watch Living Room TV" in code_page
    assert "own screen for a pairing code" in code_page
    assert "/setup" in code_page

    print(
        "✓ A television needing a typed code (e.g. Android TV) starts "
        "pairing instead of the single-call pair() that always fails "
        "for it, and points at Setup instead of trying to collect the "
        "code on this same page - since the television's own pairing "
        "screen can cover up this window if they're the same display"
    )

    fake_profile_manager._completed = False
    routes.television_manager = FakeTelevisionManager(
        outcome="failure", requires_code=True
    )

    code_failure_submission = client.post(
        "/first-run/finish",
        data={
            "token": routes.settings_management_token,
            "television_adapter": "android_tv",
            "television_host": "192.168.1.60",
        },
    )
    code_failure_page = code_failure_submission.get_data(as_text=True)
    assert "The television did not respond." in code_failure_page
    assert "Action needed" not in code_failure_page

    print(
        "✓ A code-requiring television that fails to even start pairing "
        "is shown as a real failure, not a false 'Action needed'"
    )

    routes.television_manager = FakeTelevisionManager()
    routes.receiver_manager = FakeReceiverManager()
    fake_profile_manager._completed = False

    skipped_equipment = client.post(
        "/first-run/finish",
        data={"token": routes.settings_management_token},
    )
    assert skipped_equipment.status_code == 200
    assert routes.television_manager.pair_calls == 0
    assert routes.receiver_manager.observe_calls == 0
    print("✓ Leaving TV/receiver at 'none' skips pairing and connection checks")

    routes.setup_profile_manager = FakeSetupProfileManager()
    fake_profile_manager = routes.setup_profile_manager
    skip_denied = client.post("/first-run/skip", data={"token": "wrong"})
    assert skip_denied.status_code == 403
    assert fake_profile_manager.saved == []

    skip_response = client.post(
        "/first-run/skip",
        data={"token": routes.settings_management_token},
    )
    assert skip_response.status_code == 302
    assert skip_response.location.endswith("/")
    assert fake_profile_manager.completed()
    assert fake_profile_manager.saved[-1] == BASE_PROFILE
    print("✓ Skipping the wizard saves the untouched defaults and marks it complete")

    # The profile is now completed, with its stored spatial_control still
    # "guided" (BASE_PROFILE's own default). Re-opening the wizard on this
    # already-configured profile must respect that real, prior choice,
    # not silently flip it back to Automatic.
    completed_page = client.get("/first-run").get_data(as_text=True)
    assert spatial_option(completed_page, "guided") is True
    assert spatial_option(completed_page, "automatic") is False

    # A profile that was already completed keeps its saved ports, even the
    # old 13579; only a fresh one is offered the safer numbers.
    assert 'id="mpc-hc-port" name="mpc_hc_port" type="number"\n' in (
        completed_page.replace("\r\n", "\n")
    )
    assert 'value="13579"' in completed_page
    assert 'value="24680"' not in completed_page
    print("✓ A completed profile keeps its saved MPC ports")

    print(
        "✓ Re-opening an already-completed profile respects its saved "
        "Guided choice instead of defaulting back to Automatic"
    )

    fake_profile_manager._completed = True
    rerun_response = client.post(
        "/settings/first-run/rerun",
        data={"token": routes.settings_management_token},
    )
    assert rerun_response.status_code == 302
    assert rerun_response.location.endswith("/first-run")
    assert not fake_profile_manager.completed()
    print("✓ Re-running the walkthrough from Settings only resets the completion flag")

finally:
    routes.setup_profile_manager = originals["setup_profile_manager"]
    routes.player_capability_registry = originals["player_capability_registry"]
    routes.display_registry = originals["display_registry"]
    routes.television_manager = originals["television_manager"]
    routes.receiver_manager = originals["receiver_manager"]
    routes._detected_players = originals["_detected_players"]

print()
print("✓ First-run wizard test passed")
