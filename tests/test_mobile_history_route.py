from pathlib import Path
from tempfile import TemporaryDirectory

from app.api import routes
from app.api.server import OrionAPIServer
from app.playback.history import PlaybackHistory
from app.secure_settings import SecureSettingsStore
from app.mobile_tls import allow_plain_mobile_for_tests

# The running app only answers the mobile API over its encrypted port.
# This test drives those routes through Flask's plain test client, so
# it uses the tests-only opt-in (see app/mobile_tls.py).
allow_plain_mobile_for_tests()


print("=" * 60)
print("MOBILE HISTORY ROUTE TEST")
print("=" * 60)
print()


class FakeSecureSettingsStore:

    def __init__(self, token=None):

        self.token = token

    def get(self, key, default=None):

        if key == SecureSettingsStore.MOBILE_API_TOKEN:
            return self.token

        return default

    def set(self, key, value):

        if key == SecureSettingsStore.MOBILE_API_TOKEN:
            self.token = value


def profile_with(mobile_api_enabled, network_access_enabled=True):

    return {
        "media": {
            "playback": {
                "player": "Stremio",
                "network_access_enabled": network_access_enabled,
                "mobile_api_enabled": mobile_api_enabled,
            }
        }
    }


original_history_store = routes.history_store
original_snapshot = routes.setup_profile_manager.snapshot
original_store = routes.secure_settings_store

fake_store = FakeSecureSettingsStore(token="a-real-token-value-1234567890ab")

routes.setup_profile_manager.snapshot = (
    lambda: profile_with(mobile_api_enabled=True)
)
routes.secure_settings_store = fake_store

try:

    with TemporaryDirectory() as directory:

        history_path = Path(directory) / "playback_history.jsonl"

        test_history = PlaybackHistory(history_path)

        clean_title_session = {
            "session_id": "session-clean",
            "started_at": "2026-09-28T19:00:00+00:00",
            "duration_seconds": 5820,
            "playback": {
                "title": "Avatar: Fire and Ash",
                "filename": (
                    "http://localhost:3500/debrid/"
                    "Avatar.Fire.and.Ash.2025.mkv"
                ),
                "resolution": "3840x2160",
                "dynamic_range": "Dolby Vision",
                "immersive_audio": "Dolby Atmos",
                "source": "AIOStreams",
            },
        }

        raw_filename_session = {
            "session_id": "session-raw",
            "started_at": "2026-09-28T17:00:00+00:00",
            "duration_seconds": 3600,
            "playback": {
                "title": "The.Matrix.1999.2160p.BluRay.mkv",
                "filename": "The.Matrix.1999.2160p.BluRay.mkv",
                "resolution": "3840x2160",
                "dynamic_range": "HDR10",
                "audio_codec": "DTS-HD Master Audio",
                "immersive_audio": None,
                "source": "mpv",
            },
        }

        assert test_history._append(raw_filename_session)
        assert test_history._append(clean_title_session)

        routes.history_store = test_history

        client = OrionAPIServer().app.test_client()

        no_token = client.get("/api/mobile/history")

        assert no_token.status_code == 403

        print("✓ Missing bearer token is refused")

        response = client.get(
            "/api/mobile/history",
            headers={
                "Authorization": "Bearer a-real-token-value-1234567890ab"
            },
        )

        assert response.status_code == 200
        assert "no-store" in response.headers["Cache-Control"]

        sessions = response.get_json()["sessions"]

        assert len(sessions) == 2
        assert set(sessions[0]) == {
            "session_id",
            "title",
            "resolution",
            "hdr",
            "audio_format",
            "started_at",
            "duration_seconds",
            "player",
        }

        print(
            "✓ Each entry is a small, glanceable shape - not the full "
            "technical session record"
        )

        newest_first = [entry["session_id"] for entry in sessions]
        assert newest_first == ["session-clean", "session-raw"]

        print("✓ Sessions come back newest first")

        clean_entry = sessions[0]
        assert clean_entry["title"] == "Avatar: Fire and Ash"
        assert clean_entry["resolution"] == "3840x2160"
        assert clean_entry["hdr"] == "Dolby Vision"
        assert clean_entry["audio_format"] == "Dolby Atmos"
        assert clean_entry["player"] == "AIOStreams"
        assert clean_entry["duration_seconds"] == 5820

        print(
            "✓ A real, already-clean title is left exactly as reported"
        )

        raw_entry = sessions[1]
        assert raw_entry["title"] == "The Matrix (1999)"

        print(
            "✓ A title that is actually just the raw filename is "
            "cleaned up the same way the current-playback status is"
        )

        assert raw_entry["audio_format"] == "DTS-HD Master Audio"

        print(
            "✓ A plain (non-immersive) track shows its real codec "
            "label instead of no badge at all"
        )

        limited = client.get(
            "/api/mobile/history?limit=1",
            headers={
                "Authorization": "Bearer a-real-token-value-1234567890ab"
            },
        ).get_json()

        assert len(limited["sessions"]) == 1
        assert limited["sessions"][0]["session_id"] == "session-clean"

        print("✓ A limit query parameter is honoured")

        invalid_limit = client.get(
            "/api/mobile/history?limit=not-a-number",
            headers={
                "Authorization": "Bearer a-real-token-value-1234567890ab"
            },
        )

        assert invalid_limit.status_code == 200
        assert len(invalid_limit.get_json()["sessions"]) == 2

        print(
            "✓ An invalid limit falls back to the default rather than "
            "erroring"
        )

        AUTH = {
            "Authorization": "Bearer a-real-token-value-1234567890ab"
        }

        no_token_delete = client.post(
            "/api/mobile/history/session-raw/delete"
        )
        assert no_token_delete.status_code == 403

        print("✓ Missing bearer token is refused for delete too")

        deleted = client.post(
            "/api/mobile/history/session-raw/delete", headers=AUTH
        )
        assert deleted.status_code == 200
        assert deleted.get_json()["ok"] is True

        remaining = client.get(
            "/api/mobile/history", headers=AUTH
        ).get_json()["sessions"]
        assert [entry["session_id"] for entry in remaining] == [
            "session-clean"
        ]

        print(
            "✓ Deleting a history entry actually removes it, confirmed "
            "by re-reading the list afterwards"
        )

        already_gone = client.post(
            "/api/mobile/history/session-raw/delete", headers=AUTH
        )
        assert already_gone.status_code == 404
        assert already_gone.get_json()["ok"] is False

        print(
            "✓ Deleting an entry that's already gone is refused with "
            "404, not a false-positive 200"
        )

        no_token_clear = client.post("/api/mobile/history/clear")
        assert no_token_clear.status_code == 403

        cleared = client.post("/api/mobile/history/clear", headers=AUTH)
        assert cleared.status_code == 200
        cleared_body = cleared.get_json()
        assert cleared_body["ok"] is True
        assert cleared_body["deleted_count"] == 1

        empty = client.get(
            "/api/mobile/history", headers=AUTH
        ).get_json()["sessions"]
        assert empty == []

        print(
            "✓ Clearing history removes every remaining entry and "
            "reports how many were deleted"
        )

        already_empty = client.post(
            "/api/mobile/history/clear", headers=AUTH
        )
        assert already_empty.status_code == 200
        assert already_empty.get_json()["deleted_count"] == 0
        assert "already empty" in already_empty.get_json()["message"]

        print(
            "✓ Clearing an already-empty history is a harmless no-op, "
            "not an error"
        )

        # Real shapes from Richard's own history, 2026-10-02: MPC-HC
        # and MPC-BE report the bare file name as the title while the
        # filename is the full Windows path, so the two never match
        # byte for byte. mpv drops the extension from its own
        # media-title. Both were still showing raw in the iPhone's
        # recently-watched list.
        mpc_path_session = {
            "session_id": "session-mpc",
            "started_at": "2026-09-28T16:00:00+00:00",
            "duration_seconds": 1800,
            "playback": {
                "title": (
                    "Good.Luck.Have.Fun.Dont.Die.2025.iNTERNAL."
                    "BluRay.1080p.REMUX.AVC.Atmos.DTS-HD.MA.7.1-"
                    "Aisha.mkv"
                ),
                "filename": (
                    "C:\\Media\\Movies\\Good.Luck.Have.Fun.Dont.Die."
                    "2025.iNTERNAL.BluRay.1080p.REMUX.AVC.Atmos."
                    "DTS-HD.MA.7.1-Aisha.mkv"
                ),
                "source": "MPC-HC",
            },
        }
        mpv_stem_session = {
            "session_id": "session-mpv-stem",
            "started_at": "2026-09-28T15:00:00+00:00",
            "duration_seconds": 1200,
            "playback": {
                "title": "The.Matrix.1999.2160p.BluRay",
                "filename": "C:\\Media\\The.Matrix.1999.2160p.BluRay.mkv",
                "source": "mpv",
            },
        }
        real_title_session = {
            "session_id": "session-real-title",
            "started_at": "2026-09-28T14:00:00+00:00",
            "duration_seconds": 600,
            "playback": {
                "title": "Led Zeppelin - The Song Remains the Same",
                "filename": (
                    "/media/movies/Led.Zeppelin.The.Song.Remains."
                    "the.Same.1976.1080p.BluRay.REMUX.VC-1.TrueHD."
                    "5.1-maniac.mkv"
                ),
                "source": "Jellyfin",
            },
        }

        assert test_history._append(real_title_session)
        assert test_history._append(mpv_stem_session)
        assert test_history._append(mpc_path_session)

        tidied = {
            entry["session_id"]: entry["title"]
            for entry in client.get(
                "/api/mobile/history", headers=AUTH
            ).get_json()["sessions"]
        }

        assert tidied["session-mpc"] == (
            "Good Luck Have Fun Dont Die (2025)"
        )

        print(
            "✓ MPC-HC/MPC-BE's bare file name (with the full Windows "
            "path as the filename) is cleaned too - this is what the "
            "iPhone's recently-watched list was still showing raw"
        )

        assert tidied["session-mpv-stem"] == "The Matrix (1999)"

        print("✓ mpv's extension-less media title is cleaned as well")

        assert tidied["session-real-title"] == (
            "Led Zeppelin - The Song Remains the Same"
        )

        print(
            "✓ A real title from Jellyfin/Emby is still left exactly "
            "as reported, even though the filename next to it is raw"
        )

finally:

    routes.history_store = original_history_store
    routes.setup_profile_manager.snapshot = original_snapshot
    routes.secure_settings_store = original_store

print()
print("✓ Mobile history route test passed")
