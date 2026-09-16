from pathlib import Path
from tempfile import TemporaryDirectory

from app.api import routes
from app.api.server import OrionAPIServer
from app.playback.history import PlaybackHistory


print("=" * 60)
print("PLAYBACK HISTORY PAGE TEST")
print("=" * 60)
print()

original_history_store = (
    routes.history_store
)
original_history_token = (
    routes.history_management_token
)

try:

    with TemporaryDirectory() as directory:

        history_path = (
            Path(directory)
            / "playback_history.jsonl"
        )

        test_history = PlaybackHistory(
            history_path
        )

        session = {
            "session_id": "page-test",
            "started_at": (
                "2026-08-17T19:00:00+00:00"
            ),
            "ended_at": (
                "2026-08-17T19:02:00+00:00"
            ),
            "duration_seconds": 120,
            "playback": {
                "title": None,
                "filename": (
                    "The.Matrix.1999.2160p."
                    "BluRay.HEVC.mkv"
                ),
                "resolution": "3840x2160",
                "fps": 23.976,
                "hdr": True,
                "dolby_vision": False,
                "video_codec": "hevc",
                "video_profile": "Main 10",
                "pixel_format": "yuv420p10le",
                "video_bit_depth": 10,
                "chroma_subsampling": "4:2:0",
                "color_range": "tv",
                "color_space": "bt2020nc",
                "color_transfer": "smpte2084",
                "color_primaries": "BT.2020",
                "dynamic_range": "HDR10",
                "video_signal_source": "stream_metadata",
                "audio_codec": "Dolby TrueHD",
                "audio_channels": "7.1",
                "audio_sample_rate": 48000,
                "audio_bitrate": 4000000,
                "immersive_audio": "Dolby Atmos",
                "source": "UsenetStreamer",
            },
            "video_signal": {
                "status": "healthy",
                "dynamic_range": "HDR10",
                "signal_source": "stream_metadata",
                "video_bit_depth": 10,
                "chroma_subsampling": "4:2:0",
                "color_primaries": "BT.2020",
                "display_hdr_capable": True,
                "compatibility": "configured",
                "output_verified": False,
                "summary": "The source is compatible.",
                "guidance": "No action is required.",
                "detail": "10-bit · 4:2:0 · BT.2020",
                "scope": "Source/profile evidence only.",
            },
            "audio_output": {
                "name": "DENON-AVR HDMI",
                "active": True,
                "form_factor": "HDMI/display audio",
            },
            "audio_processing": {
                "policy": "Automatic",
                "processor": "Dolby Access",
                "installed": True,
                "control": "observe_only",
            },
            "receiver": {
                "adapter": "denon_marantz",
                "name": "Denon / Marantz",
                "available": True,
                "sound_mode": "DOLBY ATMOS",
                "selected_input": "GAME",
                "expected_immersive_audio": "Dolby Atmos",
                "listening_mode_matches_source": True,
                "listening_mode_match_quality": "exact",
            },
            "audio_control": {
                "status": "switched",
                "changed": True,
            },
            "audio_restored": True,
            "receiver_control": {
                "status": "prepared",
                "changed": True,
                "actions": ["input", "unmute"],
            },
            "receiver_restored": True,
            "cinema": {
                "current_mode": {
                    "refresh": 120,
                },
                "target_mode": {
                    "refresh": 23,
                },
                "switched": True,
            },
            "display_restored": True,
            "continued_to_next": True,
            "stream_url": (
                "https://private.example/stream?token=secret"
            ),
            "credentials": "private-account-password",
            "account_path": (
                "C:\\Users\\private\\orion-account.json"
            ),
            "timeline": [
                {
                    "at": "2026-08-17T19:00:00+00:00",
                    "elapsed_seconds": 0,
                    "category": "playback",
                    "status": "success",
                    "title": "Playback details received",
                    "detail": (
                        "StreamGaffer received media details from the active "
                        "playback connection."
                    ),
                },
                {
                    "at": "2026-08-17T19:00:04+00:00",
                    "elapsed_seconds": 4,
                    "category": "display",
                    "status": "skipped",
                    "title": "Display already matched",
                    "detail": (
                        "Windows was already using the best available "
                        "refresh rate for this stream."
                    ),
                },
            ],
        }

        assert test_history._append(
            session
        )

        legacy_session = dict(session)
        legacy_session["session_id"] = "legacy-page-test"
        legacy_session.pop("audio_control")
        legacy_session.pop("audio_restored")
        legacy_session.pop("video_signal")
        legacy_session.pop("receiver_control")
        legacy_session.pop("receiver_restored")
        legacy_session.pop("timeline")
        legacy_session["continued_to_next"] = False
        legacy_session["display_restored"] = False

        summary = (
            routes._playback_history_summary(
                [session, legacy_session]
            )
        )

        assert summary == {
            "session_count": 2,
            "status": "attention",
            "status_label": "1 session needs review",
            "status_detail": (
                "Restoration was not confirmed."
            ),
        }
        assert "private.example" not in str(summary)
        assert "private-account-password" not in str(summary)
        assert "orion-account.json" not in str(summary)

        assert test_history._append(
            legacy_session
        )

        routes.history_store = (
            test_history
        )

        page_token = routes.history_management_token

        server = OrionAPIServer()
        client = server.app.test_client()

        response = client.get(
            "/history/view"
        )

        assert response.status_code == 200

        page = response.get_data(
            as_text=True
        )

        assert "Playback History" in page
        assert 'aria-label="Playback history summary"' in page
        assert "Recorded sessions" in page
        assert ">\n                2\n            </strong>" in page
        assert "Restoration status" in page
        assert "1 session needs review" in page
        assert "Restoration was not confirmed." in page
        assert "summary-card-attention" in page
        assert "The Matrix (1999)" in page
        assert "UsenetStreamer" in page
        assert "23.976 fps" in page
        assert "HDR10" in page
        assert "10-bit" in page
        assert "4:2:0" in page
        assert "BT.2020" in page
        assert "Compatible with configured HDR capability" in page
        assert "TV output not measured" in page
        assert "Dolby TrueHD" in page
        assert "Dolby Atmos" in page
        assert "7.1" in page
        assert "48.0 kHz" in page
        assert "4000 kbps" in page
        assert "DENON-AVR HDMI" in page
        assert "Dolby Access" in page
        assert "Denon / Marantz" in page
        assert "DOLBY ATMOS" in page
        assert "Windows display request" in page
        assert "Windows-reported/requested only; not HDMI proof" in page
        assert "Independent picture verification unavailable" in page
        assert "Listening-mode label only; not received-audio proof" in page
        assert "Independent audio verification unavailable" in page
        assert "Exact immersive mode" not in page
        assert "Matches stream audio" not in page
        assert "Does not match stream audio" not in page
        assert "Spatial format switched automatically" in page
        assert "Previous spatial format restored" in page
        assert "AVR prepared automatically" in page
        assert "input, unmute" in page
        assert "AVR session completed safely" in page
        assert "available" in page
        assert "Continued to next title" in page
        assert 'class="timeline-toggle"' in page
        assert "View session timeline" in page
        assert "Hide session timeline" in page
        assert "2\n                                events" in page
        assert '<details\n                    class="timeline"' in page
        assert '<details\n                    class="timeline"\n                    open' not in page
        assert "Session timeline" in page
        assert "Plain-language events only" in page
        assert "Playback details received" in page
        assert "Display already matched" in page
        assert "Timeline details were not recorded for this older" in page
        assert 'href="/"' in page
        assert "Back to StreamGaffer" in page
        assert "Delete all" in page
        assert "private.example" not in page
        assert "private-account-password" not in page
        assert "orion-account.json" not in page
        assert (
            'action="/history/page-test/delete"'
            in page
        )
        assert page_token in page
        assert "no-store" in response.headers["Cache-Control"]

        print(
            "✓ Playback history page rendered"
        )
        print(
            "✓ Friendly title generated"
        )
        print(
            "✓ Session details displayed"
        )
        print(
            "✓ Display status displayed"
        )
        print(
            "✓ Home navigation displayed"
        )

        missing_token_response = client.post(
            "/history/page-test/delete"
        )

        assert missing_token_response.status_code == 403

        routes.history_management_token = (
            "replacement-process-token"
        )

        delete_response = client.post(
            "/history/page-test/delete",
            data={
                "token": page_token,
            },
        )

        assert delete_response.status_code == 302
        remaining = test_history.read()
        assert len(remaining) == 1
        assert remaining[0]["session_id"] == "legacy-page-test"

        print("✓ Individual history deletion secured")
        print("✓ Open history forms survive an Orion restart")

        assert test_history._append(
            {
                **session,
                "session_id": "clear-one",
            }
        )

        assert test_history._append(
            {
                **session,
                "session_id": "clear-two",
            }
        )

        clear_response = client.post(
            "/history/delete-all",
            data={
                "token": page_token,
            },
        )

        assert clear_response.status_code == 302
        assert test_history.read() == []

        empty_response = client.get(
            "/history/view"
        )

        assert empty_response.status_code == 200

        empty_page = empty_response.get_data(
            as_text=True
        )

        assert "Recorded sessions" in empty_page
        assert ">\n                0\n            </strong>" in empty_page
        assert "No sessions yet" in empty_page
        assert "There is no restoration status" in empty_page
        assert "No completed playback sessions have" in empty_page
        assert "summary-card-empty" in empty_page
        assert "Delete all" not in empty_page

        assert test_history._append(
            {
                **session,
                "session_id": "all-clear",
            }
        )

        all_clear_response = client.get(
            "/history/view"
        )

        assert all_clear_response.status_code == 200

        all_clear_page = all_clear_response.get_data(
            as_text=True
        )

        assert "All clear" in all_clear_page
        assert "Every session restored or" in all_clear_page
        assert "continued safely." in all_clear_page
        assert "summary-card-clear" in all_clear_page

        assert test_history.clear() == 1

        print("✓ Full history deletion secured")
        print("✓ Empty history summary displayed")
        print("✓ All-clear history summary displayed")

finally:

    routes.history_store = (
        original_history_store
    )
    routes.history_management_token = (
        original_history_token
    )

print()
print(
    "✓ Playback history page test passed"
)
