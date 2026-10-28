from pathlib import Path
from tempfile import TemporaryDirectory

from app.api import routes
from app.api.server import OrionAPIServer
from app.playback.history import PlaybackHistory


print("=" * 60)
print("PLAYBACK HISTORY PAGE TEST")
print("=" * 60)
print()

NO_VERIFICATION_TEXT = (
    "not HDMI proof",
    "not HDR proof",
    "not receiver input proof",
    "not received-audio proof",
    "TV output not measured",
    "not measured",
    "Television / picture proof",
    "Endpoint only",
    "Listening-mode label only",
    "verification unavailable",
    "verification unclear",
    "Independent",
    "Picture check gave mixed results",
    "Audio check gave mixed results",
    "could not report",
    "Signal reported by",
)

original_history_store = (
    routes.history_store
)
original_history_token = (
    routes.history_management_token
)
original_secure_settings_store = (
    routes.secure_settings_store
)


class InMemorySecureSettings:

    # Keeps the history form's signing secret out of the real private
    # settings file while this test runs.
    def __init__(self):

        self.values = {}

    def get(self, key, default=None):

        return self.values.get(key, default)

    def set(self, key, value):

        self.values[key] = value


routes.secure_settings_store = InMemorySecureSettings()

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

        server = OrionAPIServer()
        client = server.app.test_client()

        response = client.get(
            "/history/view"
        )

        assert response.status_code == 200

        page = response.get_data(
            as_text=True
        )

        page_token = client.get_cookie(
            routes.history_token_cookie, path="/history"
        ).value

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
        assert "Matches the HDR support you set for your display" in page
        assert "Compatible with configured HDR capability" not in page
        assert "Dolby TrueHD" in page
        assert "Dolby Atmos" in page
        assert "7.1" in page
        assert "48.0 kHz" in page
        assert "4000 kbps" in page
        assert "DENON-AVR HDMI" in page
        assert "Dolby Access" in page
        assert "(Windows Atmos app):" in page
        assert "Denon / Marantz" in page
        assert "DOLBY ATMOS" in page
        assert "Windows display mode" in page
        assert "Windows display request" not in page
        assert "(the 23.976 mode)" in page
        assert "played" in page
        assert "Dynamic range / duration" not in page

        # Rule 0: no configured device can report the signal, so nothing
        # about proof or verification is shown at all.
        for phrase in NO_VERIFICATION_TEXT:
            assert phrase not in page, phrase
        assert "Exact immersive mode" not in page
        assert "Matches stream audio" not in page
        assert "Does not match stream audio" not in page
        assert "Spatial format switched automatically" in page
        assert "Previous spatial format restored" in page
        assert "Receiver prepared automatically" in page
        assert "input, unmute" in page
        assert "Receiver session completed safely" in page
        assert "AVR prepared automatically" not in page
        assert "AVR session completed safely" not in page
        assert "AV receiver" not in page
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

        # Another web app on localhost can plant its own cookie (cookies
        # are shared across ports) and post a matching form value; only
        # a token StreamGaffer signed itself is accepted.
        assert test_history._append(
            {
                **session,
                "session_id": "forged-target",
            }
        )
        before_forgery = len(test_history.read())

        for forged in (
            "attacker-chosen-value",
            "nonce.not-a-real-signature",
            "nonce." + "0" * 64,
            ".",
            "caf\u00e9.caf\u00e9",
        ):
            forging_client = server.app.test_client()
            forging_client.set_cookie(
                routes.history_token_cookie,
                forged,
                path="/history",
            )
            forged_response = forging_client.post(
                "/history/forged-target/delete",
                data={"token": forged},
            )
            assert forged_response.status_code == 403, forged
            assert forging_client.post(
                "/history/delete-all",
                data={"token": forged},
            ).status_code == 403, forged

        assert len(test_history.read()) == before_forgery

        # A token signed with a different secret is refused too.
        other_nonce = "abc"
        other_signature = routes.hmac.new(
            b"some-other-secret", other_nonce.encode(), "sha256"
        ).hexdigest()
        foreign_token = other_nonce + "." + other_signature
        foreign_client = server.app.test_client()
        foreign_client.set_cookie(
            routes.history_token_cookie,
            foreign_token,
            path="/history",
        )
        assert foreign_client.post(
            "/history/forged-target/delete",
            data={"token": foreign_token},
        ).status_code == 403

        # A real token in the cookie but a different value in the form
        # is refused as well.
        assert client.post(
            "/history/forged-target/delete",
            data={"token": routes._new_signed_history_token()},
        ).status_code == 403
        assert len(test_history.read()) == before_forgery

        # An invalid cookie is replaced by a fresh signed one on the
        # next page view, so a stale or planted cookie fixes itself.
        stale_client = server.app.test_client()
        stale_client.set_cookie(
            routes.history_token_cookie,
            "planted-by-another-app",
            path="/history",
        )
        stale_page = stale_client.get("/history/view")
        refreshed = stale_client.get_cookie(
            routes.history_token_cookie, path="/history"
        ).value
        assert refreshed != "planted-by-another-app"
        assert routes._history_token_is_signed(refreshed)
        assert refreshed in stale_page.get_data(as_text=True)

        assert test_history.delete("forged-target") is True

        print(
            "✓ Planted, forged and foreign-signed history tokens are "
            "refused; a stale cookie is replaced"
        )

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

        def render_history(**changes):

            assert test_history._append(
                {**session, "session_id": "capability", **changes}
            )
            rendered = client.get("/history/view")
            assert rendered.status_code == 200
            assert test_history.clear() == 1
            return rendered.get_data(as_text=True)

        # A real LG television and Denon receiver today: they report their
        # own state but cannot report the incoming signal.
        lg_without_signal = {
            "adapter": "lg_webos",
            "name": "LG webOS",
            "available": True,
            "model": "LG C3",
            "power": "on",
            "picture_mode": "Game",
            "foreground_app": "HDMI 2",
            "capabilities": {
                "power_state": True,
                "picture_mode": True,
                "signal_resolution": False,
                "signal_refresh_rate": False,
                "signal_dynamic_range": False,
            },
            "output_verified": False,
            "signal": None,
        }
        denon_without_signal = {
            **session["receiver"],
            "capabilities": {
                "sound_mode": True,
                "signal_format": False,
            },
            "signal": None,
        }
        windows_output = {
            "name": "2 - DENON-AVR (Intel(R) Display Audio)",
            "active": True,
            "form_factor": "HDMI/display audio",
        }

        incapable_page = render_history(
            television=lg_without_signal,
            receiver=denon_without_signal,
            audio_output=windows_output,
        )

        assert "LG C3" in incapable_page
        assert "Picture preset: Game" in incapable_page
        assert "Active input: HDMI 2" in incapable_page
        assert "Listening mode: DOLBY ATMOS" in incapable_page
        assert "DENON-AVR (Intel" in incapable_page
        assert "2 - DENON-AVR" not in incapable_page
        for phrase in NO_VERIFICATION_TEXT:
            assert phrase not in incapable_page, phrase

        print("✓ Devices that cannot report the signal add no verification text")

        capable_television = {
            **lg_without_signal,
            "capabilities": {
                **lg_without_signal["capabilities"],
                "signal_resolution": True,
                "signal_refresh_rate": True,
                "signal_dynamic_range": True,
            },
        }
        capable_receiver = {
            **denon_without_signal,
            "capabilities": {
                "sound_mode": True,
                "signal_format": True,
            },
        }

        verified_page = render_history(
            television={
                **capable_television,
                "signal": {
                    "status": "verified",
                    "independently_observed": True,
                    "resolution": "3840x2160",
                    "refresh_hz": 23.976,
                    "dynamic_range": "HDR10",
                },
            },
            receiver={
                **capable_receiver,
                "signal": {
                    "status": "verified",
                    "independently_observed": True,
                    "audio_format": "Dolby Atmos",
                },
            },
        )

        assert (
            "Signal reported by the television: 3840x2160 "
            in verified_page
        )
        assert "23.976 Hz" in verified_page
        assert (
            "Signal reported by the receiver: Dolby Atmos."
            in verified_page
        )
        assert "mixed results" not in verified_page
        assert "could not report" not in verified_page

        mixed_page = render_history(
            television={
                **capable_television,
                "signal": {
                    "status": "verified",
                    "resolution": "3840x2160",
                },
            },
            receiver={
                **capable_receiver,
                "signal": {
                    "status": "verified",
                    "independently_observed": True,
                    "audio_format": "Not A Real Format",
                },
            },
        )

        assert "Picture check gave mixed results" in mixed_page
        assert "Audio check gave mixed results" in mixed_page
        assert "Signal reported by" not in mixed_page

        unreadable_page = render_history(
            television={**capable_television, "signal": None},
            receiver={**capable_receiver, "signal": None},
        )

        assert "could not report the" in unreadable_page
        assert "picture signal this time" in unreadable_page
        assert "audio format this time" in unreadable_page
        assert "mixed results" not in unreadable_page

        print("✓ Capable devices show verified, mixed and could-not-read results")

        native_rate_page = render_history(
            playback={**session["playback"], "fps": 24.0},
            cinema={
                "current_mode": {"refresh": 120},
                "target_mode": {"refresh": 24},
                "switched": True,
            },
        )

        assert "24 Hz" in native_rate_page
        assert "(the 24.0 mode)" not in native_rate_page
        assert "(the 23.976 mode)" not in native_rate_page

        print("✓ Only fractional refresh modes get an explanatory label")

finally:

    routes.history_store = (
        original_history_store
    )
    routes.history_management_token = (
        original_history_token
    )
    routes.secure_settings_store = (
        original_secure_settings_store
    )

print()
print(
    "✓ Playback history page test passed"
)
