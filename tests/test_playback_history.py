import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from app.api.models import PlaybackRequest
from app.audio.spatial_control import SpatialAudioController
from app.audio.windows_output import AudioEndpoint
from app.display.mode import DisplayMode
from app.now_playing_status import now_playing_status
from app.playback.history import PlaybackHistory
from app.push_notifications import PushNotificationError
from app.secure_settings import SecureSettingsStore


print("=" * 60)
print("PLAYBACK HISTORY TEST")
print("=" * 60)
print()


class FakeAudioOutput:

    def default_endpoint(self):

        return AudioEndpoint(
            name="DENON-AVR HDMI",
            active=True,
            form_factor="HDMI/display audio",
        )


class FakeSpatialProcessors:

    def recommendation(self, immersive_audio):

        assert immersive_audio == "Dolby Atmos"

        return {
            "policy": "Automatic",
            "processor": "Dolby Access",
            "installed": True,
            "control": "observe_only",
        }


class FakeReceiverManager:

    def __init__(self):

        self.observations = 0

    def observe(self, request):

        assert request.immersive_audio == "Dolby Atmos"

        self.observations += 1

        sound_mode = (
            "STEREO"
            if self.observations == 1
            else "DOLBY ATMOS"
        )

        return {
            "adapter": "denon_marantz",
            "name": "Denon / Marantz",
            "available": True,
            "sound_mode": sound_mode,
            "selected_input": "GAME",
            "expected_immersive_audio": "Dolby Atmos",
            "listening_mode_matches_source": True,
            "listening_mode_match_quality": "exact",
        }


class FakeVideoSignal:

    def assess(self, request):

        assert request.dynamic_range == "Dolby Vision"

        return {
            "status": "healthy",
            "dynamic_range": "Dolby Vision",
            "signal_source": "stream_metadata",
            "video_bit_depth": 10,
            "chroma_subsampling": "4:2:0",
            "color_primaries": "BT.2020",
            "display_hdr_capable": True,
            "compatibility": "configured",
            "output_verified": False,
            "summary": "Source signal is compatible.",
            "guidance": "No action is required.",
            "detail": "10-bit · 4:2:0 · BT.2020",
            "scope": "Source evidence only.",
        }


class FakeSpatialAudioConfiguration:

    def read(self, kind):

        assert kind == "media"

        return {
            "audio": {
                "spatial_control": "guided",
            }
        }


with TemporaryDirectory() as temporary_directory:

    history_path = (
        Path(temporary_directory)
        / "playback_history.jsonl"
    )

    history = PlaybackHistory(
        history_path,
        audio_output=FakeAudioOutput(),
        spatial_processors=FakeSpatialProcessors(),
        receiver_manager=FakeReceiverManager(),
        video_signal=FakeVideoSignal(),
        spatial_audio=SpatialAudioController(
            configuration=FakeSpatialAudioConfiguration(),
        ),
    )

    request = PlaybackRequest(
        title="The Matrix",
        imdb_id="tt0133093",
        filename=(
            "The.Matrix.1999.2160p."
            "BluRay.mkv"
        ),
        resolution="3840x2160",
        fps=23.976,
        hdr=True,
        dolby_vision=False,
        video_codec="hevc",
        video_profile="Main 10",
        pixel_format="yuv420p10le",
        video_bit_depth=10,
        chroma_subsampling="4:2:0",
        color_range="tv",
        color_space="bt2020nc",
        color_transfer="smpte2084",
        color_primaries="BT.2020",
        dynamic_range="Dolby Vision",
        video_signal_source="stream_metadata",
        audio_codec="truehd",
        audio_channels="7.1",
        audio_sample_rate=48000,
        audio_bitrate=4000000,
        audio_profile="Dolby TrueHD",
        immersive_audio="Dolby Atmos",
        source="Test Provider",
    )

    cinema_result = {
        "current": DisplayMode(
            width=3840,
            height=2160,
            refresh=120,
            bits=32,
        ),
        "target": DisplayMode(
            width=3840,
            height=2160,
            refresh=23,
            bits=32,
        ),
        "supported": True,
        "switch_verified": False,
        "switched": True,
        "native_rate": True,
        "refresh_only": True,
        "qms_candidate": True,
    }

    history.start()

    history.attach_metadata(
        request,
        cinema_result,
    )

    assert history.current["guided_recommendation"] == (
        "This title appears to be Dolby Atmos - in Windows Sound "
        "settings, consider selecting Dolby Atmos for home theater "
        "for your receiver's output."
    )
    assert history.guidance_status.get()["guided_recommendation"] == (
        history.current["guided_recommendation"]
    )
    assert (
        history.guidance_status.get()["session_id"]
        == history.current["session_id"]
    )

    assert now_playing_status.get() == {
        "title": "The Matrix",
        "resolution": "3840x2160",
        "hdr": "Dolby Vision",
        "audio_format": "Dolby Atmos",
    }

    print(
        "✓ Attaching metadata publishes the title and format badges for "
        "the mobile app"
    )

    print(
        "✓ A guided-mode recommendation is computed at session start "
        "and published for the dashboard/tray to read"
    )

    assert history.current["receiver"]["sound_mode"] == "STEREO"

    history.RECEIVER_SETTLE_SECONDS = 0

    # The first settled observation must not wait for the slower
    # recurring refresh interval. Short playback tests still need an
    # accurate receiver mode in their saved history.
    history.RECEIVER_REFRESH_SECONDS = 60

    assert history.refresh_receiver() is True

    history.attach_audio_control(
        {
            "status": "switched",
            "changed": True,
            "message": "Private device id: secret-audio-id",
        }
    )
    history.attach_audio_restoration(True)
    history.attach_receiver_control(
        {
            "status": "prepared",
            "changed": True,
            "actions": ["input", "unmute"],
            "message": "Receiver at 192.0.2.1 used secret-token",
        }
    )
    history.attach_receiver_restoration(True)

    saved = history.finish(restored=True)

    assert saved is True
    assert history_path.exists()
    assert now_playing_status.get() is None

    print("✓ Finishing playback clears the mobile app's now-playing title")

    lines = history_path.read_text(
        encoding="utf-8"
    ).splitlines()

    assert len(lines) == 1

    record = json.loads(lines[0])

    assert record["session_id"]
    assert record["started_at"]
    assert record["ended_at"]
    assert record["duration_seconds"] is not None
    assert record["display_restored"] is True
    assert record["continued_to_next"] is False

    assert (
        record["playback"]["title"]
        == "The Matrix"
    )

    assert (
        record["playback"]["fps"]
        == 23.976
    )

    assert (
        record["playback"]["source"]
        == "Test Provider"
    )

    assert (
        record["cinema"]["current_mode"][
            "refresh"
        ]
        == 120
    )

    assert (
        record["cinema"]["target_mode"][
            "refresh"
        ]
        == 23
    )

    assert record["cinema"]["switched"] is True
    assert record["playback"]["audio_codec"] == "truehd"
    assert record["playback"]["dynamic_range"] == "Dolby Vision"
    assert record["playback"]["video_bit_depth"] == 10
    assert record["video_signal"]["compatibility"] == "configured"
    assert record["video_signal"]["output_verified"] is False
    assert record["playback"]["audio_sample_rate"] == 48000
    assert record["playback"]["immersive_audio"] == "Dolby Atmos"
    assert record["audio_output"]["name"] == "DENON-AVR HDMI"
    assert record["audio_processing"]["processor"] == "Dolby Access"
    assert record["audio_processing"]["control"] == "observe_only"
    assert record["receiver"]["sound_mode"] == "DOLBY ATMOS"
    assert record["receiver"]["listening_mode_matches_source"] is True
    assert record["audio_control"]["status"] == "switched"
    assert record["audio_restored"] is True
    assert record["receiver_control"]["status"] == "prepared"
    assert record["receiver_control"]["actions"] == ["input", "unmute"]
    assert record["receiver_restored"] is True
    assert record["cinema"]["native_rate"] is True
    assert record["cinema"]["refresh_only"] is True
    assert record["cinema"]["qms_candidate"] is True

    timeline_titles = [
        event["title"]
        for event in record["timeline"]
    ]
    assert timeline_titles == [
        "Playback activity detected",
        "Playback details received",
        "Display changed for playback",
        "Windows spatial audio changed",
        "Previous audio format restored",
        "AVR prepared",
        "Reversible AVR changes restored",
        "Desktop display restored",
    ]
    timeline_text = json.dumps(
        record["timeline"]
    )
    assert "secret-audio-id" not in timeline_text
    assert "192.0.2.1" not in timeline_text
    assert "secret-token" not in timeline_text
    assert "native 23 Hz rate" in timeline_text
    assert "cannot verify that QMS engaged" in timeline_text
    assert all(
        set(event) == {
            "at",
            "elapsed_seconds",
            "category",
            "status",
            "title",
            "detail",
        }
        for event in record["timeline"]
    )

    print("✓ Privacy-safe session timeline recorded")

    print("\u2713 Receiver status refreshed after playback settled")

    print("Saved playback:")
    print(
        record["playback"]["title"]
    )
    print()

    print("FPS:")
    print(
        record["playback"]["fps"]
    )
    print()

    print("Display change:")
    print(
        f'{record["cinema"]["current_mode"]["refresh"]}'
        " Hz -> "
        f'{record["cinema"]["target_mode"]["refresh"]}'
        " Hz"
    )
    print()

    print("Display restored:")
    print(
        record["display_restored"]
    )
    print()

    print("✓ Playback history test passed")

    # mpv falls back to the raw filename as a request's title when it has
    # no proper media title of its own - dotted, with resolution/codec
    # tags still in it. That must be cleaned up before it reaches the
    # mobile app, the same way the desktop dashboard already cleans up a
    # missing title.
    raw_filename_request = replace(
        request,
        title=request.filename,
    )
    history.start()
    history.attach_metadata(raw_filename_request)

    assert now_playing_status.get()["title"] == "The Matrix (1999)"

    history.finish(restored=True)

    print(
        "✓ A title that is actually just the raw filename is cleaned up "
        "for the mobile app"
    )

    # mpv's own media-title property strips the extension whenever a file
    # has no embedded title tag - confirmed live (2026-09-28) against a
    # real local session where title lacked ".mkv" while filename had it,
    # for the exact same file. That must be cleaned up too, not just a
    # byte-identical title/filename match.
    extension_stripped_request = replace(
        request,
        title="The.Matrix.1999.2160p.BluRay",
    )
    history.start()
    history.attach_metadata(extension_stripped_request)

    assert now_playing_status.get()["title"] == "The Matrix (1999)"

    history.finish(restored=True)

    print(
        "✓ A title that is the filename with its extension stripped "
        "(mpv's own behaviour with no embedded title tag) is cleaned up "
        "too"
    )

    # MPC-HC/MPC-BE/PotPlayer report title as the bare file name while
    # filename carries the full path - confirmed live (2026-09-28) as
    # "all files" showing raw and uncleaned through MPC-HC. Neither the
    # exact match nor the extension-stripped stem match the full path,
    # so the path's own bare name has to be checked too.
    full_path_request = replace(
        request,
        title="The.Matrix.1999.2160p.BluRay.mkv",
        filename=r"C:\Media\The.Matrix.1999.2160p.BluRay.mkv",
    )
    history.start()
    history.attach_metadata(full_path_request)

    assert now_playing_status.get()["title"] == "The Matrix (1999)"

    history.finish(restored=True)

    print(
        "✓ A title that is the full path's own bare file name (MPC-HC/"
        "MPC-BE/PotPlayer's own behaviour) is cleaned up too"
    )

    # A real, already-clean title (not equal to the filename) must be
    # left exactly as reported - friendly_media_title() always re-cases
    # its result, which would otherwise mangle correct capitalisation
    # like "Fire and Ash" into "Fire And Ash".
    history.start()
    history.attach_metadata(request)

    assert now_playing_status.get()["title"] == "The Matrix"

    history.finish(restored=True)

    print(
        "✓ A real title is never re-cleaned or re-cased, even though "
        "the same cleanup path is available"
    )

    # A plain track (no Atmos/DTS:X component) is real audio StreamGaffer
    # already identified, not a gap - the badge must show that plain
    # codec label rather than going blank, since a blank badge reads as
    # "something is wrong" to a user even though nothing actually is.
    plain_audio_request = replace(
        request,
        immersive_audio=None,
    )
    history.start()
    history.attach_metadata(plain_audio_request)

    assert now_playing_status.get()["audio_format"] == "truehd"

    history.finish(restored=True)

    print(
        "✓ A plain (non-immersive) audio track shows its real codec "
        "label instead of no badge at all"
    )

    history.start()

    history.attach_metadata(request)

    saved_without_cinema = history.finish(
        restored=True
    )

    assert saved_without_cinema is True

    metadata_only_record = history.read()[0]

    assert (
        metadata_only_record["playback"]["title"]
        == "The Matrix"
    )
    assert metadata_only_record["cinema"] is None

    print(
        "✓ Metadata retained without a display change"
    )

    stremio_request = replace(
        request,
        source="AIOStreams",
    )
    history.start()
    history.attach_metadata(stremio_request)
    stremio_timeline = " ".join(
        event["detail"]
        for event in history.current["timeline"]
    )
    assert "its own direct AIOStreams add-on" in stremio_timeline
    assert "local “AIOStreams via StreamGaffer” bridge" not in stremio_timeline

    nuvio_request = replace(
        request,
        source="Nuvio via AIOStreams",
    )
    history.start()
    history.attach_metadata(nuvio_request)
    history.record_display_checkpoint(False)
    history.record_display_skipped("no_checkpoint")
    history.record_startup_retry(False)
    history.attach_audio_control(
        {
            "status": "failed",
            "changed": False,
            "message": "Do not save https://private.example/token",
        }
    )
    history.attach_receiver_control(
        {
            "status": "failed",
            "changed": False,
            "actions": [],
            "message": "Do not save receiver password",
        }
    )
    history.attach_audio_restoration(False)
    history.attach_receiver_restoration(False)
    history.record_playback_stopped("shutdown")
    nuvio_timeline = " ".join(
        event["detail"]
        for event in history.current["timeline"]
    )
    assert "local “AIOStreams via StreamGaffer” bridge" in nuvio_timeline
    assert "its own direct AIOStreams add-on" not in nuvio_timeline
    assert "private.example" not in nuvio_timeline
    assert "receiver password" not in nuvio_timeline
    assert "does not claim that the player itself stopped" in nuvio_timeline
    assert {
        "retry",
        "skipped",
        "failed",
    }.issubset(
        {
            event["category"]
            if event["category"] == "retry"
            else event["status"]
            for event in history.current["timeline"]
        }
    )

    print("✓ Stremio and Nuvio playback paths remain distinct")
    print("✓ Skips, failures and startup retries use safe explanations")

    kodi_request = replace(
        request,
        source="Kodi",
        playback_client="Kodi",
        audio_passthrough=True,
        display_refresh_managed=True,
    )
    history.start()
    history.attach_metadata(kodi_request)
    history.record_display_skipped("player_managed")
    history.attach_audio_control(
        {
            "status": "kodi_passthrough",
            "changed": False,
            "message": "Kodi private runtime detail",
        }
    )
    kodi_timeline = " ".join(
        event["detail"]
        for event in history.current["timeline"]
    )
    assert "native refresh-rate switching" in kodi_timeline
    assert "direct audio connection" in kodi_timeline
    assert "private runtime detail" not in kodi_timeline

    history.start()
    history.attach_metadata(
        replace(kodi_request, audio_passthrough=None)
    )
    history.attach_audio_control(
        {
            "status": "kodi_audio_unknown",
            "changed": False,
            "message": "Kodi private error",
        }
    )
    kodi_unknown_timeline = " ".join(
        event["detail"]
        for event in history.current["timeline"]
    )
    assert "live passthrough state was unavailable" in (
        kodi_unknown_timeline
    )
    assert "private error" not in kodi_unknown_timeline

    print("✓ Kodi-owned display and audio decisions are recorded safely")

    history.start()
    keepalive_result = {
        **cinema_result,
        "current": cinema_result["target"],
        "target": cinema_result["target"],
        "switched": False,
        "audio_keepalive": True,
    }
    history.attach_metadata(
        replace(request, source="Nuvio via AIOStreams"),
        keepalive_result,
    )
    assert history.current["cinema"]["audio_keepalive"] is True
    keepalive_timeline = " ".join(
        event["title"]
        for event in history.current["timeline"]
    )
    assert "Nuvio handover helper was active" in keepalive_timeline

    print("✓ Nuvio's silent handover path is recorded without claiming sound")

    history.start()
    reconnected_result = {
        **cinema_result,
        "current": cinema_result["target"],
        "target": cinema_result["target"],
        "switched": False,
        "audio_reconnected": True,
    }
    history.attach_metadata(
        replace(request, source="MPC-HC"),
        reconnected_result,
    )
    reconnect_timeline = " ".join(
        event["detail"]
        for event in history.current["timeline"]
    )
    assert "playback handover" in reconnect_timeline
    assert "Nuvio handover" not in reconnect_timeline

    print("✓ HDMI reconnect history is accurate for every supported player")

    history.start()
    history.attach_metadata(
        replace(kodi_request, source="Emby", playback_client="Emby Windows")
    )
    history.record_display_skipped("emby_managed")
    emby_timeline = " ".join(
        event["detail"] for event in history.current["timeline"]
    )
    assert "Emby was selected to manage display switching" in emby_timeline
    assert "Kodi retained ownership" not in emby_timeline

    print("✓ Emby-owned display decisions are recorded safely")

    history.start()
    history.attach_metadata(request, cinema_result)
    assert history.finish(None, continued=True) is True
    continued_record = history.read()[0]
    assert continued_record["continued_to_next"] is True
    assert continued_record["display_restored"] is None

    print("✓ Continuous next-title handovers are recorded accurately")

    for index in range(20):

        assert history._append(
            {
                "session_id": f"session-{index}",
                "started_at": f"2026-08-19T{index:02d}:00:00+00:00",
            }
        )

    retained = history.read(limit=100)

    assert len(retained) == 15
    assert retained[0]["session_id"] == "session-19"
    assert retained[-1]["session_id"] == "session-5"

    stored_lines = history_path.read_text(
        encoding="utf-8"
    ).splitlines()

    assert len(stored_lines) == 15

    print("✓ Playback history retains no more than 15 entries")

    assert history.delete("session-10") is True
    assert history.delete("missing-session") is False

    remaining = history.read(limit=100)

    assert len(remaining) == 14
    assert all(
        item["session_id"] != "session-10"
        for item in remaining
    )

    print("✓ Individual playback history entry deleted")

    assert history.clear() == 14
    assert history.read() == []

    print("✓ All playback history deleted")


class FakePushNotifier:

    def __init__(self):
        self.sent = []

    def broadcast(self, title, body, notification_type=None):
        self.sent.append((title, body, notification_type))
        return True


class NoDevicesPushNotifier:

    # Stands in for a real PushNotifier with nothing registered -
    # broadcast() raises plainly, which must never interrupt playback
    # history itself.

    def __init__(self):
        self.sent = []

    def broadcast(self, title, body, notification_type=None):
        raise PushNotificationError("No push token is registered yet.")


class FakePushSecureSettings:

    def __init__(self, notify_session_recap=None):
        self.notify_session_recap = notify_session_recap

    def get(self, key, default=None):
        if key == SecureSettingsStore.MOBILE_NOTIFY_SESSION_RECAP:
            return self.notify_session_recap
        return default


with TemporaryDirectory() as push_temporary_directory:

    push_notifier = FakePushNotifier()
    push_history = PlaybackHistory(
        Path(push_temporary_directory) / "playback_history.jsonl",
        audio_output=FakeAudioOutput(),
        spatial_processors=FakeSpatialProcessors(),
        receiver_manager=FakeReceiverManager(),
        video_signal=FakeVideoSignal(),
        spatial_audio=SpatialAudioController(
            configuration=FakeSpatialAudioConfiguration(),
        ),
        push_notifier=push_notifier,
        secure_settings=FakePushSecureSettings(),
    )

    push_history.start()
    push_history.attach_metadata(request)
    push_history.started_monotonic -= 8880.0
    push_history.finish(restored=True)

    assert len(push_notifier.sent) == 1
    push_title, push_body, notification_type = push_notifier.sent[0]
    assert push_title == "StreamGaffer"
    assert push_body == "You watched The Matrix - 2h 28m."
    assert notification_type == "session_recap"

    print("✓ A session recap push fires with the title and duration")

    push_history.start()
    push_history.attach_metadata(request)
    push_history.finish(None, continued=True)

    assert len(push_notifier.sent) == 1

    print("✓ A handover to the next title does not send a recap push")

    no_devices_notifier = NoDevicesPushNotifier()
    no_token_history = PlaybackHistory(
        Path(push_temporary_directory) / "no_token_history.jsonl",
        audio_output=FakeAudioOutput(),
        spatial_processors=FakeSpatialProcessors(),
        receiver_manager=FakeReceiverManager(),
        video_signal=FakeVideoSignal(),
        spatial_audio=SpatialAudioController(
            configuration=FakeSpatialAudioConfiguration(),
        ),
        push_notifier=no_devices_notifier,
        secure_settings=FakePushSecureSettings(),
    )
    no_token_history.start()
    no_token_history.attach_metadata(request)
    no_token_history.finish(restored=True)

    assert no_devices_notifier.sent == []

    print(
        "✓ No registered devices means broadcast() raising doesn't "
        "interrupt finishing playback history"
    )

    opted_out_history = PlaybackHistory(
        Path(push_temporary_directory) / "opted_out_history.jsonl",
        audio_output=FakeAudioOutput(),
        spatial_processors=FakeSpatialProcessors(),
        receiver_manager=FakeReceiverManager(),
        video_signal=FakeVideoSignal(),
        spatial_audio=SpatialAudioController(
            configuration=FakeSpatialAudioConfiguration(),
        ),
        push_notifier=push_notifier,
        secure_settings=FakePushSecureSettings(
            notify_session_recap="off",
        ),
    )
    opted_out_history.start()
    opted_out_history.attach_metadata(request)
    opted_out_history.finish(restored=True)

    assert len(push_notifier.sent) == 1

    print(
        "✓ Turning the session-recap preference off suppresses the "
        "push even with a real token registered"
    )

print()
print("✓ Playback history test passed")
