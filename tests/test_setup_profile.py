import json
import socket
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.local_configuration import LocalConfiguration
from app.setup_profile import (
    SetupProfileError,
    SetupProfileManager,
)


print("=" * 60)
print("SETUP PROFILE TEST")
print("=" * 60)
print()


class FakeSpatialAudioTools:

    def __init__(self, available=True):

        self.available_value = available

    def available(self):

        return self.available_value


PROFILE = {
    "version": 1,
    "media": {
        "display": {
            "name": "Cinema display",
            "desktop_refresh_rate": 120,
            "hdr": True,
            "resolution": "3840x2160",
            "television_adapter": "lg_webos",
            "television_host": "192.168.1.40",
            "monitor_id": "",
        },
        "display_profiles": [],
        "active_display_profile_id": "",
        "audio": {
            "receiver": "Living room AVR",
            "preferred_format": "Automatic",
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
            "mobile_api_enabled": False,
            "mobile_remote_control_enabled": False,
            "nuvio_audio_keepalive_enabled": False,
            "state_healing_enabled": True,
            "jellyfin_host": "",
            "jellyfin_device_name": "",
            "jellyfin_audio_passthrough": False,
            "emby_host": "",
            "emby_device_name": "",
            "emby_display_control": "streamgaffer",
            "plex_host": "",
            "plex_device_name": "",
            "kodi_host": "",
            "kodi_username": "",
            "mpv_ipc": "",
            "stremio_external_player": "mpc-hc",
            "vlc_host": "",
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


with TemporaryDirectory() as directory:

    root = Path(directory)
    configuration = LocalConfiguration(root)
    manager = SetupProfileManager(
        configuration=configuration,
        backup_root=root / "backups",
        spatial_audio_tools=FakeSpatialAudioTools(available=True),
    )

    backup = manager.save(PROFILE)

    assert manager.completed()
    assert manager.snapshot() == PROFILE
    assert backup.is_file()

    with zipfile.ZipFile(backup) as archive:
        names = set(archive.namelist())
        assert "profile/media.json" in names
        assert "profile/services.json" in names
        assert "profile/providers.json" in names

    print("✓ Valid profile saved, verified and backed up")

    adjustable = json.loads(json.dumps(PROFILE))
    adjustable["media"]["playback"].update({
        "episode_stop_grace_seconds": 75,
        "movie_stop_grace_seconds": 7,
        "unknown_stop_grace_seconds": 45,
    })
    validated = manager.validate(adjustable)
    assert validated["media"]["playback"]["episode_stop_grace_seconds"] == 75
    assert validated["media"]["playback"]["movie_stop_grace_seconds"] == 7
    assert validated["media"]["playback"]["unknown_stop_grace_seconds"] == 45

    for field in (
        "episode_stop_grace_seconds",
        "movie_stop_grace_seconds",
        "unknown_stop_grace_seconds",
    ):
        for invalid in (0, -1, 999, "2.5", "bad", True):
            rejected = json.loads(json.dumps(adjustable))
            rejected["media"]["playback"][field] = invalid
            try:
                manager.validate(rejected)
            except SetupProfileError as error:
                assert error.section == "Playback timing and recovery"
            else:
                raise AssertionError((field, invalid))

    print("✓ Grace waits are saved as bounded whole seconds")
    print(
        "✓ ...and name the Playback timing and recovery section "
        "the fix belongs in"
    )

    exported = manager.export_text()
    exported_data = json.loads(exported)

    assert exported_data == PROFILE
    assert "api_key" not in exported.casefold()
    assert "password" not in exported.casefold()

    print("✓ Export contains only the non-secret profile schema")

    legacy = json.loads(json.dumps(PROFILE))
    legacy["media"]["audio"].pop("receiver_adapter")
    legacy["media"]["audio"].pop("receiver_host")
    legacy["media"]["audio"].pop("spatial_control")
    legacy["media"]["audio"].pop("receiver_control")
    legacy["media"]["audio"].pop("receiver_power_control")
    legacy["media"]["audio"].pop("receiver_input_control")
    legacy["media"]["audio"].pop("receiver_input")
    legacy["media"]["audio"].pop("receiver_unmute_control")
    legacy["media"]["playback"].pop("state_healing_enabled")
    legacy["media"]["playback"].pop("nuvio_audio_keepalive_enabled")
    legacy["media"]["playback"].pop("network_access_enabled")
    legacy["media"]["playback"].pop("mobile_api_enabled")
    legacy["media"]["display"].pop("television_adapter")
    legacy["media"]["display"].pop("television_host")
    legacy.pop("provider_failover")
    migrated = manager.validate(legacy)

    assert migrated["media"]["audio"]["receiver_adapter"] == "none"
    assert migrated["media"]["audio"]["receiver_host"] == ""
    assert migrated["media"]["audio"]["spatial_control"] == "guided"
    assert migrated["media"]["audio"]["receiver_control"] == "observe"
    assert migrated["media"]["audio"]["receiver_power_control"] is False
    assert migrated["media"]["audio"]["receiver_input_control"] is False
    assert migrated["media"]["audio"]["receiver_input"] == ""
    assert migrated["media"]["audio"]["receiver_unmute_control"] is False
    assert migrated["media"]["playback"]["state_healing_enabled"] is False
    assert migrated["media"]["playback"]["nuvio_audio_keepalive_enabled"] is False
    assert migrated["media"]["playback"]["network_access_enabled"] is False
    assert migrated["media"]["playback"]["mobile_api_enabled"] is False
    assert migrated["media"]["display"]["television_adapter"] == "none"
    assert migrated["media"]["display"]["television_host"] == ""
    assert migrated["media"]["display_profiles"] == []
    assert migrated["media"]["active_display_profile_id"] == ""
    assert migrated["provider_failover"] == {
        "enabled": False,
        "preferred": "",
        "backup": "",
    }

    print("✓ Earlier profiles keep receiver networking disabled")

    # Profiles saved before Emby existed have no Emby fields; they
    # load as "not set", never as an error.
    before_emby = json.loads(json.dumps(PROFILE))
    before_emby["media"]["playback"].pop("emby_host")
    before_emby["media"]["playback"].pop("emby_device_name")
    before_emby["media"]["playback"].pop("emby_display_control")
    migrated_emby = manager.validate(before_emby)["media"]["playback"]

    assert migrated_emby["emby_host"] == ""
    assert migrated_emby["emby_device_name"] == ""
    assert migrated_emby["emby_display_control"] == "streamgaffer"

    with_emby = json.loads(json.dumps(PROFILE))
    with_emby["media"]["playback"]["emby_host"] = "192.168.1.55:8097"
    with_emby["media"]["playback"]["emby_device_name"] = "Chrome"
    kept_emby = manager.validate(with_emby)["media"]["playback"]

    assert kept_emby["emby_host"] == "192.168.1.55:8097"
    assert kept_emby["emby_device_name"] == "Chrome"

    with_emby["media"]["playback"]["emby_display_control"] = "emby"
    assert manager.validate(with_emby)["media"]["playback"][
        "emby_display_control"
    ] == "emby"
    for invalid_choice in ("automatic", "", None, True, []):
        invalid = json.loads(json.dumps(PROFILE))
        invalid["media"]["playback"][
            "emby_display_control"
        ] = invalid_choice
        try:
            manager.validate(invalid)
            raise AssertionError("An invalid Emby display owner was accepted")
        except SetupProfileError as error:
            assert "switches the display" in str(error)

    for bad_host in (
        "8.8.8.8:8096",
        "host/with?bad#chars",
    ):
        bad_emby = json.loads(json.dumps(PROFILE))
        bad_emby["media"]["playback"]["emby_host"] = bad_host

        try:
            manager.validate(bad_emby)
            raise AssertionError("A bad Emby address was accepted")
        except SetupProfileError as error:
            assert "Emby" in str(error)
            assert error.section == "Player connection settings"

    assert "Emby" in SetupProfileManager.SUPPORTED_PROVIDERS

    print("✓ The Emby address is saved, checked and optional")
    print(
        "✓ ...and names the Player connection settings section "
        "the fix belongs in"
    )

    # A player host name is resolved when saved - a name that points
    # at the internet could otherwise receive the stored key - but a
    # plain read of the saved profile never depends on DNS.
    dns_answers = {
        "media-box": ["192.168.1.50"],
        "media.attacker.example": ["8.8.8.8"],
    }

    def fake_getaddrinfo(host, *_args, **_kwargs):

        if host not in dns_answers:
            raise socket.gaierror(11001, "No such host is known.")

        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0))
            for address in dns_answers[host]
        ]

    with patch(
        "app.network_address.socket.getaddrinfo",
        side_effect=fake_getaddrinfo,
    ) as fake_dns:

        for field, port in (
            ("jellyfin_host", "8096"),
            ("emby_host", "8097"),
            ("plex_host", "32400"),
            ("kodi_host", "8080"),
            ("vlc_host", "8080"),
        ):
            before = manager.snapshot()
            public_name = json.loads(json.dumps(before))
            public_name["media"]["playback"][field] = (
                f"media.attacker.example:{port}"
            )

            try:
                manager.save(public_name)
                raise AssertionError(
                    f"{field} pointing at a public address was saved"
                )
            except SetupProfileError as error:
                assert "local network" in str(error)

            assert manager.snapshot() == before

            local_name = json.loads(json.dumps(before))
            local_name["media"]["playback"][field] = f"media-box:{port}"
            manager.save(local_name)

            assert manager.snapshot()["media"]["playback"][field] == (
                f"media-box:{port}"
            )

        # The saved name is later re-pointed at the internet: reading
        # the profile still works, with no lookup at all...
        dns_answers["media-box"] = ["8.8.8.8"]
        fake_dns.reset_mock()

        assert manager.snapshot()["media"]["playback"]["vlc_host"] == (
            "media-box:8080"
        )
        assert fake_dns.call_count == 0

        # ...but saving it again is refused until it's corrected.
        try:
            manager.save(manager.snapshot())
            raise AssertionError("A re-pointed host name was saved")
        except SetupProfileError as error:
            assert "local network" in str(error)

        manager.save(PROFILE)

    assert manager.snapshot() == PROFILE

    print(
        "✓ Player host names are resolved when saved, and refused if "
        "they point outside the local network"
    )

    before_mpc_hc = json.loads(json.dumps(PROFILE))
    before_mpc_hc["media"]["playback"].pop("mpc_hc_port")
    before_mpc_hc["media"]["playback"].pop(
        "mpc_hc_display_refresh_managed"
    )
    before_mpc_hc["media"]["playback"].pop(
        "mpc_hc_audio_passthrough"
    )
    migrated_mpc_hc = manager.validate(before_mpc_hc)[
        "media"
    ]["playback"]

    assert migrated_mpc_hc["mpc_hc_port"] == 13579
    assert migrated_mpc_hc[
        "mpc_hc_display_refresh_managed"
    ] is False
    assert migrated_mpc_hc["mpc_hc_audio_passthrough"] is False

    configured_mpc_hc = json.loads(json.dumps(PROFILE))
    configured_mpc_hc["media"]["playback"].update(
        {
            "mpc_hc_port": 24680,
            "mpc_hc_display_refresh_managed": True,
            "mpc_hc_audio_passthrough": True,
        }
    )
    kept_mpc_hc = manager.validate(configured_mpc_hc)[
        "media"
    ]["playback"]

    assert kept_mpc_hc["mpc_hc_port"] == 24680
    assert kept_mpc_hc[
        "mpc_hc_display_refresh_managed"
    ] is True
    assert kept_mpc_hc["mpc_hc_audio_passthrough"] is True
    assert "MPC-HC" in SetupProfileManager.SUPPORTED_PROVIDERS

    print("✓ MPC-HC's local port and ownership choices are saved safely")

    before_mpc_be = json.loads(json.dumps(PROFILE))
    before_mpc_be["media"]["playback"].pop("mpc_be_port")
    before_mpc_be["media"]["playback"].pop(
        "mpc_be_display_refresh_managed"
    )
    before_mpc_be["media"]["playback"].pop(
        "mpc_be_audio_passthrough"
    )
    migrated_mpc_be = manager.validate(before_mpc_be)[
        "media"
    ]["playback"]

    assert migrated_mpc_be["mpc_be_port"] == 13579
    assert migrated_mpc_be[
        "mpc_be_display_refresh_managed"
    ] is False
    assert migrated_mpc_be["mpc_be_audio_passthrough"] is False

    configured_mpc_be = json.loads(json.dumps(PROFILE))
    configured_mpc_be["media"]["playback"].update(
        {
            "mpc_be_port": 24681,
            "mpc_be_display_refresh_managed": True,
            "mpc_be_audio_passthrough": True,
        }
    )
    kept_mpc_be = manager.validate(configured_mpc_be)[
        "media"
    ]["playback"]

    assert kept_mpc_be["mpc_be_port"] == 24681
    assert kept_mpc_be[
        "mpc_be_display_refresh_managed"
    ] is True
    assert kept_mpc_be["mpc_be_audio_passthrough"] is True
    assert "MPC-BE" in SetupProfileManager.SUPPORTED_PROVIDERS

    print("✓ MPC-BE's local port and ownership choices are saved safely")

    before_potplayer = json.loads(json.dumps(PROFILE))
    before_potplayer["media"]["playback"].pop(
        "potplayer_display_refresh_managed"
    )
    before_potplayer["media"]["playback"].pop(
        "potplayer_audio_passthrough"
    )
    migrated_potplayer = manager.validate(before_potplayer)[
        "media"
    ]["playback"]
    assert migrated_potplayer["potplayer_display_refresh_managed"] is False
    assert migrated_potplayer["potplayer_audio_passthrough"] is False

    configured_potplayer = json.loads(json.dumps(PROFILE))
    configured_potplayer["media"]["playback"].update(
        {
            "potplayer_display_refresh_managed": True,
            "potplayer_audio_passthrough": True,
        }
    )
    kept_potplayer = manager.validate(configured_potplayer)[
        "media"
    ]["playback"]
    assert kept_potplayer["potplayer_display_refresh_managed"] is True
    assert kept_potplayer["potplayer_audio_passthrough"] is True
    assert "PotPlayer" in SetupProfileManager.SUPPORTED_PROVIDERS
    print("✓ PotPlayer ownership choices migrate off and save explicitly")

    # Found live 2026-10-01: this field (added in #259) was accepted by
    # routes.py/setup.html but never added to the canonical playback
    # dict below, so every save silently dropped it - Richard's choice
    # kept reverting to mpv no matter how many times he saved. The
    # PROFILE fixture's own round-trip assertion above already covers
    # the base case; these two cover the field directly.
    configured_stremio_player = json.loads(json.dumps(PROFILE))
    configured_stremio_player["media"]["playback"][
        "stremio_external_player"
    ] = "mpc-be"
    kept_stremio_player = manager.validate(configured_stremio_player)[
        "media"
    ]["playback"]
    assert kept_stremio_player["stremio_external_player"] == "mpc-be"

    missing_stremio_player = json.loads(json.dumps(PROFILE))
    missing_stremio_player["media"]["playback"].pop(
        "stremio_external_player"
    )
    defaulted_stremio_player = manager.validate(missing_stremio_player)[
        "media"
    ]["playback"]
    assert defaulted_stremio_player["stremio_external_player"] == "mpv"

    invalid_stremio_player = json.loads(json.dumps(PROFILE))
    invalid_stremio_player["media"]["playback"][
        "stremio_external_player"
    ] = "not-a-real-choice"
    invalid_defaulted_stremio_player = manager.validate(
        invalid_stremio_player
    )["media"]["playback"]
    assert (
        invalid_defaulted_stremio_player["stremio_external_player"]
        == "mpv"
    )

    print(
        "✓ Stremio's external player choice actually survives a save - "
        "a real, saved choice round-trips, and a missing or invalid "
        "value falls back to mpv rather than breaking the save"
    )

    enabled_failover = json.loads(json.dumps(PROFILE))
    enabled_failover["providers"] = [
        "AIOStreams",
        "UsenetStreamer",
    ]
    enabled_failover["provider_failover"]["enabled"] = True
    validated_failover = manager.validate(enabled_failover)

    assert validated_failover["provider_failover"]["preferred"] == (
        "AIOStreams"
    )

    invalid_failover = json.loads(json.dumps(enabled_failover))
    invalid_failover["provider_failover"]["backup"] = "AIOStreams"

    try:
        manager.validate(invalid_failover)
        raise AssertionError("Duplicate failover providers were accepted")
    except SetupProfileError as error:
        assert "different" in str(error)
        # Provider failover spans both the Playback monitoring checkboxes
        # and the Player connection settings preferred/backup selects -
        # genuinely cross-cutting, so it deliberately names no section
        # rather than guessing which one to highlight.
        assert error.section is None

    print("✓ Provider failover requires two enabled, distinct providers")
    print(
        "✓ ...and deliberately names no section, since it spans more "
        "than one"
    )

    receiver_disabled = json.loads(json.dumps(PROFILE))
    receiver_disabled["media"]["audio"]["receiver_adapter"] = "none"
    receiver_disabled["media"]["audio"]["receiver_host"] = ""
    receiver_disabled["media"]["audio"]["receiver_control"] = "observe"
    disabled = manager.validate(receiver_disabled)["media"]["audio"]

    assert disabled["receiver_power_control"] is False
    assert disabled["receiver_input_control"] is False
    assert disabled["receiver_input"] == ""
    assert disabled["receiver_unmute_control"] is False

    print("✓ Disabling a receiver clears stale automatic actions")

    from app.receivers.manager import ReceiverManager
    from app.receivers.models import ReceiverCapabilities

    class ReducedCapabilityReceiver:

        adapter_id = "reduced_test_adapter"
        adapter_name = "Reduced Test Receiver"
        CAPABILITIES = ReceiverCapabilities(
            power=True,
            selected_input=False,
            volume=False,
            mute=False,
            sound_mode=True,
            signal_format=False,
            control=True,
        )

        @classmethod
        def validate_host(cls, value):
            return str(value or "").strip()

        @classmethod
        def validate_input(cls, value):
            return str(value or "").strip()

    ReceiverManager.ADAPTERS[
        ReducedCapabilityReceiver.adapter_id
    ] = ReducedCapabilityReceiver

    try:
        reduced = json.loads(json.dumps(PROFILE))
        reduced["media"]["audio"]["receiver_adapter"] = (
            ReducedCapabilityReceiver.adapter_id
        )
        reduced["media"]["audio"]["receiver_host"] = (
            "192.168.1.51"
        )
        validated = manager.validate(reduced)["media"]["audio"]

        # This adapter doesn't support selecting an input or muting -
        # those switches must never be saved as enabled, even though
        # the incoming profile asked for them, since they could never
        # actually do anything.
        assert validated["receiver_power_control"] is True
        assert validated["receiver_input_control"] is False
        assert validated["receiver_input"] == ""
        assert validated["receiver_unmute_control"] is False
    finally:
        ReceiverManager.ADAPTERS.pop(
            ReducedCapabilityReceiver.adapter_id,
            None,
        )

    print(
        "✓ Automatic actions a receiver's own adapter doesn't "
        "support are never saved as enabled"
    )

    invalid_spatial = json.loads(json.dumps(PROFILE))
    invalid_spatial["media"]["audio"]["spatial_control"] = "forced"

    try:
        manager.validate(invalid_spatial)
        raise AssertionError("Invalid spatial-audio control was accepted")
    except SetupProfileError as error:
        assert "spatial-audio" in str(error).casefold()
        assert error.section == "Windows spatial-audio switching"

    print("✓ Spatial-audio automation is explicitly allow-listed")
    print(
        "✓ ...and names the Windows spatial-audio switching section "
        "the fix belongs in"
    )

    tools_missing_manager = SetupProfileManager(
        configuration=configuration,
        backup_root=root / "backups",
        spatial_audio_tools=FakeSpatialAudioTools(available=False),
    )

    automatic_profile = json.loads(json.dumps(PROFILE))
    automatic_profile["media"]["audio"]["spatial_control"] = "automatic"

    try:
        tools_missing_manager.save(automatic_profile)
        raise AssertionError(
            "Automatic mode was saved without its required tools"
        )
    except SetupProfileError as error:
        assert "SoundVolumeView" in str(error)
        assert "Guided" in str(error)

    # A profile already saved as Automatic must still be readable even if
    # its tools later disappear - only a new save is refused, not every
    # read of the existing one.
    assert (
        tools_missing_manager.snapshot()["media"]["audio"][
            "spatial_control"
        ]
        == "automatic"
    )

    guided_profile = json.loads(json.dumps(PROFILE))
    guided_profile["media"]["audio"]["spatial_control"] = "guided"

    # Guided mode needs neither tool, regardless of what's installed.
    tools_missing_manager.save(guided_profile)
    assert (
        tools_missing_manager.snapshot()["media"]["audio"][
            "spatial_control"
        ]
        == "guided"
    )

    print(
        "✓ Automatic cannot be saved without its tools, but an existing "
        "saved profile still reads normally, and Guided always saves"
    )

    invalid_monitor = json.loads(json.dumps(PROFILE))
    invalid_monitor["media"]["display"]["monitor_id"] = "<script>"

    try:
        manager.validate(invalid_monitor)
        raise AssertionError("An invalid monitor identifier was accepted")
    except SetupProfileError as error:
        assert "display" in str(error).casefold()
        # "Display" is a top-level <details class="panel"> section, not
        # a nested <details class="advanced"> one - proves the section
        # naming also covers panel-level fields, not just advanced ones.
        assert error.section == "Display"

    selected_monitor = json.loads(json.dumps(PROFILE))
    selected_monitor["media"]["display"]["monitor_id"] = (
        r"\\?\DISPLAY#DON0070#5&14dde438&1&UID280#{e6f07b5f}"
    )
    validated_monitor = manager.validate(selected_monitor)

    assert validated_monitor["media"]["display"]["monitor_id"] == (
        selected_monitor["media"]["display"]["monitor_id"]
    )

    print("✓ A saved monitor identifier is validated and preserved")
    print(
        "✓ ...and names the Display panel section the fix belongs in"
    )

    invalid_television = json.loads(json.dumps(PROFILE))
    invalid_television["media"]["display"]["television_adapter"] = (
        "lg_webos"
    )
    invalid_television["media"]["display"]["television_host"] = (
        "8.8.8.8"
    )

    try:
        manager.validate(invalid_television)
        raise AssertionError(
            "A public television address was accepted"
        )
    except SetupProfileError as error:
        assert "local network" in str(error).casefold()
        assert error.section == "Read-only television monitoring"

    print(
        "✓ Television monitoring is restricted to local addresses, "
        "and names the Read-only television monitoring section"
    )

    profiled = json.loads(json.dumps(PROFILE))
    saved_display = {
        "id": "living-room",
        **profiled["media"]["display"],
    }
    profiled["media"]["display_profiles"] = [saved_display]
    profiled["media"]["active_display_profile_id"] = "living-room"
    validated_profiles = manager.validate(profiled)

    assert validated_profiles["media"]["display_profiles"] == [
        saved_display
    ]
    assert validated_profiles["media"][
        "active_display_profile_id"
    ] == "living-room"

    manager.save(profiled)
    exported_profiles = json.loads(manager.export_text())
    assert exported_profiles["media"]["display_profiles"] == [
        saved_display
    ]

    mismatched = json.loads(json.dumps(profiled))
    mismatched["media"]["display"]["resolution"] = "1920x1080"

    try:
        manager.validate(mismatched)
        raise AssertionError("A mismatched active display was accepted")
    except SetupProfileError as error:
        assert "do not match" in str(error).casefold()

    duplicate_name = json.loads(json.dumps(profiled))
    duplicate_name["media"]["display_profiles"].append(
        {
            "id": "living-room-copy",
            **profiled["media"]["display"],
        }
    )

    try:
        manager.validate(duplicate_name)
        raise AssertionError("A duplicate display profile name was accepted")
    except SetupProfileError as error:
        assert "names must be unique" in str(error).casefold()

    too_many = json.loads(json.dumps(PROFILE))
    too_many["media"]["display_profiles"] = [
        {
            "id": f"display-{index}",
            **{
                **too_many["media"]["display"],
                "name": f"Display {index}",
            },
        }
        for index in range(17)
    ]

    try:
        manager.validate(too_many)
        raise AssertionError("Too many display profiles were accepted")
    except SetupProfileError as error:
        assert "up to 16" in str(error).casefold()

    print("✓ Saved display profiles are bounded and internally consistent")

    invalid_healing = json.loads(json.dumps(PROFILE))
    invalid_healing["media"]["playback"][
        "state_healing_enabled"
    ] = "yes"

    try:
        manager.validate(invalid_healing)
        raise AssertionError("A non-boolean self-healing opt-in was accepted")
    except SetupProfileError as error:
        assert "switches" in str(error).casefold()

    invalid_keepalive = json.loads(json.dumps(PROFILE))
    invalid_keepalive["media"]["playback"][
        "nuvio_audio_keepalive_enabled"
    ] = "yes"

    try:
        manager.validate(invalid_keepalive)
        raise AssertionError("A non-boolean Nuvio audio opt-in was accepted")
    except SetupProfileError as error:
        assert "switches" in str(error).casefold()

    print("✓ Bounded self-healing requires an explicit boolean opt-in")

    invalid_network_access = json.loads(json.dumps(PROFILE))
    invalid_network_access["media"]["playback"][
        "network_access_enabled"
    ] = "yes"

    try:
        manager.validate(invalid_network_access)
        raise AssertionError(
            "A non-boolean network access opt-in was accepted"
        )
    except SetupProfileError as error:
        assert "switches" in str(error).casefold()

    enabled_network_access = json.loads(json.dumps(PROFILE))
    enabled_network_access["media"]["playback"][
        "network_access_enabled"
    ] = True
    kept_network_access = manager.validate(enabled_network_access)[
        "media"
    ]["playback"]["network_access_enabled"]

    assert kept_network_access is True

    print(
        "✓ Network access is off by default and requires an explicit "
        "boolean opt-in"
    )

    invalid_mobile_api = json.loads(json.dumps(PROFILE))
    invalid_mobile_api["media"]["playback"]["mobile_api_enabled"] = "yes"

    try:
        manager.validate(invalid_mobile_api)
        raise AssertionError("A non-boolean mobile API opt-in was accepted")
    except SetupProfileError as error:
        assert "switches" in str(error).casefold()

    mobile_api_without_network_access = json.loads(json.dumps(PROFILE))
    mobile_api_without_network_access["media"]["playback"][
        "network_access_enabled"
    ] = False
    mobile_api_without_network_access["media"]["playback"][
        "mobile_api_enabled"
    ] = True

    try:
        manager.validate(mobile_api_without_network_access)
        raise AssertionError(
            "Mobile API access was accepted without network access"
        )
    except SetupProfileError as error:
        assert "network access" in str(error).casefold()

    enabled_mobile_api = json.loads(json.dumps(PROFILE))
    enabled_mobile_api["media"]["playback"]["network_access_enabled"] = True
    enabled_mobile_api["media"]["playback"]["mobile_api_enabled"] = True
    kept_mobile_api = manager.validate(enabled_mobile_api)["media"][
        "playback"
    ]["mobile_api_enabled"]

    assert kept_mobile_api is True

    print(
        "✓ The mobile app API is off by default, needs an explicit "
        "boolean opt-in, and requires network access to already be on"
    )

    # ---- The phone's remote control has its own switch ----------------

    def remote_control(profile):
        return manager.validate(profile)["media"]["playback"][
            "mobile_remote_control_enabled"
        ]

    # A profile saved before the switch existed has no value for it.
    before_switch = json.loads(json.dumps(enabled_mobile_api))
    before_switch["media"]["playback"].pop("mobile_remote_control_enabled")

    assert remote_control(before_switch) is False
    assert remote_control(enabled_mobile_api) is False

    remote_on = json.loads(json.dumps(enabled_mobile_api))
    remote_on["media"]["playback"]["mobile_remote_control_enabled"] = True

    assert remote_control(remote_on) is True

    # On while the mobile app itself is off is harmless, not an error:
    # the routes are already closed by the mobile app's own switch.
    remote_without_app = json.loads(json.dumps(PROFILE))
    remote_without_app["media"]["playback"][
        "mobile_remote_control_enabled"
    ] = True

    assert remote_control(remote_without_app) is True

    invalid_remote = json.loads(json.dumps(PROFILE))
    invalid_remote["media"]["playback"][
        "mobile_remote_control_enabled"
    ] = "yes"

    try:
        manager.validate(invalid_remote)
    except SetupProfileError as error:
        assert "invalid switches" in str(error)
    else:
        raise AssertionError("A non-boolean switch must be refused")

    print(
        "✓ Letting the phone control the PC's screen is its own "
        "switch, off unless turned on - including for every profile "
        "saved before the switch existed"
    )

    invalid_coordination = json.loads(json.dumps(PROFILE))
    invalid_coordination["media"]["audio"]["receiver_control"] = "forced"

    try:
        manager.validate(invalid_coordination)
        raise AssertionError("Invalid AVR coordination mode was accepted")
    except SetupProfileError as error:
        assert "coordination mode" in str(error).casefold()
        assert (
            error.section
            == "Network receiver monitoring and coordination"
        )

    no_actions = json.loads(json.dumps(PROFILE))
    no_actions["media"]["audio"]["receiver_power_control"] = False
    no_actions["media"]["audio"]["receiver_input_control"] = False
    no_actions["media"]["audio"]["receiver_unmute_control"] = False

    try:
        manager.validate(no_actions)
        raise AssertionError("Automatic AVR mode without actions was accepted")
    except SetupProfileError as error:
        assert "at least one" in str(error).casefold()
        assert (
            error.section
            == "Network receiver monitoring and coordination"
        )

    print("✓ AVR coordination requires explicit safe actions")
    print(
        "✓ ...and names the exact Setup section the fix belongs in"
    )

    unsafe_receiver = json.loads(json.dumps(PROFILE))
    unsafe_receiver["media"]["audio"]["receiver_host"] = "example.com"

    try:
        manager.validate(unsafe_receiver)
        raise AssertionError("Public receiver address was accepted")
    except SetupProfileError as error:
        assert "local network" in str(error).casefold()

    print("✓ Receiver monitoring is restricted to local addresses")

    blank_player = json.loads(json.dumps(PROFILE))
    blank_player["media"]["playback"]["player"] = ""

    try:
        manager.validate(blank_player)
        raise AssertionError("A blank playback application was accepted")
    except SetupProfileError as error:
        assert "required" in str(error).casefold()
        assert error.section == "Playback application and receiver"

    blank_receiver = json.loads(json.dumps(PROFILE))
    blank_receiver["media"]["audio"]["receiver"] = ""

    try:
        manager.validate(blank_receiver)
        raise AssertionError("A blank audio receiver name was accepted")
    except SetupProfileError as error:
        assert "required" in str(error).casefold()
        assert error.section == "Playback application and receiver"

    print(
        "✓ The playback application and receiver name are required, "
        "and name the Playback application and receiver section"
    )

    unsupported_provider = json.loads(json.dumps(PROFILE))
    unsupported_provider["providers"] = ["NotARealConnection"]

    try:
        manager.validate(unsupported_provider)
        raise AssertionError(
            "An unsupported playback connection was accepted"
        )
    except SetupProfileError as error:
        assert "not supported" in str(error).casefold()
        assert error.section == "Playback monitoring"

    print(
        "✓ Playback monitoring only accepts supported connections, "
        "and names the Playback monitoring section"
    )

    imported = json.loads(exported)
    imported["media"]["display"]["name"] = "Imported display"
    imported["private"] = {"api_key": "must-not-be-used"}

    manager.import_bytes(
        json.dumps(imported).encode("utf-8")
    )

    assert manager.snapshot()["media"]["display"][
        "name"
    ] == "Imported display"
    assert "private" not in manager.snapshot()

    print("✓ Imported profiles are allow-listed and applied")

    original = manager.snapshot()
    invalid = json.loads(manager.export_text())
    invalid["services"].append(
        dict(invalid["services"][0])
    )

    try:
        manager.import_bytes(
            json.dumps(invalid).encode("utf-8")
        )
        raise AssertionError("Duplicate service was accepted")
    except SetupProfileError as error:
        assert "duplicate" in str(error).casefold()

    assert manager.snapshot() == original

    print("✓ Invalid imports cannot alter the current profile")

    oversized = b"{" + (
        b"x" * manager.MAX_IMPORT_BYTES
    )

    try:
        manager.import_bytes(oversized)
        raise AssertionError("Oversized profile was accepted")
    except SetupProfileError as error:
        assert "256 KB" in str(error)

    print("✓ Oversized profile imports are rejected")

    unsupported_version = json.loads(json.dumps(PROFILE))
    unsupported_version["version"] = 2

    try:
        manager.validate(unsupported_version)
        raise AssertionError("An unsupported profile version was accepted")
    except SetupProfileError as error:
        assert "version" in str(error).casefold()
        # A profile-shape problem like this isn't fixable by opening any
        # one Setup section, so it deliberately names none.
        assert error.section is None

    print(
        "✓ An unsupported profile version is rejected, naming no "
        "single section since it isn't one field's fault"
    )

    manager.save(PROFILE)

    receiver_snippet_text = manager.receiver_share_snippet()
    receiver_snippet = json.loads(receiver_snippet_text)

    assert receiver_snippet["kind"] == "receiver"
    assert receiver_snippet["adapter"] == "denon_marantz"
    assert receiver_snippet["settings"] == {
        "receiver_control": "automatic",
        "receiver_power_control": True,
        "receiver_input_control": True,
        "receiver_unmute_control": True,
    }
    assert "receiver_host" not in receiver_snippet_text
    assert "192.168.1.50" not in receiver_snippet_text
    assert "receiver_input" not in receiver_snippet["settings"]

    print(
        "✓ A shared receiver profile never includes the address or "
        "the input name, only the settings that describe how well "
        "this receiver model works"
    )

    changed = json.loads(json.dumps(PROFILE))
    changed["media"]["audio"]["receiver_power_control"] = False
    changed["media"]["audio"]["receiver_control"] = "observe"
    changed["media"]["audio"]["receiver_host"] = "192.168.1.99"
    manager.save(changed)

    matching_snippet = json.dumps(
        {
            "streamgaffer_device_profile": 1,
            "kind": "receiver",
            "adapter": "denon_marantz",
            "settings": {
                "receiver_control": "automatic",
                "receiver_power_control": True,
                "receiver_input_control": True,
                "receiver_unmute_control": True,
            },
        }
    )
    manager.apply_receiver_share_snippet(matching_snippet)

    applied = manager.snapshot()
    assert applied["media"]["audio"]["receiver_control"] == "automatic"
    assert applied["media"]["audio"]["receiver_power_control"] is True
    # The address is this PC's own network, not part of what was
    # shared - importing settings must never touch it.
    assert (
        applied["media"]["audio"]["receiver_host"] == "192.168.1.99"
    )

    print(
        "✓ Applying a shared receiver profile updates only the "
        "shared settings, leaving this PC's own address untouched"
    )

    manager.save(changed)

    mismatched_snippet = json.dumps(
        {
            "streamgaffer_device_profile": 1,
            "kind": "receiver",
            "adapter": "yamaha",
            "settings": {"receiver_control": "automatic"},
        }
    )

    try:
        manager.apply_receiver_share_snippet(mismatched_snippet)
        raise AssertionError(
            "A profile for a different receiver family was accepted"
        )
    except SetupProfileError as error:
        assert "Yamaha" in str(error) or "yamaha" in str(error)

    assert manager.snapshot()["media"]["audio"]["receiver_control"] == (
        "observe"
    )

    print(
        "✓ A shared profile for a different receiver family is "
        "refused, not silently applied over a mismatched setup"
    )

    capitalised_snippet = json.dumps(
        {
            "streamgaffer_device_profile": 1,
            "kind": "receiver",
            # A real, valid adapter id, just hand-typed with different
            # capitalisation - confirmed live 2026-09-30 that this used
            # to produce the wrong error entirely ("not supported"
            # instead of "wrong family, choose it first").
            "adapter": "Yamaha",
            "settings": {"receiver_control": "automatic"},
        }
    )

    try:
        manager.apply_receiver_share_snippet(capitalised_snippet)
        raise AssertionError(
            "A capitalised-but-valid adapter id was accepted despite "
            "the mismatch"
        )
    except SetupProfileError as error:
        assert "doesn't support" not in str(error)
        assert "Yamaha" in str(error) or "yamaha" in str(error)

    print(
        "✓ A hand-typed adapter id with different capitalisation "
        "(e.g. 'Yamaha' instead of 'yamaha') still matches correctly, "
        "rather than wrongly claiming the receiver family isn't "
        "supported at all"
    )

    for bad in (
        "not json at all",
        json.dumps({"kind": "receiver"}),
        json.dumps(
            {
                "streamgaffer_device_profile": 1,
                "kind": "receiver",
                "adapter": "denon_marantz",
                "settings": {"receiver_host": "192.168.1.1"},
            }
        ),
    ):
        try:
            manager.apply_receiver_share_snippet(bad)
            raise AssertionError(
                f"A malformed/unsafe snippet was accepted: {bad!r}"
            )
        except SetupProfileError:
            pass

    print(
        "✓ Malformed, wrong-shape and unsafe-key snippets (e.g. "
        "smuggling an address through 'settings') are all refused"
    )

    manager.save(PROFILE)

    try:
        manager.player_share_snippet("nuvio")
        raise AssertionError(
            "A player with no shareable settings was accepted"
        )
    except SetupProfileError:
        pass

    print(
        "✓ Requesting a shareable profile for a player that doesn't "
        "have one (e.g. Nuvio) is refused, not an empty snippet"
    )

    mpc_hc_snippet_text = manager.player_share_snippet("mpc_hc")
    mpc_hc_snippet = json.loads(mpc_hc_snippet_text)

    assert mpc_hc_snippet["kind"] == "player"
    assert mpc_hc_snippet["player"] == "mpc_hc"
    assert set(mpc_hc_snippet["settings"]) == {
        "mpc_hc_display_refresh_managed",
        "mpc_hc_audio_passthrough",
    }

    print(
        "✓ A shared MPC-HC profile carries only its own two "
        "ownership switches"
    )

    changed_player = json.loads(json.dumps(PROFILE))
    changed_player["media"]["playback"][
        "mpc_hc_display_refresh_managed"
    ] = True
    manager.save(changed_player)

    apply_mpc_hc = json.dumps(
        {
            "streamgaffer_device_profile": 1,
            "kind": "player",
            "player": "mpc_hc",
            "settings": {
                "mpc_hc_display_refresh_managed": False,
                "mpc_hc_audio_passthrough": True,
            },
        }
    )
    manager.apply_player_share_snippet(apply_mpc_hc)

    applied_player = manager.snapshot()
    assert (
        applied_player["media"]["playback"][
            "mpc_hc_display_refresh_managed"
        ]
        is False
    )
    assert (
        applied_player["media"]["playback"]["mpc_hc_audio_passthrough"]
        is True
    )
    # A different player's settings must never be touched by
    # applying MPC-HC's.
    assert (
        "mpc_be_display_refresh_managed"
        in applied_player["media"]["playback"]
    )

    print(
        "✓ Applying a shared player profile updates only that "
        "player's own switches"
    )

    try:
        manager.apply_player_share_snippet(
            json.dumps(
                {
                    "streamgaffer_device_profile": 1,
                    "kind": "player",
                    "player": "mpc_hc",
                    "settings": {"mpc_hc_port": 9999},
                }
            )
        )
        raise AssertionError(
            "A snippet trying to smuggle mpc_hc_port was accepted"
        )
    except SetupProfileError:
        pass

    print(
        "✓ A player snippet trying to include a setting outside its "
        "own shareable list (e.g. its connection port) is refused"
    )

print()
print("✓ Setup profile test passed")
