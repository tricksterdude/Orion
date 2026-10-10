"""Saves to the private settings file from several threads, each through
its own store object (as the app does), must neither lose a setting nor
fail with "could not save"."""

import threading
from pathlib import Path
from tempfile import TemporaryDirectory

from app.secure_settings import SecureSettingsError, SecureSettingsStore


class TestProtector:

    def protect(self, value):

        return b"protected:" + value[::-1]

    def unprotect(self, value):

        if not value.startswith(b"protected:"):
            raise ValueError("invalid protected value")

        return value[len(b"protected:"):][::-1]


KEYS = [
    ("jellyfin.api_key", "a" * 32),
    ("emby.api_key", "b" * 32),
    ("plex.token", "p" * 20),
    ("kodi.password", "kodi-password"),
    ("vlc.password", "vlc-password"),
    ("tmdb.api_key", "0123456789abcdef0123456789abcdef"),
]

with TemporaryDirectory() as directory:

    path = Path(directory) / "secure_settings.json"
    errors = []
    start = threading.Event()

    def save(key, value):
        store = SecureSettingsStore(path=path, protector=TestProtector())
        start.wait()
        try:
            for _ in range(15):
                store.set(key, value)
        except SecureSettingsError as error:
            errors.append(error)

    threads = [
        threading.Thread(target=save, args=pair) for pair in KEYS
    ]

    for thread in threads:
        thread.start()

    start.set()

    for thread in threads:
        thread.join()

    assert errors == [], errors

    reader = SecureSettingsStore(path=path, protector=TestProtector())

    for key, value in KEYS:
        assert reader.get(key) == value, key

    leftovers = [
        item.name for item in Path(directory).iterdir()
        if item.name.endswith(".tmp")
    ]
    assert leftovers == [], leftovers

    print("✓ Six stores saving at once lose nothing, raise nothing and "
          "leave no temporary files behind")

    for key, _ in KEYS:
        assert reader.delete(key) is True

    assert not path.exists()

    print("✓ Deleting every key removes the file")

print()
print("✓ Secure settings concurrency test passed")
