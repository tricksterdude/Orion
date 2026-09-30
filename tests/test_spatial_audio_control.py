import json
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory

from app.audio.spatial_control import (
    SoundVolumeTools,
    SpatialAudioController,
)


print("=" * 60)
print("SPATIAL AUDIO CONTROL TEST")
print("=" * 60)
print()


class FakeConfiguration:

    def __init__(self, mode="automatic"):

        self.mode = mode

    def read(self, kind):

        assert kind == "media"

        return {
            "audio": {
                "spatial_control": self.mode,
            }
        }


class FakeTools:

    def __init__(self, current_guid, switch_ok=True):

        self.current_guid = current_guid
        self.switch_ok = switch_ok
        self.changes = []

    def available(self):

        return True

    def default_multimedia_endpoint(self):

        return {
            "name": "2 - DENON-AVR",
            "device_id": "AMD Audio\\Device\\DENON\\Render",
            "spatial_guid": self.current_guid,
        }

    def endpoint(self, device_id):

        endpoint = self.default_multimedia_endpoint()
        assert endpoint["device_id"] == device_id
        return endpoint

    def set_spatial(self, device_id, spatial_guid):

        self.changes.append((device_id, spatial_guid))

        if self.switch_ok:

            self.current_guid = spatial_guid

        return self.switch_ok

    def wait_for_guid(self, expected_guid, device_id=None):

        return self.current_guid == expected_guid


DOLBY = SpatialAudioController.FORMAT_GUIDS["Dolby Atmos"]
DTS = SpatialAudioController.FORMAT_GUIDS["DTS:X"]
atmos = SimpleNamespace(immersive_audio="Dolby Atmos")


with TemporaryDirectory() as directory:

    checkpoint = Path(directory) / "audio_recovery.json"
    tools = FakeTools(DTS)
    controller = SpatialAudioController(
        configuration=FakeConfiguration(),
        tools=tools,
        checkpoint_path=checkpoint,
    )

    switched = controller.begin(atmos)

    assert switched["status"] == "switched"
    assert switched["changed"] is True
    assert tools.current_guid == DOLBY
    assert checkpoint.is_file()

    saved = json.loads(
        checkpoint.read_text(encoding="utf-8")
    )

    assert saved["previous_guid"] == DTS
    assert saved["target_guid"] == DOLBY

    transition = controller.transition(atmos)
    assert transition["status"] == "current"
    assert tools.current_guid == DOLBY
    assert checkpoint.is_file()

    ordinary = SimpleNamespace(immersive_audio=None)
    retained = controller.transition(ordinary)
    assert retained["status"] == "retained"
    assert tools.current_guid == DOLBY
    assert checkpoint.is_file()

    assert controller.restore() is True
    assert tools.current_guid == DTS
    assert not checkpoint.exists()

    print("✓ Spatial format retained safely across a title handover")
    print("✓ Spatial format checkpointed, switched, verified and restored")

    plain_tools = FakeTools(DTS)
    plain_controller = SpatialAudioController(
        configuration=FakeConfiguration(),
        tools=plain_tools,
        checkpoint_path=checkpoint,
    )
    assert plain_controller.begin(atmos)["changed"] is True
    released = plain_controller.transition(
        SimpleNamespace(immersive_audio=None, audio_codec="ac3"),
        release_plain=True,
    )
    assert released["status"] == "restored"
    assert released["changed"] is True
    assert plain_tools.current_guid == DTS
    assert not checkpoint.exists()
    print("✓ A plain track in the same film restores the saved sound format")

    current_tools = FakeTools(DOLBY)
    current_controller = SpatialAudioController(
        configuration=FakeConfiguration(),
        tools=current_tools,
        checkpoint_path=checkpoint,
    )

    current = current_controller.begin(atmos)

    assert current["status"] == "current"
    assert current_tools.changes == []
    assert not checkpoint.exists()

    guided_tools = FakeTools(DTS)
    guided = SpatialAudioController(
        configuration=FakeConfiguration("guided"),
        tools=guided_tools,
        checkpoint_path=checkpoint,
    ).begin(atmos)

    assert guided["status"] == "guided"
    assert guided_tools.changes == []

    print("✓ Guided mode and already-correct formats remain unchanged")

    same_target_tools = FakeTools(DOLBY)
    same_target_controller = SpatialAudioController(
        configuration=FakeConfiguration(),
        tools=same_target_tools,
        checkpoint_path=checkpoint,
    )
    same_track = same_target_controller.transition(
        SimpleNamespace(
            audio_codec="Dolby Digital Plus",
            immersive_audio="Dolby Atmos",
        ),
        release_plain=True,
    )
    assert same_track["status"] == "current"
    assert same_track["changed"] is True
    assert same_target_tools.changes == []

    unchanged_track = same_target_controller.transition(
        SimpleNamespace(
            audio_codec="Dolby TrueHD",
            immersive_audio="Dolby Atmos",
        ),
        release_plain=False,
    )
    assert unchanged_track["status"] == "current"
    assert unchanged_track["changed"] is False

    print(
        "✓ A different track mapping to the same Windows sound format "
        "still refreshes the HDMI audio link"
    )

    for codec in (
        "DTS",
        "DTS-HD",
        "DTS-HD Master Audio",
        "DTS-HD MA",
        "dca",
    ):
        assert SpatialAudioController.target_for(
            SimpleNamespace(audio_codec=codec, immersive_audio=None)
        ) == DTS

    for codec in ("PCM", "Dolby Digital Plus", "AAC", None):
        assert SpatialAudioController.target_for(
            SimpleNamespace(audio_codec=codec, immersive_audio=None)
        ) is None

    # A label on a transcoded track must not override the actual codec.
    assert SpatialAudioController.target_for(
        SimpleNamespace(audio_codec="PCM", audio_profile="DTS-HD MA")
    ) is None

    dts_request = SimpleNamespace(
        audio_codec="DTS-HD Master Audio",
        immersive_audio=None,
        source="Nuvio via AIOStreams",
    )
    dts_tools = FakeTools(DOLBY)
    dts_controller = SpatialAudioController(
        configuration=FakeConfiguration(),
        tools=dts_tools,
        checkpoint_path=checkpoint,
    )
    dts_result = dts_controller.begin(dts_request)
    assert dts_result["status"] == "switched"
    assert dts_tools.current_guid == DTS
    assert checkpoint.is_file()
    assert dts_controller.restore() is True
    assert dts_tools.current_guid == DOLBY

    print("✓ Verified DTS codecs select DTS:X and restore the prior setting")

    # Real tester finding (2026-09-20): StreamGaffer used to assume any
    # "Jellyfin Desktop"/"Jellyfin Media Player" client was passing
    # audio straight through, purely from the client name - a real
    # Jellyfin Media Player on default settings sent plain stereo PCM
    # instead, and StreamGaffer still left Windows' spatial format
    # alone, so the receiver never got the correct format. Ownership is
    # now the same explicit, user-confirmed Setup toggle MPC-HC and
    # PotPlayer already use (request.audio_passthrough), never guessed
    # from the client name - and it applies uniformly to every Jellyfin
    # client, not just ones with a recognised desktop-player name.

    player_tools = FakeTools(DTS)
    player_controller = SpatialAudioController(
        configuration=FakeConfiguration(),
        tools=player_tools,
        checkpoint_path=checkpoint,
    )
    jellyfin_configured_atmos = SimpleNamespace(
        immersive_audio="Dolby Atmos",
        source="Jellyfin",
        playback_client="Jellyfin Media Player",
        audio_passthrough=True,
    )

    player_managed = player_controller.begin(
        jellyfin_configured_atmos
    )

    assert player_managed["status"] == "player_passthrough"
    assert player_managed["changed"] is False
    assert player_tools.changes == []
    assert player_tools.current_guid == DTS
    assert not checkpoint.exists()

    jellyfin_configured_dts = SimpleNamespace(
        audio_codec="DTS-HD Master Audio",
        immersive_audio=None,
        source="Jellyfin",
        playback_client="Jellyfin Media Player",
        audio_passthrough=True,
    )
    assert (
        player_controller.begin(jellyfin_configured_dts)["status"]
        == "player_passthrough"
    )
    assert player_tools.changes == []

    print(
        "✓ Jellyfin only stands aside when its own Setup toggle is "
        "explicitly turned on, the same as MPC-HC and PotPlayer"
    )

    # The bug itself: the client name alone ("Jellyfin Media Player",
    # the exact real-world case the tester hit) must never be enough -
    # with the toggle off (the default), Automatic mode still switches.
    jellyfin_default_atmos = SimpleNamespace(
        immersive_audio="Dolby Atmos",
        source="Jellyfin",
        playback_client="Jellyfin Media Player",
        audio_passthrough=False,
    )
    default_result = player_controller.begin(jellyfin_default_atmos)

    assert default_result["status"] == "switched"
    assert player_tools.current_guid == DOLBY
    assert checkpoint.is_file()
    assert player_controller.restore() is True

    print(
        "✓ A recognised desktop-player client name with the toggle "
        "off is switched normally, not silently assumed passthrough - "
        "this is the exact real-world case a tester found broken"
    )

    # A request where the passthrough state genuinely isn't known
    # (e.g. a caller that forgot to set it) is treated the same
    # cautious way Kodi's own unconfirmed ownership already is -
    # never silently switched, never silently left alone.
    media_player_tools = FakeTools(DTS)
    media_player_controller = SpatialAudioController(
        configuration=FakeConfiguration(),
        tools=media_player_tools,
        checkpoint_path=checkpoint,
    )
    jellyfin_unknown_atmos = SimpleNamespace(
        immersive_audio="Dolby Atmos",
        source="Jellyfin",
        playback_client="Jellyfin Media Player",
        audio_passthrough=None,
    )

    unknown_result = media_player_controller.begin(
        jellyfin_unknown_atmos
    )

    assert unknown_result["status"] == "player_audio_unknown"
    assert unknown_result["changed"] is False
    assert media_player_tools.changes == []
    assert media_player_tools.current_guid == DTS
    assert not checkpoint.exists()

    print(
        "✓ An unreadable Jellyfin audio-ownership state is treated as "
        "unconfirmed, the same cautious handling Kodi's own unknown "
        "state already gets"
    )

    kodi_tools = FakeTools(DTS)
    kodi_controller = SpatialAudioController(
        configuration=FakeConfiguration(),
        tools=kodi_tools,
        checkpoint_path=checkpoint,
    )
    kodi_passthrough_atmos = SimpleNamespace(
        immersive_audio="Dolby Atmos",
        source="Kodi",
        playback_client="Kodi",
        audio_passthrough=True,
    )

    kodi_managed = kodi_controller.begin(
        kodi_passthrough_atmos
    )

    assert kodi_managed["status"] == "kodi_passthrough"
    assert kodi_managed["changed"] is False
    assert kodi_tools.changes == []
    assert kodi_tools.current_guid == DTS
    assert not checkpoint.exists()

    kodi_passthrough_dts = SimpleNamespace(
        audio_codec="DTS-HD Master Audio",
        immersive_audio=None,
        source="Kodi",
        playback_client="Kodi",
        audio_passthrough=True,
    )
    assert kodi_controller.begin(kodi_passthrough_dts)["status"] == "kodi_passthrough"
    assert kodi_tools.changes == []

    kodi_unknown_atmos = SimpleNamespace(
        immersive_audio="Dolby Atmos",
        source="Kodi",
        playback_client="Kodi",
        audio_passthrough=None,
    )
    kodi_unknown = kodi_controller.begin(
        kodi_unknown_atmos
    )

    assert kodi_unknown["status"] == "kodi_audio_unknown"
    assert kodi_unknown["changed"] is False
    assert kodi_tools.changes == []
    assert not checkpoint.exists()

    kodi_decoded_atmos = SimpleNamespace(
        immersive_audio="Dolby Atmos",
        source="Kodi",
        playback_client="Kodi",
        audio_passthrough=False,
    )
    kodi_automatic = kodi_controller.begin(
        kodi_decoded_atmos
    )

    assert kodi_automatic["status"] == "switched"
    assert kodi_tools.current_guid == DOLBY
    assert checkpoint.is_file()

    kodi_handover = kodi_controller.transition(
        kodi_passthrough_atmos
    )
    assert kodi_handover["status"] == "kodi_passthrough"
    assert kodi_tools.current_guid == DOLBY
    assert checkpoint.is_file()
    assert kodi_controller.restore() is True

    print(
        "✓ Kodi passthrough and unknown ownership leave Windows spatial "
        "audio untouched"
    )
    print(
        "✓ Explicitly decoded Kodi audio retains normal automatic control"
    )

    mpc_tools = FakeTools(DTS)
    mpc_controller = SpatialAudioController(
        configuration=FakeConfiguration(),
        tools=mpc_tools,
        checkpoint_path=checkpoint,
    )
    mpc_passthrough = SimpleNamespace(
        immersive_audio="Dolby Atmos",
        source="MPC-HC",
        playback_client="MPC-HC",
        audio_passthrough=True,
    )
    mpc_unknown = SimpleNamespace(
        immersive_audio="Dolby Atmos",
        source="MPC-HC",
        playback_client="MPC-HC",
        audio_passthrough=None,
    )
    mpc_decoded = SimpleNamespace(
        immersive_audio="Dolby Atmos",
        source="MPC-HC",
        playback_client="MPC-HC",
        audio_passthrough=False,
    )

    assert mpc_controller.begin(mpc_passthrough)["status"] == (
        "player_passthrough"
    )
    assert mpc_controller.begin(mpc_unknown)["status"] == (
        "player_audio_unknown"
    )
    assert mpc_tools.changes == []
    assert not checkpoint.exists()

    assert mpc_controller.begin(mpc_decoded)["status"] == "switched"
    assert mpc_tools.current_guid == DOLBY
    assert checkpoint.is_file()
    assert mpc_controller.transition(mpc_passthrough)["status"] == (
        "player_passthrough"
    )
    assert mpc_tools.current_guid == DOLBY
    assert mpc_controller.restore() is True
    ownership = SpatialAudioController._configured_player_audio_ownership
    assert ownership(
        SimpleNamespace(source="PotPlayer", audio_passthrough=True)
    ) is True
    assert ownership(
        SimpleNamespace(source="PotPlayer", audio_passthrough=None)
    ) == "unknown"
    assert ownership(
        SimpleNamespace(source="PotPlayer", audio_passthrough=False)
    ) is False
    print("✓ PotPlayer's explicit HDMI ownership uses the MPC-HC safety path")

    print(
        "✓ MPC-HC bitstreaming and decoded audio remain separate, "
        "explicit Windows-audio choices"
    )

    # guided_recommendation(): the proactive Guided-mode message.
    guided_recommendation_tools = FakeTools(DTS)
    guided_recommendation_controller = SpatialAudioController(
        configuration=FakeConfiguration("guided"),
        tools=guided_recommendation_tools,
        checkpoint_path=checkpoint,
    )

    atmos_recommendation = (
        guided_recommendation_controller.guided_recommendation(atmos)
    )

    assert atmos_recommendation == (
        "This title appears to be Dolby Atmos - in Windows Sound "
        "settings, consider selecting Dolby Atmos for home theater "
        "for your receiver's output."
    )

    dts_request = SimpleNamespace(immersive_audio="DTS:X")
    dts_recommendation = (
        guided_recommendation_controller.guided_recommendation(
            dts_request
        )
    )

    assert dts_recommendation == (
        "This title appears to be DTS:X - in Windows Sound settings, "
        "consider selecting DTS:X for home theater for your "
        "receiver's output."
    )

    print(
        "✓ Guided mode names the exact label Windows Sound settings shows"
    )

    assert (
        guided_recommendation_controller.guided_recommendation(ordinary)
        is None
    )

    print("✓ A stream with no immersive format gets no recommendation")

    automatic_mode_controller = SpatialAudioController(
        configuration=FakeConfiguration("automatic"),
        tools=FakeTools(DTS),
        checkpoint_path=checkpoint,
    )

    assert (
        automatic_mode_controller.guided_recommendation(atmos) is None
    )

    print("✓ Automatic mode has nothing to recommend - it acts instead")

    assert (
        guided_recommendation_controller.guided_recommendation(
            jellyfin_configured_atmos
        )
        is None
    )

    print(
        "✓ Jellyfin gets no recommendation once its Setup toggle "
        "confirms it's handling audio directly - Windows' setting "
        "plays no part then"
    )

    assert (
        guided_recommendation_controller.guided_recommendation(
            kodi_passthrough_atmos
        )
        is None
    )
    assert (
        guided_recommendation_controller.guided_recommendation(
            kodi_unknown_atmos
        )
        is None
    )
    assert (
        guided_recommendation_controller.guided_recommendation(
            kodi_decoded_atmos
        )
        is not None
    )

    print(
        "✓ Kodi passthrough and unconfirmed ownership stay silent; "
        "confirmed decoded audio still gets a recommendation"
    )

    failed_tools = FakeTools(DTS, switch_ok=False)
    failed_controller = SpatialAudioController(
        configuration=FakeConfiguration(),
        tools=failed_tools,
        checkpoint_path=checkpoint,
    )

    failed = failed_controller.begin(atmos)

    assert failed["status"] == "failed"
    assert checkpoint.is_file()
    checkpoint.unlink()

    print("✓ Failed switching retains the recovery checkpoint")

    recovery_tools = FakeTools(DOLBY)
    recovery_controller = SpatialAudioController(
        configuration=FakeConfiguration(),
        tools=recovery_tools,
        checkpoint_path=checkpoint,
    )
    recovery_controller._write_checkpoint(
        recovery_tools.default_multimedia_endpoint(),
        DOLBY,
    )
    saved = json.loads(
        checkpoint.read_text(encoding="utf-8")
    )
    saved["previous_guid"] = DTS
    checkpoint.write_text(
        json.dumps(saved),
        encoding="utf-8",
    )

    recovered = recovery_controller.recover_pending()

    assert recovered["status"] == "restored"
    assert recovery_tools.current_guid == DTS
    assert not checkpoint.exists()

    print("✓ Interrupted spatial-audio session recovered")


with TemporaryDirectory() as directory:

    root = Path(directory)
    view = root / "SoundVolumeView.exe"
    command = root / "svcl.exe"
    view.write_bytes(b"test")
    command.write_bytes(b"test")

    calls = []

    def runner(arguments, **options):

        calls.append(arguments)

        if "/sjson" in arguments:

            report = Path(
                arguments[arguments.index("/sjson") + 1]
            )
            report.write_text(
                json.dumps(
                    [
                        {
                            "Name": "2 - DENON-AVR",
                            "Type": "Device",
                            "Direction": "Render",
                            "Default Multimedia": "Render",
                            "Device State": "Active",
                            "Command-Line Friendly ID": "DENON\\Render",
                            "Spatial Guid": DTS,
                        }
                    ]
                ),
                encoding="utf-16",
            )

        return SimpleNamespace(returncode=0)

    tools = SoundVolumeTools(
        view_path=view,
        command_path=command,
        runner=runner,
        sleeper=lambda delay: None,
    )

    endpoint = tools.default_multimedia_endpoint()

    assert endpoint["name"] == "2 - DENON-AVR"
    assert endpoint["device_id"] == "DENON\\Render"
    assert endpoint["spatial_guid"] == DTS
    assert tools.set_spatial(endpoint["device_id"], DOLBY)
    assert calls[-1][1:] == [
        "/SetSpatial",
        "DENON\\Render",
        DOLBY,
    ]

    print("✓ NirSoft inventory is parsed and commands use exact endpoint IDs")

    assert tools.folder_paths() == {
        "view": str(view.parent),
        "command": str(command.parent),
    }
    assert "your_username" not in str(tools.folder_paths())

    print("✓ The real per-user tools folders are exposed, not a placeholder")

    opened = []

    def fake_opener(path):

        opened.append(path)
        # Prove the folder genuinely exists by now, not just the path
        # string - a fresh install has never created it yet.
        assert Path(path).is_dir()

    # A fully separate, self-contained location inside the same
    # TemporaryDirectory - never touches the real system temp folder.
    unwritten_root = root / "unwritten" / "tools"
    fresh_view = (
        unwritten_root / "SoundVolumeView" / "SoundVolumeView.exe"
    )
    fresh_command = (
        unwritten_root / "SoundVolumeCommandLine" / "svcl.exe"
    )
    fresh_tools = SoundVolumeTools(
        view_path=fresh_view,
        command_path=fresh_command,
    )

    assert not unwritten_root.exists()

    opened_result = fresh_tools.open_tools_folder(opener=fake_opener)

    assert opened_result == {
        "ok": True,
        "message": "Tools folder opened.",
    }
    assert opened == [str(unwritten_root)]
    assert unwritten_root.is_dir()

    print(
        "✓ Opening the tools folder creates it first if this is a fresh "
        "install"
    )

    def failing_opener(path):

        raise OSError("no shell available")

    failed_result = fresh_tools.open_tools_folder(opener=failing_opener)

    assert failed_result == {
        "ok": False,
        "message": "StreamGaffer could not open the tools folder.",
    }

    print("✓ A failed folder-open is reported plainly, not raised")

print()
print("✓ Spatial audio control test passed")
