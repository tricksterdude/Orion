import io
import json
from pathlib import Path

from app import lifecycle
from app.api import routes
from app.api.server import OrionAPIServer
from app.receivers.base import (
    ReceiverConfigurationError,
    ReceiverUnavailableError,
)
from app.receivers.models import ReceiverCapabilities, ReceiverStatus
from app.setup_profile import SetupProfileError, SetupProfileManager


print("=" * 60)
print("ORION SETUP PAGE TEST")
print("=" * 60)
print()


PROFILE = {
    "version": 1,
    "media": {
        "display": {
            "name": "Living room display",
            "desktop_refresh_rate": 120,
            "hdr": True,
            "resolution": "3840x2160",
        },
        "audio": {
            "receiver": "Living room AVR",
            "preferred_format": "Dolby Atmos",
            "receiver_adapter": "denon_marantz",
            "receiver_host": "192.168.1.50",
            "spatial_control": "automatic",
            "receiver_control": "automatic",
            "receiver_power_control": True,
            "receiver_input_control": True,
            "receiver_input": "AUX1",
            "receiver_unmute_control": True,
        },
        "playback": {
            "player": "Stremio",
            "restore_desktop_after_playback": True,
            "network_access_enabled": False,
            "nuvio_audio_keepalive_enabled": False,
            "state_healing_enabled": True,
        },
    },
    "services": [
        {
            "name": "AIOStreams",
            "container": "aiostreams",
            "port": 3500,
            "url": "http://localhost:3500",
        }
    ],
    "providers": ["AIOStreams"],
    "provider_failover": {
        "enabled": False,
        "preferred": "AIOStreams",
        "backup": "UsenetStreamer",
    },
}


class FakeProfileManager:

    VERSION = 1
    MAX_IMPORT_BYTES = 256 * 1024
    SUPPORTED_PROVIDERS = (
        "AIOStreams",
        "UsenetStreamer",
        "Nuvio",
        "Jellyfin",
        "Emby",
        "Plex",
        "Kodi",
        "MPC-HC",
        "MPC-BE",
        "PotPlayer",
    )

    def __init__(self):

        self.profile = json.loads(json.dumps(PROFILE))
        self.saved = None
        self.imported = None
        self.imported_receiver_snippet = None
        self.imported_player_snippet = None

    def snapshot(self):

        return self.profile

    def completed(self):

        return True

    def save(self, profile):

        self.saved = json.loads(json.dumps(profile))
        self.profile = json.loads(json.dumps(profile))

    def export_text(self):

        return json.dumps(self.profile)

    def import_bytes(self, content):

        if content == b"invalid":
            raise SetupProfileError(
                "The selected file is not a valid StreamGaffer profile."
            )

        self.imported = content

    RECEIVER_SHAREABLE_KEYS = (
        SetupProfileManager.RECEIVER_SHAREABLE_KEYS
    )
    PLAYER_SHAREABLE_KEYS = (
        SetupProfileManager.PLAYER_SHAREABLE_KEYS
    )
    PLAYER_DISPLAY_NAMES = (
        SetupProfileManager.PLAYER_DISPLAY_NAMES
    )

    def receiver_share_snippet(self):

        adapter = self.profile["media"]["audio"].get(
            "receiver_adapter",
            "none",
        )

        if adapter == "none":
            raise SetupProfileError(
                "Choose and save a receiver family before sharing "
                "its settings."
            )

        return json.dumps(
            {
                "streamgaffer_device_profile": 1,
                "kind": "receiver",
                "adapter": adapter,
                "settings": {
                    key: self.profile["media"]["audio"].get(key)
                    for key in self.RECEIVER_SHAREABLE_KEYS
                },
            }
        )

    def player_share_snippet(self, player_key):

        return json.dumps(
            {
                "streamgaffer_device_profile": 1,
                "kind": "player",
                "player": player_key,
                "settings": {
                    key: self.profile["media"]["playback"].get(key)
                    for key in self.PLAYER_SHAREABLE_KEYS[player_key]
                },
            }
        )

    def apply_receiver_share_snippet(self, text):

        if text == "invalid":
            raise SetupProfileError(
                "That doesn't look like a shared receiver profile."
            )

        self.imported_receiver_snippet = text

    def apply_player_share_snippet(self, text):

        if text == "invalid":
            raise SetupProfileError(
                "That doesn't look like a shared player profile."
            )

        self.imported_player_snippet = text


class FakeMode:

    width = 3840
    height = 2160
    refresh = 120


class FakeDisplay:

    def current_mode(self):

        return FakeMode()


class FakeDisplayTarget:

    def __init__(self, monitor_id, ambiguous=False):

        self.monitor_id = monitor_id
        self.friendly_name = "DENON-AVR"
        self.width = 3840
        self.height = 2160
        self.refresh = 120
        self.primary = True
        self.connection = "HDMI"
        self.resolution = "3840x2160 @ 120Hz"
        self.ambiguous = ambiguous


class FakeDisplayRegistry:

    def __init__(self):

        self.displays = []

    def list_displays(self):

        return list(self.displays)


class FakeOnboarding:

    def snapshot(
        self,
        profile,
        completed=False,
        playback_active=False,
        force_receiver_discovery=False,
    ):

        return {
            "profile": profile,
            "completed": completed,
            "display": {
                "available": True,
                "resolution": "3840x2160",
                "refresh": 120,
                "message": "3840x2160 at 120 Hz",
            },
            "audio": {
                "available": True,
                "name": "DENON-AVR HDMI",
                "form_factor": "HDMI/display audio",
                "message": "DENON-AVR HDMI",
            },
            "stremio": {
                "state": "ready",
                "ready": True,
                "message": "Playback detection is ready.",
            },
            "nuvio": {
                "state": "stopped",
                "installed": True,
                "running": False,
                "version": "1.1.22",
                "playback_detection": True,
                "telemetry_confirmed": True,
            },
            "areas": [
                {
                    "id": "display",
                    "name": "Display",
                    "ready": True,
                    "detail": "3840x2160 at 120 Hz",
                },
                {
                    "id": "audio",
                    "name": "Audio output",
                    "ready": True,
                    "detail": "DENON-AVR HDMI",
                },
                {
                    "id": "playback",
                    "name": "Playback",
                    "ready": True,
                    "detail": "AIOStreams",
                },
                {
                    "id": "services",
                    "name": "Docker services",
                    "ready": True,
                    "detail": "1 configured",
                },
            ],
            "detected_count": 4,
            "area_count": 4,
            "discovered_services": [
                {
                    "id": "usenetstreamer-7001",
                    "name": "usenetstreamer",
                    "container": "usenetstreamer",
                    "image": "gavpyro/usenetstreamer:latest",
                    "port": 7001,
                    "url": "http://localhost:7001",
                    "recommended": True,
                }
            ],
            "discovery_errors": [],
            "discovered_receivers": [
                {
                    "id": "denon_marantz-192.168.1.203",
                    "adapter": "denon_marantz",
                    "family": "Denon / Marantz",
                    "name": "Living Room AVR",
                    "manufacturer": "Denon",
                    "model": "AVR-X1700H",
                    "host": "192.168.1.203",
                    "source": "SSDP / UPnP",
                    "verified": False,
                }
            ],
            "receiver_discovery_errors": [],
            "detected_providers": ["AIOStreams"],
        }

    def merge_services(self, configured, candidate_ids):

        services = list(configured)

        if "usenetstreamer-7001" in candidate_ids:
            services.append(
                {
                    "name": "usenetstreamer",
                    "container": "usenetstreamer",
                    "port": 7001,
                    "url": "http://localhost:7001",
                }
            )

        return services


original_manager = routes.setup_profile_manager
original_display = routes.DisplayAdapter
original_display_registry = routes.display_registry
original_reload = routes.service_status.reload
original_onboarding = routes.onboarding_assistant
original_signal_stop = routes.signal_runtime_stop
original_spawn_helper = routes.spawn_restart_helper
original_schedule_stop = routes.schedule_runtime_stop
original_receiver_manager = routes.receiver_manager
original_audio_output_class = routes.WindowsAudioOutput

manager = FakeProfileManager()
routes.setup_profile_manager = manager
routes.DisplayAdapter = FakeDisplay
fake_display_registry = FakeDisplayRegistry()
routes.display_registry = fake_display_registry
routes.service_status.reload = lambda: None
routes.onboarding_assistant = FakeOnboarding()

restart_calls = {"signalled": 0, "spawned": 0}
routes.signal_runtime_stop = (
    lambda: restart_calls.__setitem__(
        "signalled",
        restart_calls["signalled"] + 1,
    )
)
routes.spawn_restart_helper = (
    lambda: restart_calls.__setitem__(
        "spawned",
        restart_calls["spawned"] + 1,
    )
)
routes.schedule_runtime_stop = (
    lambda: restart_calls.__setitem__(
        "signalled",
        restart_calls["signalled"] + 1,
    )
)

try:
    server = OrionAPIServer()
    client = server.app.test_client()

    response = client.get("/setup")
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "System Setup · StreamGaffer" in page
    assert "Set up StreamGaffer" in page
    assert "Detected for you" not in page
    assert "Current setup" in page
    assert "4/4 areas ready" in page
    assert "DENON-AVR HDMI" in page
    assert "Living room display" in page
    assert "Display profile" in page
    assert "Create a new profile from the settings below" in page
    assert "The active profile cannot be deleted" in page
    assert "3840x2160" in page
    assert "120 Hz" in page
    assert "Native — derived from stream FPS" in page
    assert 'id="display-refresh-guidance"' in page
    assert 'name="episode_stop_grace_seconds"' in page
    assert 'name="movie_stop_grace_seconds"' in page
    assert 'name="unknown_stop_grace_seconds"' in page
    assert 'name="nuvio_audio_keepalive_enabled"' in page
    assert "Try flicker-free Nuvio episode changes" in page
    assert page.count(
        'class="desktop-refresh-guidance-value">120</span>'
    ) == 2
    assert (
        "updateDisplayRefreshGuidance(selected.desktop_refresh_rate)"
        in page
    )
    assert "updateDisplayRefreshGuidance(event.target.value)" in page
    assert "QMS was used" in page
    assert 'name="movie_refresh_rate"' not in page
    assert 'name="tv_refresh_rate"' not in page
    assert "AIOStreams" in page
    assert 'value="Nuvio"' in page
    assert "Playback monitoring" in page
    assert "Stremio player — direct AIOStreams" in page
    assert "Nuvio player — AIOStreams via StreamGaffer" in page
    assert "Jellyfin server — direct Sessions API" in page
    assert "Jellyfin server address" in page
    assert "Emby server — direct Sessions API" in page
    assert "Emby server address" in page
    assert "Emby device name (optional)" in page
    assert "Who switches refresh rate for the Emby desktop app?" in page
    assert "Settings → Display Control" in page
    assert "turn Emby's automatic refresh switching off" in page
    assert "turn it on" in page
    # The refresh-ownership field must render inside the Emby player card
    # itself, not a neighbouring one - it was once misplaced inside the
    # Plex card, where the text was still present on the page but useless
    # to a user looking under Emby for it.
    emby_summary_index = page.index(">\n                                Emby\n")
    plex_summary_index = page.index(">\n                                Plex\n")
    control_field_index = page.index(
        "Who switches refresh rate for the Emby desktop app?"
    )
    assert emby_summary_index < control_field_index < plex_summary_index
    # The Emby hint names the port clash with Jellyfin in plain words.
    assert "Emby and Jellyfin both use port 8096" in page
    assert "can reach" in page
    # Address warnings start hidden and are filled in only after the
    # page has loaded (nothing waits on a server).
    assert 'id="emby-address-note"' in page
    assert 'id="jellyfin-address-note"' in page
    assert "server-address-check" in page
    assert "Plex server — direct sessions API" in page
    assert "Plex server address" in page
    assert "Kodi player — direct JSON-RPC API" in page
    assert "Kodi address" in page
    assert "Adjust display" in page
    assert "refresh rate" in page
    assert "StreamGaffer switches" in page
    assert "the refresh rate for you automatically" in page
    assert "StreamGaffer steps aside" in page
    assert "Kodi will own refresh switching" not in page
    assert "Require authentication" in page
    assert "non-blank" in page
    assert "Leave both blank only when" in page
    assert "MPC-HC player — local web interface" in page
    assert 'name="mpc_hc_port"' in page
    assert "restricts it to localhost" in page
    assert 'name="mpc_hc_display_refresh_managed"' in page
    assert "MPC-HC or madVR changes" in page
    assert 'name="mpc_hc_audio_passthrough"' in page
    assert "compressed audio directly to the receiver" in page
    assert "MPC-BE player — local web interface" in page
    assert 'name="mpc_be_port"' in page
    assert "different port than MPC-HC" in page
    assert 'name="mpc_be_display_refresh_managed"' in page
    assert "MPC-BE or madVR changes" in page
    assert 'name="mpc_be_audio_passthrough"' in page
    # The old wall of text about MPC-BE's web interface is now one short note.
    assert "cannot list its audio tracks" in page
    assert "variables.html" not in page
    assert "PotPlayer — local getter-only Windows messages" in page
    assert "PotPlayer (Windows only, experimental)" in page
    assert 'name="potplayer_display_refresh_managed"' in page
    assert 'name="potplayer_audio_passthrough"' in page
    assert "reports the file's default" in page
    assert "Playback providers" not in page
    assert "local bridge manifest" in page
    assert 'list="playback-applications"' in page
    assert '<option value="Stremio"></option>' in page
    assert '<option value="Nuvio Desktop"></option>' in page
    assert "Denon / Marantz" in page
    assert "192.168.1.50" in page
    assert "Find receivers on this network" in page
    assert "Living Room AVR" in page
    assert "AVR-X1700H" in page
    assert 'data-host="192.168.1.203"' in page
    assert "Use this receiver" in page
    assert 'name="spatial_control"' in page
    assert "Automatic — switch and restore with a checkpoint" in page
    assert "Guided mode watches for an immersive" in page
    assert "with the tray icon running, a Windows" in page
    assert "sending the format" in page
    assert "straight to the receiver itself" in page
    assert "your_username" not in page
    real_folders = (
        routes.spatial_audio_controller.tools.folder_paths()
    )
    assert real_folders["view"] in page
    assert real_folders["command"] in page
    assert "Open tools folder" in page
    assert (
        'formaction="/setup/tools-folder/open"' in page
    )
    assert 'name="receiver_control"' in page
    assert "Automatic — prepare and restore safely" in page
    assert 'name="receiver_input"' in page
    assert 'name="receiver_power_control"' in page
    assert 'name="receiver_input_control"' in page
    assert 'name="receiver_unmute_control"' in page
    assert 'name="state_healing_enabled"' in page
    assert "Enable bounded active-session self-healing" in page
    assert 'name="network_access_enabled"' in page
    assert "Allow Setup and the dashboard from other devices" in page
    assert "only turn this on for a network you trust" in page
    assert 'name="mobile_api_enabled"' in page
    assert "Allow a StreamGaffer mobile app to connect" in page
    assert 'name="mobile_remote_control_enabled"' in page
    assert "Allow full control from the mobile app" in page
    assert "basic controls: status, pause" in " ".join(page.split())
    assert "cannot type text" in " ".join(page.split())
    detected_address = routes.local_network_address()
    if detected_address:
        assert (
            f"http://{detected_address}:8765/setup" in page
        )
    else:
        assert (
            "could not detect this PC's own" in page
        )
    assert 'name="provider_failover_enabled"' in page
    assert "Enable automatic monitoring fallback" in page
    assert 'name="preferred_provider"' in page
    assert 'name="backup_provider"' in page
    assert routes.settings_management_token in page
    playback = manager.profile["media"]["playback"]
    original_plex_host = playback.get("plex_host", "")
    original_plex_device = playback.get(
        "plex_device_name",
        "",
    )
    original_providers = list(manager.profile["providers"])
    playback["plex_host"] = "192.168.1.43:32400"
    playback["plex_device_name"] = "Chrome"
    manager.profile["providers"] = (
        original_providers + ["Plex"]
    )
    plex_page = client.get("/setup").get_data(as_text=True)
    playback["plex_host"] = original_plex_host
    playback["plex_device_name"] = original_plex_device
    manager.profile["providers"] = original_providers
    assert "Delete Plex?" in plex_page
    assert 'form="forget-connection-plex"' in plex_page
    assert 'id="forget-connection-plex"' in plex_page
    assert (
        "Delete Plex?"
    ) in plex_page
    assert "no-store" in response.headers["Cache-Control"]

    print("✓ Setup page shows current and detected configuration")

    original_refresh = manager.profile["media"]["display"][
        "desktop_refresh_rate"
    ]
    manager.profile["media"]["display"][
        "desktop_refresh_rate"
    ] = 60
    dell_page = client.get("/setup").get_data(as_text=True)
    manager.profile["media"]["display"][
        "desktop_refresh_rate"
    ] = original_refresh

    assert dell_page.count(
        'class="desktop-refresh-guidance-value">60</span>'
    ) == 2

    template_source = (
        Path(routes.__file__).parent / "templates" / "setup.html"
    ).read_text(encoding="utf-8")
    assert "switches a 120 Hz desktop" not in template_source
    assert "restores 120 Hz" not in template_source

    print("✓ Display guidance has no fixed 120 Hz assumption")

    saved_failover = manager.profile.pop(
        "provider_failover"
    )
    legacy_response = client.get("/setup")
    manager.profile["provider_failover"] = saved_failover

    assert legacy_response.status_code == 200
    assert "Enable automatic monitoring fallback" in (
        legacy_response.get_data(as_text=True)
    )

    print("✓ Setup remains available during an in-place update")

    denied = client.post("/setup/save", data={})
    assert denied.status_code == 403

    setup_data = {
        "token": routes.settings_management_token,
        "display_name": "Cinema display",
        "resolution": "3840x2160",
        "desktop_refresh_rate": "120",
        "hdr": "on",
        "restore_desktop": "on",
        "network_access_enabled": "on",
        "mobile_api_enabled": "on",
        "mobile_remote_control_enabled": "on",
        "nuvio_audio_keepalive_enabled": "on",
        "episode_stop_grace_seconds": "45",
        "movie_stop_grace_seconds": "7",
        "unknown_stop_grace_seconds": "20",
        "state_healing_enabled": "on",
        "player": "Stremio",
        "receiver": "AVR",
        "receiver_adapter": "denon_marantz",
        "receiver_host": "192.168.1.60",
        "spatial_control": "automatic",
        "receiver_control": "automatic",
        "receiver_power_control": "on",
        "receiver_input_control": "on",
        "receiver_input": "AUX1",
        "receiver_unmute_control": "on",
        "preferred_audio_format": "Atmos",
        "jellyfin_host": "192.168.1.55:8096",
        "emby_host": "192.168.1.55:8097",
        "emby_device_name": "Chrome",
        "plex_host": "192.168.1.55:32400",
        "kodi_host": "192.168.1.55:8080",
        "stremio_external_player": "mpc-hc",
        "mpc_hc_port": "24680",
        "mpc_hc_display_refresh_managed": "on",
        "mpc_hc_audio_passthrough": "on",
        "mpc_be_port": "24681",
        "mpc_be_display_refresh_managed": "on",
        "mpc_be_audio_passthrough": "on",
        "potplayer_display_refresh_managed": "on",
        "potplayer_audio_passthrough": "on",
        "providers": [
            "AIOStreams",
            "UsenetStreamer",
        ],
        "provider_failover_enabled": "on",
        "preferred_provider": "AIOStreams",
        "backup_provider": "UsenetStreamer",
    }
    saved = client.post(
        "/setup/save",
        data=setup_data,
    )

    assert saved.status_code == 302
    assert manager.saved["services"] == PROFILE["services"]
    assert manager.saved["providers"] == [
        "AIOStreams",
        "UsenetStreamer",
    ]
    assert manager.saved["provider_failover"] == {
        "enabled": True,
        "preferred": "AIOStreams",
        "backup": "UsenetStreamer",
    }
    assert manager.saved["media"]["display"][
        "desktop_refresh_rate"
    ] == "120"
    assert manager.saved["media"]["playback"]["episode_stop_grace_seconds"] == "45"
    assert manager.saved["media"]["playback"]["movie_stop_grace_seconds"] == "7"
    assert manager.saved["media"]["playback"]["unknown_stop_grace_seconds"] == "20"
    assert manager.saved["media"]["playback"][
        "nuvio_audio_keepalive_enabled"
    ] is True
    first_profile_id = manager.saved["media"][
        "active_display_profile_id"
    ]
    assert first_profile_id.startswith("display-")
    assert manager.saved["media"]["display_profiles"] == [
        {
            "id": first_profile_id,
            **manager.saved["media"]["display"],
        }
    ]
    assert manager.saved["media"]["playback"][
        "jellyfin_host"
    ] == "192.168.1.55:8096"
    assert manager.saved["media"]["playback"][
        "emby_host"
    ] == "192.168.1.55:8097"
    assert manager.saved["media"]["playback"][
        "emby_device_name"
    ] == "Chrome"
    assert manager.saved["media"]["playback"][
        "plex_host"
    ] == "192.168.1.55:32400"
    assert manager.saved["media"]["playback"][
        "kodi_host"
    ] == "192.168.1.55:8080"
    assert manager.saved["media"]["playback"][
        "stremio_external_player"
    ] == "mpc-hc"
    assert manager.saved["media"]["playback"][
        "mpc_hc_port"
    ] == "24680"
    assert manager.saved["media"]["playback"][
        "mpc_hc_display_refresh_managed"
    ] is True
    assert manager.saved["media"]["playback"][
        "mpc_hc_audio_passthrough"
    ] is True
    assert manager.saved["media"]["playback"][
        "mpc_be_port"
    ] == "24681"
    assert manager.saved["media"]["playback"][
        "mpc_be_display_refresh_managed"
    ] is True
    assert manager.saved["media"]["playback"][
        "mpc_be_audio_passthrough"
    ] is True
    assert manager.saved["media"]["playback"][
        "potplayer_display_refresh_managed"
    ] is True
    assert manager.saved["media"]["playback"][
        "potplayer_audio_passthrough"
    ] is True
    assert manager.saved["media"]["audio"][
        "preferred_format"
    ] == "Automatic"
    assert manager.saved["media"]["audio"][
        "receiver_adapter"
    ] == "denon_marantz"
    assert manager.saved["media"]["audio"][
        "receiver_host"
    ] == "192.168.1.60"
    assert manager.saved["media"]["audio"][
        "spatial_control"
    ] == "automatic"
    assert manager.saved["media"]["audio"][
        "receiver_control"
    ] == "automatic"
    assert manager.saved["media"]["audio"][
        "receiver_power_control"
    ] is True
    assert manager.saved["media"]["audio"][
        "receiver_input_control"
    ] is True
    assert manager.saved["media"]["audio"][
        "receiver_input"
    ] == "AUX1"
    assert manager.saved["media"]["audio"][
        "receiver_unmute_control"
    ] is True
    assert manager.saved["media"]["playback"][
        "state_healing_enabled"
    ] is True
    assert manager.saved["media"]["playback"][
        "network_access_enabled"
    ] is True
    assert manager.saved["media"]["playback"][
        "mobile_api_enabled"
    ] is True
    assert manager.saved["media"]["playback"][
        "mobile_remote_control_enabled"
    ] is True

    print("✓ Setup changes require a token and preserve services")

    fake_display_registry.displays = [
        FakeDisplayTarget("MONITOR-CLONED", ambiguous=True),
    ]
    cloned_data = dict(setup_data)
    cloned_data["monitor_id"] = "MONITOR-CLONED"
    cloned = client.post(
        "/setup/save",
        data=cloned_data,
        follow_redirects=True,
    )
    fake_display_registry.displays = []

    assert cloned.status_code == 200
    cloned_page = cloned.get_data(as_text=True)
    assert "duplicating that screen" in cloned_page
    assert "Choose Extend" in cloned_page
    assert manager.saved["media"]["display"].get(
        "monitor_id",
        "",
    ) != "MONITOR-CLONED"

    print("✓ Setup refuses to save a duplicated Windows display target")

    error_section_page = client.get(
        "/setup?setup_status=failed"
        "&setup_message=Select+at+least+one+automatic+AVR+action+in+the"
        "+highlighted+section+below."
        "&setup_section=Network+receiver+monitoring+and+coordination"
    ).get_data(as_text=True)

    assert (
        "Select at least one automatic AVR action in the highlighted "
        "section below." in error_section_page
    ), (
        "The message itself should say the section is highlighted - "
        "the section itself is opened and marked by client-side script, "
        "which this server-rendered check can't exercise"
    )
    assert (
        'data-error-section="Network receiver monitoring and '
        'coordination"' in error_section_page
    )

    print(
        "✓ A validation error names the exact section it belongs to, "
        "so the page can open and highlight it"
    )

    # "Display" is a top-level <details class="panel"> section (identified
    # by its <h2>), not a nested <details class="advanced"> one like the
    # AVR example above - proves the same data-error-section plumbing
    # carries a panel-level section name through just as well.
    panel_error_section_page = client.get(
        "/setup?setup_status=failed"
        "&setup_message=The+selected+display+profile+could+not+be+found."
        "&setup_section=Display"
    ).get_data(as_text=True)

    assert (
        'data-error-section="Display"' in panel_error_section_page
    )

    print(
        "✓ A panel-level section (Display) is passed through the same "
        "way as a nested advanced section"
    )

    # The rejected save still parsed the rest of the form successfully -
    # everything the user typed elsewhere on the page must survive the
    # re-render, not just fall back to the last-saved profile.
    assert 'value="192.168.1.55:8096"' in cloned_page

    print(
        "✓ A rejected save re-renders with everything else the user "
        "typed, not the stale saved profile"
    )

    updated_data = dict(setup_data)
    updated_data["display_profile_id"] = first_profile_id
    updated_data["display_name"] = "Living room television"
    updated_data["monitor_id"] = "MONITOR-LIVING-ROOM"
    updated = client.post("/setup/save", data=updated_data)

    assert updated.status_code == 302
    assert len(manager.saved["media"]["display_profiles"]) == 1
    assert manager.saved["media"]["display_profiles"][0][
        "name"
    ] == "Living room television"
    assert manager.saved["media"]["display"]["monitor_id"] == (
        "MONITOR-LIVING-ROOM"
    )

    updated_page = client.get(updated.location)
    updated_page_html = updated_page.get_data(as_text=True)
    save_index = updated_page_html.index("Save changes")
    restart_index = updated_page_html.index(
        'id="restart-orion-button-bottom"'
    )
    form_close_index = updated_page_html.index(
        "</form>", save_index
    )
    assert save_index < restart_index < form_close_index, (
        "The restart button should sit right next to Save changes, "
        "not at the top of the page"
    )
    save_button_index = updated_page_html.index(
        'id="setup-save-button"'
    )
    assert "hidden" in updated_page_html[
        save_button_index:save_button_index + 80
    ], "Save changes should start hidden right after a successful save"

    message_index = updated_page_html.index(
        "The local StreamGaffer profile was saved."
    )
    playback_heading_index = updated_page_html.index(
        "Playback timing and recovery"
    )
    assert playback_heading_index < message_index < save_index, (
        "The save confirmation message should sit down with the "
        "Save/Restart buttons, not stranded at the top of the page"
    )

    print(
        "✓ The save confirmation message sits with the buttons at the "
        "bottom, not left behind at the top of the page"
    )
    assert 'data-auto-dismiss' not in updated_page_html, (
        "A plain save confirmation should not auto-dismiss - only the "
        "post-restart confirmation should"
    )

    restarted_page = client.get(
        "/setup?setup_status=restarted&setup_message=Settings+confirmed."
    ).get_data(as_text=True)
    assert 'data-auto-dismiss="true"' in restarted_page
    assert "Settings confirmed." in restarted_page
    assert 'id="restart-orion-button-bottom"' not in restarted_page
    save_hidden_index = restarted_page.index('id="setup-save-button"')
    assert "hidden" not in restarted_page[
        save_hidden_index:save_hidden_index + 80
    ], "Save changes should be visible again on a plain page load"

    print(
        "✓ Save changes hides itself right after saving and the "
        "post-restart confirmation auto-dismisses, without bringing "
        "the restart button back"
    )

    second_data = dict(setup_data)
    second_data["display_name"] = "Office monitor"
    second_data["monitor_id"] = "MONITOR-OFFICE"
    second = client.post("/setup/save", data=second_data)

    assert second.status_code == 302
    second_profile_id = manager.saved["media"][
        "active_display_profile_id"
    ]
    assert second_profile_id != first_profile_id
    assert len(manager.saved["media"]["display_profiles"]) == 2

    unavailable_page = client.get("/setup").get_data(as_text=True)
    assert "Office monitor (currently unavailable)" in unavailable_page
    unavailable_option = unavailable_page.split(
        'value="MONITOR-OFFICE"',
        1,
    )[1].split(">", 1)[0]
    assert "selected" in unavailable_option

    print("✓ Disconnected saved screens remain selected without guessing")

    deleted = client.post(
        "/setup/save",
        data={
            "token": routes.settings_management_token,
            "setup_action": "delete_display_profile",
            "display_profile_id": first_profile_id,
        },
    )

    assert deleted.status_code == 302
    assert [
        profile["id"]
        for profile in manager.saved["media"]["display_profiles"]
    ] == [second_profile_id]

    active_delete = client.post(
        "/setup/save",
        data={
            "token": routes.settings_management_token,
            "setup_action": "delete_display_profile",
            "display_profile_id": second_profile_id,
        },
        follow_redirects=True,
    )

    assert active_delete.status_code == 200
    assert "before deleting the active one" in (
        active_delete.get_data(as_text=True)
    )

    print("✓ Display profiles can be created, updated and safely deleted")

    export_denied = client.post(
        "/settings/profile/export"
    )
    assert export_denied.status_code == 403

    exported = client.post(
        "/settings/profile/export",
        data={"token": routes.settings_management_token},
    )

    assert exported.status_code == 200
    assert exported.mimetype == "application/json"
    assert (
        "orion-profile.json"
        in exported.headers["Content-Disposition"]
    )
    assert "no-store" in exported.headers["Cache-Control"]

    print("✓ Profile export is secured and non-cacheable")

    imported = client.post(
        "/settings/profile/import",
        data={
            "token": routes.settings_management_token,
            "profile": (
                io.BytesIO(b'{"version": 1}'),
                "orion-profile.json",
            ),
        },
        content_type="multipart/form-data",
    )

    assert imported.status_code == 302
    assert manager.imported == b'{"version": 1}'

    invalid = client.post(
        "/settings/profile/import",
        data={
            "token": routes.settings_management_token,
            "profile": (
                io.BytesIO(b"invalid"),
                "invalid.json",
            ),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )

    assert invalid.status_code == 200
    assert "not a valid StreamGaffer profile" in invalid.get_data(
        as_text=True
    )

    print("✓ Profile imports are secured and errors are explained")

    receiver_share_denied = client.post(
        "/setup/receiver/share/import",
        data={"snippet": "{}"},
    )
    assert receiver_share_denied.status_code == 403
    assert manager.imported_receiver_snippet is None

    receiver_share_applied = client.post(
        "/setup/receiver/share/import",
        data={
            "token": routes.settings_management_token,
            "snippet": '{"kind": "receiver"}',
        },
        follow_redirects=True,
    )
    assert receiver_share_applied.status_code == 200
    assert manager.imported_receiver_snippet == (
        '{"kind": "receiver"}'
    )
    applied_page_text = receiver_share_applied.get_data(as_text=True)
    assert "applied" in applied_page_text
    assert 'data-auto-dismiss="true"' in applied_page_text
    assert 'data-auto-dismiss-ms="5000"' in applied_page_text
    notice_start = applied_page_text.index('id="setup-notice"')
    notice_tag = applied_page_text[notice_start:notice_start + 300]
    assert "notice-success" in notice_tag
    assert "notice-error" not in notice_tag

    print(
        "✓ A successful shared-profile apply shows a green banner "
        "that fades itself out after 5 seconds, not one that sits "
        "there until the user dismisses it"
    )

    receiver_share_failed = client.post(
        "/setup/receiver/share/import",
        data={
            "token": routes.settings_management_token,
            "snippet": "invalid",
        },
        follow_redirects=True,
    )
    assert receiver_share_failed.status_code == 200
    failed_page_text = receiver_share_failed.get_data(as_text=True)
    assert "shared receiver profile" in failed_page_text
    assert 'data-auto-dismiss="true"' in failed_page_text
    assert 'data-auto-dismiss-ms="5000"' in failed_page_text
    failed_notice_start = failed_page_text.index('id="setup-notice"')
    failed_notice_tag = failed_page_text[
        failed_notice_start:failed_notice_start + 300
    ]
    assert "notice-error" in failed_notice_tag

    print(
        "✓ Applying a shared receiver profile is secured, and a "
        "rejected one explains why rather than pretending to work - "
        "and that red banner also fades itself out, not just the "
        "green success one"
    )

    setup_page_text = client.get("/setup").get_data(as_text=True)

    for import_id, apply_id in (
        ("receiver-share-import", "receiver-share-apply"),
        ("player-share-import", "player-share-apply"),
    ):
        textarea_start = setup_page_text.index(f'id="{import_id}"')
        textarea_tag = setup_page_text[
            textarea_start:setup_page_text.index(
                "</textarea>", textarea_start
            )
        ]
        assert 'name="snippet"' not in textarea_tag, (
            f"{import_id} must not have a name by default - it would "
            "be silently submitted (and silently ignored) by the "
            "page's main save button"
        )
        assert f'data-share-apply-for="{import_id}"' in setup_page_text
        assert f'id="{apply_id}"' in setup_page_text

    print(
        "✓ Both shared-profile import boxes have no form field name "
        "by default - only their own 'Apply shared settings' button "
        "gives them one, so the main save button can never silently "
        "submit whatever is typed in them"
    )

    for title in (
        "Share settings with other testers",
        "Receiver settings",
        "Player settings",
    ):
        heading_index = setup_page_text.index(title)
        details_open_index = setup_page_text.rindex(
            "<details", 0, heading_index
        )
        details_tag = setup_page_text[
            details_open_index:setup_page_text.index(
                ">", details_open_index
            )
        ]
        assert "data-no-remember" in details_tag, (
            f"{title!r} must opt out of the open-sections memory - "
            "it should always start collapsed on a fresh visit, "
            "never stay open just because it was open last time"
        )

    print(
        "✓ The tester-sharing panel and its two sub-sections are all "
        "excluded from the page's 'remember what was open' behaviour, "
        "so they always start collapsed rather than staying open "
        "indefinitely from an earlier visit"
    )

    player_share_denied = client.post(
        "/setup/player/share/import",
        data={"snippet": "{}"},
    )
    assert player_share_denied.status_code == 403
    assert manager.imported_player_snippet is None

    player_share_applied = client.post(
        "/setup/player/share/import",
        data={
            "token": routes.settings_management_token,
            "snippet": '{"kind": "player"}',
        },
        follow_redirects=True,
    )
    assert player_share_applied.status_code == 200
    assert manager.imported_player_snippet == '{"kind": "player"}'
    assert "applied" in player_share_applied.get_data(as_text=True)

    print(
        "✓ Applying a shared player profile is secured the same way"
    )

    restart_denied = client.post("/setup/restart", data={})
    assert restart_denied.status_code == 403
    assert restart_calls == {"signalled": 0, "spawned": 0}

    restart_response = client.post(
        "/setup/restart",
        data={"token": routes.settings_management_token},
    )

    assert restart_response.status_code == 200
    assert restart_calls == {"signalled": 1, "spawned": 1}
    assert lifecycle.window_kept_through_restart()
    restart_document = restart_response.get_json()
    assert (
        "restarting"
        in restart_document["status"]
    )
    assert "will reload automatically" in restart_document[
        "message"
    ]
    assert "refresh the page" not in restart_document[
        "message"
    ]
    assert restart_document["previous_instance"] == (
        routes.runtime_instance_id
    )

    instance_response = client.get("/runtime/instance")
    assert instance_response.status_code == 200
    assert instance_response.get_json() == {
        "instance": routes.runtime_instance_id,
    }
    assert instance_response.headers["Cache-Control"] == (
        "no-store, max-age=0"
    )

    remote_instance_response = client.get(
        "/runtime/instance",
        environ_base={"REMOTE_ADDR": "192.168.1.50"},
    )
    assert remote_instance_response.status_code == 403

    setup_source = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "api"
        / "templates"
        / "setup.html"
    ).read_text(encoding="utf-8")
    assert "window.location.replace(setupUrl)" in setup_source
    assert "state.instance !== previousInstance" in setup_source
    assert "home.runtime_instance_route" in setup_source
    assert "will reload automatically" in setup_source

    print(
        "✓ Restarting Orion from Setup requires the settings token "
        "and hands off to an independent helper"
    )

    class FakeTools:

        def __init__(self, available=True, open_result=None):

            self.opened = 0
            self._available = available
            self.result = open_result or {
                "ok": True,
                "message": "Tools folder opened.",
            }

        def available(self):

            return self._available

        def open_tools_folder(self):

            self.opened += 1
            return self.result

        def folder_paths(self):

            return {"view": "C:\\fake\\view", "command": "C:\\fake\\command"}

    original_tools = routes.spatial_audio_controller.tools

    try:

        routes.spatial_audio_controller.tools = FakeTools(available=True)
        detected = client.get("/setup/spatial-audio/tools-status")
        assert detected.status_code == 200
        assert detected.get_json() == {"available": True}
        assert detected.headers["Cache-Control"] == "no-store"

        routes.spatial_audio_controller.tools = FakeTools(available=False)
        missing = client.get("/setup/spatial-audio/tools-status")
        assert missing.get_json() == {"available": False}

    finally:

        routes.spatial_audio_controller.tools = original_tools

    print(
        "✓ The spatial-audio tools status can be re-checked live, "
        "with no token needed for this read-only check"
    )

    original_tools = routes.spatial_audio_controller.tools
    fake_tools = FakeTools()

    try:

        routes.spatial_audio_controller.tools = fake_tools

        denied = client.post(
            "/setup/tools-folder/open",
            data={"token": "wrong"},
        )
        assert denied.status_code == 403
        assert fake_tools.opened == 0

        opened = client.post(
            "/setup/tools-folder/open",
            data={"token": routes.settings_management_token},
        )
        assert opened.status_code == 302
        assert fake_tools.opened == 1
        assert "setup_status=opened" in opened.location

        opened_page = client.get(opened.location)
        opened_page_html = opened_page.get_data(as_text=True)
        assert "Tools folder opened." in opened_page_html
        assert 'id="restart-orion-button-bottom"' not in opened_page_html

        fake_tools.result = {
            "ok": False,
            "message": "StreamGaffer could not open the tools folder.",
        }
        failed = client.post(
            "/setup/tools-folder/open",
            data={"token": routes.settings_management_token},
        )
        assert "setup_status=failed" in failed.location

    finally:

        routes.spatial_audio_controller.tools = original_tools

    print(
        "✓ Opening the tools folder requires the settings token and "
        "reports success or failure plainly"
    )

    class FakeElevatedBridge:

        def __init__(self, setup_now_result=True, needs_setup_result=False):

            self.setup_now_result = setup_now_result
            self.needs_setup_result = needs_setup_result
            self.setup_now_calls = 0

        def setup_now(self):

            self.setup_now_calls += 1
            return self.setup_now_result

        def needs_setup(self):

            return self.needs_setup_result

    original_shared_elevated_bridge = routes.shared_elevated_bridge

    try:
        denied_bridge = FakeElevatedBridge()
        routes.shared_elevated_bridge = lambda: denied_bridge

        denied = client.post(
            "/setup/mpv-bridge/enable",
            data={"token": "wrong"},
        )
        assert denied.status_code == 403
        assert denied_bridge.setup_now_calls == 0

        granted_bridge = FakeElevatedBridge(setup_now_result=True)
        routes.shared_elevated_bridge = lambda: granted_bridge

        granted = client.post(
            "/setup/mpv-bridge/enable",
            data={"token": routes.settings_management_token},
        )
        assert granted.status_code == 302
        assert granted_bridge.setup_now_calls == 1
        assert "setup_status=opened" in granted.location

        granted_page = client.get(granted.location)
        granted_page_html = granted_page.get_data(as_text=True)
        assert "Stremio/mpv detection is turned on." in granted_page_html

        declined_bridge = FakeElevatedBridge(
            setup_now_result=False, needs_setup_result=True
        )
        routes.shared_elevated_bridge = lambda: declined_bridge

        declined = client.post(
            "/setup/mpv-bridge/enable",
            data={"token": routes.settings_management_token},
        )
        assert "setup_status=failed" in declined.location

        already_bridge = FakeElevatedBridge(
            setup_now_result=False, needs_setup_result=False
        )
        routes.shared_elevated_bridge = lambda: already_bridge

        already = client.post(
            "/setup/mpv-bridge/enable",
            data={"token": routes.settings_management_token},
        )
        assert "setup_status=current" in already.location

    finally:

        routes.shared_elevated_bridge = original_shared_elevated_bridge

    print(
        "✓ Enabling Stremio/mpv detection requires the settings token, "
        "triggers the one explicit elevation, and reports granted, "
        "declined/cooldown, or already-on plainly - never silently"
    )

    original_open_m3u_player_picker = routes.open_m3u_player_picker
    picker_calls = []

    try:
        def fake_picker(user_data_root, runner=None):
            picker_calls.append(user_data_root)

        routes.open_m3u_player_picker = fake_picker

        denied_picker = client.post(
            "/setup/stremio-player/choose-windows-association",
            data={"token": "wrong"},
        )
        assert denied_picker.status_code == 403
        assert picker_calls == []

        opened_picker = client.post(
            "/setup/stremio-player/choose-windows-association",
            data={"token": routes.settings_management_token},
        )
        assert opened_picker.status_code == 302
        assert picker_calls == [routes.local_configuration.user_data_root]
        assert "setup_status=opened" in opened_picker.location

        opened_picker_page = client.get(opened_picker.location)
        opened_picker_html = opened_picker_page.get_data(as_text=True)
        assert "Open with" in opened_picker_html

        def failing_picker(user_data_root, runner=None):
            raise routes.FileAssociationPickerError(
                "StreamGaffer could not open Windows' player picker."
            )

        routes.open_m3u_player_picker = failing_picker

        failed_picker = client.post(
            "/setup/stremio-player/choose-windows-association",
            data={"token": routes.settings_management_token},
        )
        assert "setup_status=failed" in failed_picker.location

    finally:

        routes.open_m3u_player_picker = original_open_m3u_player_picker

    print(
        "✓ Choosing Stremio's player in Windows requires the settings "
        "token and opens the real Windows \"Open with\" dialog rather "
        "than writing the file-association registry itself, reporting "
        "a launch failure plainly rather than pretending it worked"
    )

    class FakeDetectAdapter:

        def __init__(self, status=None, error=None):

            self.status_result = status
            self.error = error

        def status(self):

            if self.error is not None:
                raise self.error

            return self.status_result

    class FakeReceiverManagerForDetect:

        def __init__(self, adapter=None, configuration_error=None):

            self.adapter_instance = adapter
            self.configuration_error = configuration_error
            self.calls = []

        @staticmethod
        def validate_configuration(adapter_id, host):

            selected = str(adapter_id or "none").strip()

            if selected == "none":
                return "none", ""

            return selected, str(host or "").strip()

        def adapter(self, adapter_id, host):

            self.calls.append((adapter_id, host))

            if self.configuration_error is not None:
                raise self.configuration_error

            return self.adapter_instance

    detect_capabilities = ReceiverCapabilities(
        power=True,
        selected_input=True,
        volume=True,
        mute=True,
        sound_mode=True,
        signal_format=False,
        control=True,
    )

    fake_detect_manager = FakeReceiverManagerForDetect(
        adapter=FakeDetectAdapter(
            status=ReceiverStatus(
                adapter="denon_marantz",
                name="Denon / Marantz",
                host="192.168.1.50",
                available=True,
                capabilities=detect_capabilities,
                selected_input="AUX1",
            )
        )
    )
    routes.receiver_manager = fake_detect_manager

    def detect_input(adapter, host, token=routes.settings_management_token):

        data = {"receiver_adapter": adapter, "receiver_host": host}

        if token is not None:
            data["token"] = token

        return client.post("/setup/receiver-input-check", data=data)

    # The check opens a connection to the typed address, so it needs the
    # Setup token and must not be reachable as a plain GET (an <img> tag
    # on any web page could trigger that).
    assert client.get(
        "/setup/receiver-input-check"
        "?receiver_adapter=denon_marantz&receiver_host=192.168.1.50"
        f"&token={routes.settings_management_token}"
    ).status_code == 405
    assert detect_input(
        "denon_marantz", "192.168.1.50", token=None
    ).status_code == 403
    assert detect_input(
        "denon_marantz", "192.168.1.50", token="wrong"
    ).status_code == 403
    assert detect_input(
        "denon_marantz", "192.168.1.50", token="caf\u00e9"
    ).status_code == 403
    assert fake_detect_manager.calls == []

    detected = detect_input("denon_marantz", "192.168.1.50")
    assert detected.status_code == 200
    assert detected.get_json() == {"selected_input": "AUX1"}
    assert fake_detect_manager.calls == [("denon_marantz", "192.168.1.50")]

    no_selection = detect_input("none", "")
    assert "error" in no_selection.get_json()

    fake_detect_manager.adapter_instance = FakeDetectAdapter(
        error=ReceiverUnavailableError(
            "The receiver did not answer StreamGaffer's read-only "
            "status request."
        )
    )
    unreachable = detect_input("denon_marantz", "192.168.1.50")
    assert unreachable.status_code == 200
    assert "error" in unreachable.get_json()

    fake_detect_manager.configuration_error = ReceiverConfigurationError(
        "The selected receiver family is not supported."
    )
    unsupported = detect_input("made-up", "192.168.1.50")
    assert "error" in unsupported.get_json()

    print(
        "✓ The wizard/Setup page can detect the receiver's current "
        "input live, and a failure is reported plainly rather than "
        "left blank silently"
    )

    class FakeAudioEndpoint:

        def __init__(self, name):

            self.name = name

    class FakeAudioOutputForDetect:

        def __init__(self, endpoint=None, raises=False):

            self.endpoint = endpoint
            self.raises = raises

        def default_endpoint(self):

            if self.raises:
                raise RuntimeError("No default audio endpoint.")

            return self.endpoint

    routes.WindowsAudioOutput = lambda: FakeAudioOutputForDetect(
        endpoint=FakeAudioEndpoint("DENON-AVR")
    )

    detected_audio = client.get("/setup/audio-output-check")
    assert detected_audio.status_code == 200
    assert detected_audio.get_json() == {"name": "DENON-AVR"}

    routes.WindowsAudioOutput = lambda: FakeAudioOutputForDetect(
        raises=True
    )
    failed_audio = client.get("/setup/audio-output-check")
    assert failed_audio.status_code == 200
    assert "error" in failed_audio.get_json()

    print(
        "✓ The wizard/Setup page can detect the current Windows audio "
        "output device name live"
    )

    # Only players found on this PC show their settings. A player that is
    # not installed keeps its card in the page (hidden), so saving Setup
    # never wipes values it holds.
    import tempfile

    from app.player_detection import PlayerDetector, PlayerLocationStore

    with tempfile.TemporaryDirectory() as raw_root:
        program_files = Path(raw_root) / "Program Files"
        (program_files / "MPC-HC").mkdir(parents=True)
        (program_files / "MPC-HC" / "mpc-hc64.exe").write_bytes(b"x")

        original_detector = routes.player_detector
        routes.player_detector = PlayerDetector(
            store=PlayerLocationStore(Path(raw_root) / "locations.json"),
            environment={"ProgramFiles": str(program_files)},
            registry=False,
            which=lambda name: None,
            drives=[],
        )

        try:
            detected_page = client.get("/setup").get_data(as_text=True)
        finally:
            routes.player_detector = original_detector

    assert 'data-detect-players-open' in detected_page
    assert 'id="player-detect-panel"' in detected_page
    assert 'class="player-card"' in detected_page or (
        'class="player-card not-installed"' in detected_page
    )
    assert 'class="player-card"' in detected_page  # MPC-HC is installed
    assert detected_page.count('class="player-card not-installed"') >= 3
    # The media-server section comes after the players that are here, and
    # the external-player hint no longer talks about mpv (test PC, 6
    # October 2026).
    assert detected_page.index("Media servers (Jellyfin") > detected_page.index(
        "Setup guide for MPC-HC"
    )
    assert "Not an mpv-specific" not in detected_page
    assert "Stremio can hand a video to an external player" in detected_page
    # Kodi and VLC can be on this PC or another one, and the page says so.
    assert 'Media servers (Jellyfin, Emby, Plex) and Kodi' in detected_page
    assert 'Kodi on another device' not in detected_page
    assert 'Kodi on this PC: type localhost:8080' in detected_page
    assert 'VLC on this PC: type localhost:8080' in detected_page
    # Hidden, not removed: the fields still post their saved values.
    assert 'name="vlc_host"' in detected_page
    assert 'name="mpc_be_port"' in detected_page
    print(
        "✓ Setup shows only the players found on this PC, keeps the others "
        "hidden but intact, and offers Detect players"
    )

finally:
    routes.setup_profile_manager = original_manager
    routes.DisplayAdapter = original_display
    routes.display_registry = original_display_registry
    routes.service_status.reload = original_reload
    routes.onboarding_assistant = original_onboarding
    routes.signal_runtime_stop = original_signal_stop
    routes.spawn_restart_helper = original_spawn_helper
    routes.schedule_runtime_stop = original_schedule_stop
    routes.receiver_manager = original_receiver_manager
    routes.WindowsAudioOutput = original_audio_output_class

# The "Network receiver monitoring and coordination" section starts closed like
# the other sections, even when a receiver adapter is saved (Richard, 8 October
# 2026: it opened itself every visit). Errors still open it via data-error-section.
from pathlib import Path as _Path
_setup_template = (_Path(__file__).resolve().parents[1] / "app" / "api" / "templates" / "setup.html").read_text(encoding="utf-8")
assert "receiver_adapter != 'none' %}open" not in _setup_template
print("✓ The receiver monitoring section no longer opens itself")
print()
print("✓ Orion setup page test passed")

