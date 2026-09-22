from app.api import routes
from app.api.server import OrionAPIServer
from app.secure_settings import (
    SecureSettingsError,
    SecureSettingsStore,
)


print("=" * 60)
print("ORION SETTINGS PAGE TEST")
print("=" * 60)
print()


class TestSecureSettings:

    def __init__(self):

        self.value = None
        self.fail = False

    def get(self, key, default=None):

        if self.fail:
            raise SecureSettingsError(
                "Private settings are unavailable."
            )

        return self.value or default

    def configured(self, key):

        return bool(self.get(key))

    def set(self, key, value):

        self.value = SecureSettingsStore.validate(
            key,
            value,
        )

    def delete(self, key):

        existed = self.value is not None
        self.value = None
        return existed


original_store = routes.secure_settings_store
store = TestSecureSettings()
routes.secure_settings_store = store

try:
    server = OrionAPIServer()
    client = server.app.test_client()

    response = client.get("/settings")
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Settings · StreamGaffer" in page
    assert "TMDb metadata" in page
    assert "Jellyfin" in page
    assert "Emby" in page
    assert "Emby's own dashboard" in page
    assert "32-character Emby API key" in page
    assert "Plex" in page
    assert "Finding an authentication token" in page
    assert (
        "https://support.plex.tv/articles/"
        "204059436-finding-an-authentication-token-x-plex-token/"
    ) in page
    assert "Kodi" in page
    assert "Not configured" in page
    assert 'type="password"' in page
    assert "Require authentication" in page
    assert "non-blank password" in page
    assert "valid only when Kodi's" in page
    assert routes.settings_management_token in page
    assert "no-store" in response.headers["Cache-Control"]
    assert "System profile" in page
    assert 'href="/setup"' in page
    assert "Export safe profile" in page
    assert "Validate and import" in page

    print("✓ Settings and profile controls render without exposing a key")

    missing_token = client.post(
        "/settings/tmdb",
        data={"action": "save", "api_key": "0" * 32},
    )
    assert missing_token.status_code == 403

    invalid = client.post(
        "/settings/tmdb",
        data={
            "token": routes.settings_management_token,
            "action": "save",
            "api_key": "invalid",
        },
        follow_redirects=True,
    )
    assert invalid.status_code == 200
    assert "32-character" in invalid.get_data(
        as_text=True
    )

    print("✓ Settings changes require a token and validation")

    key = "a" * 32
    saved = client.post(
        "/settings/tmdb",
        data={
            "token": routes.settings_management_token,
            "action": "save",
            "api_key": key,
        },
        follow_redirects=True,
    )
    saved_page = saved.get_data(as_text=True)

    assert saved.status_code == 200
    assert store.value == key
    assert "Configured" in saved_page
    assert "encrypted and saved" in saved_page
    assert key not in saved_page

    print("✓ TMDb key can be saved without being echoed")

    removed = client.post(
        "/settings/tmdb",
        data={
            "token": routes.settings_management_token,
            "action": "remove",
        },
        follow_redirects=True,
    )
    assert removed.status_code == 200
    assert store.value is None
    assert "was removed" in removed.get_data(
        as_text=True
    )

    print("✓ Saved TMDb key can be removed")

    jellyfin_key = "b" * 32
    jellyfin_saved = client.post(
        "/settings/jellyfin",
        data={
            "token": routes.settings_management_token,
            "action": "save",
            "api_key": jellyfin_key,
        },
        follow_redirects=True,
    )
    jellyfin_saved_page = jellyfin_saved.get_data(as_text=True)

    assert jellyfin_saved.status_code == 200
    assert store.value == jellyfin_key
    assert "encrypted and saved" in jellyfin_saved_page
    assert jellyfin_key not in jellyfin_saved_page

    print("✓ Jellyfin API key can be saved without being echoed")

    jellyfin_removed = client.post(
        "/settings/jellyfin",
        data={
            "token": routes.settings_management_token,
            "action": "remove",
        },
        follow_redirects=True,
    )
    assert jellyfin_removed.status_code == 200
    assert store.value is None
    assert "was removed" in jellyfin_removed.get_data(as_text=True)

    print("✓ Saved Jellyfin API key can be removed")

    emby_key = "c" * 32
    emby_saved = client.post(
        "/settings/emby",
        data={
            "token": routes.settings_management_token,
            "action": "save",
            "api_key": emby_key,
        },
        follow_redirects=True,
    )
    emby_saved_page = emby_saved.get_data(as_text=True)

    assert emby_saved.status_code == 200
    assert store.value == emby_key
    assert "Emby API key was encrypted and saved" in emby_saved_page
    assert emby_key not in emby_saved_page

    emby_bad = client.post(
        "/settings/emby",
        data={
            "token": routes.settings_management_token,
            "action": "save",
            "api_key": "not-a-key",
        },
        follow_redirects=True,
    )

    assert "32-character Emby API key" in emby_bad.get_data(as_text=True)
    assert store.value == emby_key

    emby_forbidden = client.post(
        "/settings/emby",
        data={"token": "wrong", "action": "save", "api_key": emby_key},
    )
    assert emby_forbidden.status_code == 403

    emby_removed = client.post(
        "/settings/emby",
        data={
            "token": routes.settings_management_token,
            "action": "remove",
        },
        follow_redirects=True,
    )
    assert emby_removed.status_code == 200
    assert store.value is None
    assert "Emby API key was removed" in emby_removed.get_data(as_text=True)

    print("✓ Emby API key can be saved without being echoed, and removed")

    plex_token = "y2yngKayswBWUiGazzv-"
    plex_saved = client.post(
        "/settings/plex",
        data={
            "token": routes.settings_management_token,
            "action": "save",
            "api_key": plex_token,
        },
        follow_redirects=True,
    )
    plex_saved_page = plex_saved.get_data(as_text=True)

    assert plex_saved.status_code == 200
    assert store.value == plex_token
    assert "encrypted and saved" in plex_saved_page
    assert plex_token not in plex_saved_page

    print("✓ Plex token can be saved without being echoed")

    plex_removed = client.post(
        "/settings/plex",
        data={
            "token": routes.settings_management_token,
            "action": "remove",
        },
        follow_redirects=True,
    )
    assert plex_removed.status_code == 200
    assert store.value is None
    assert "was removed" in plex_removed.get_data(as_text=True)

    print("✓ Saved Plex token can be removed")

    kodi_password = "hunter2"
    kodi_saved = client.post(
        "/settings/kodi",
        data={
            "token": routes.settings_management_token,
            "action": "save",
            "api_key": kodi_password,
        },
        follow_redirects=True,
    )
    kodi_saved_page = kodi_saved.get_data(as_text=True)

    assert kodi_saved.status_code == 200
    assert store.value == kodi_password
    assert "encrypted and saved" in kodi_saved_page
    assert kodi_password not in kodi_saved_page

    print("✓ Kodi password can be saved without being echoed")

    kodi_removed = client.post(
        "/settings/kodi",
        data={
            "token": routes.settings_management_token,
            "action": "remove",
        },
        follow_redirects=True,
    )
    assert kodi_removed.status_code == 200
    assert store.value is None
    assert "was removed" in kodi_removed.get_data(as_text=True)

    print("✓ Saved Kodi password can be removed")

    store.fail = True
    unavailable = client.get("/settings")
    unavailable_page = unavailable.get_data(
        as_text=True
    )
    assert unavailable.status_code == 200
    assert "Needs attention" in unavailable_page
    assert "Private settings are unavailable" in unavailable_page

    print("✓ Secure-storage failures are harmless and visible")

finally:
    routes.secure_settings_store = original_store

print()
print("✓ Orion settings page test passed")
