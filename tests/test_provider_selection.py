import time

from app.managers.provider_manager import ProviderManager


print("=" * 60)
print("PLAYBACK PROVIDER SELECTION TEST")
print("=" * 60)
print()


class FakeProvider:

    name = "Fake"

    def __init__(
        self,
        session,
        on_playback=None,
        on_stopped=None,
    ):

        self.session = session
        self.started = False
        self.stopped = False

    def is_available(self):

        return True

    def start(self):

        self.started = True

    def stop(self):

        self.stopped = True


session = object()
manager = ProviderManager(
    session,
    enabled_providers=["Enabled", "Unknown"],
    provider_types={"Enabled": FakeProvider},
)

assert len(manager.providers) == 1
assert manager.providers[0].session is session

manager.start()
assert manager.providers[0].started

manager.stop()
assert manager.providers[0].stopped

print("✓ Only enabled, supported playback providers are started")

disabled = ProviderManager(
    session,
    enabled_providers=[],
    provider_types={"Enabled": FakeProvider},
)
assert disabled.providers == []

print("✓ Playback providers can be disabled by local profile")


class LateProvider:

    name = "Late"

    def __init__(
        self,
        session,
        on_playback=None,
        on_stopped=None,
    ):

        self.session = session
        self.available = False
        self.started = False
        self.stopped = False

    def is_available(self):

        return self.available

    def start(self):

        self.started = True

    def stop(self):

        self.stopped = True


def wait_for(predicate, timeout=2):
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)

    return False


# A provider unavailable at the exact moment Orion starts - such as
# Jellyfin's Docker container still coming up after a reboot - was
# previously skipped forever, with no way to join later short of a
# manual restart.
late_manager = ProviderManager(
    session,
    enabled_providers=["Late"],
    provider_types={"Late": LateProvider},
    startup_retry_interval=0.02,
)
late_provider = late_manager.providers[0]

late_manager.start()
assert late_provider.started is False

late_provider.available = True

assert wait_for(lambda: late_provider.started is True)
assert late_manager._started == {"Late"}

late_manager.stop()
assert late_provider.stopped is True

print(
    "✓ A provider unavailable at startup joins automatically once "
    "it becomes reachable"
)

from app.providers.playback.emby import EmbyPlaybackProvider
from app.setup_profile import SetupProfileManager

assert ProviderManager.PROVIDERS["Emby"] is EmbyPlaybackProvider
assert EmbyPlaybackProvider.name == "Emby"
# Everything Setup can offer is something the manager can start.
assert set(SetupProfileManager.SUPPORTED_PROVIDERS) == set(
    ProviderManager.PROVIDERS
)

print("✓ Emby is a selectable playback provider")

print()
print("✓ Playback provider selection test passed")
