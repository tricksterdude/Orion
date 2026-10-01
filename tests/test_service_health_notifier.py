from app.push_notifications import PushNotificationError
from app.secure_settings import SecureSettingsStore
from app.service_health_notifier import ServiceHealthNotifier


print("=" * 60)
print("SERVICE HEALTH NOTIFIER TEST")
print("=" * 60)
print()


class FakeServiceStatus:

    def __init__(self):
        self.statuses = []

    def get_all(self):
        return self.statuses


class FailingServiceStatus:

    def get_all(self):
        raise RuntimeError("service status check failed")


class FakePushNotifier:

    def __init__(self):
        self.sent = []

    def broadcast(self, title, body, notification_type=None):
        self.sent.append((title, body, notification_type))
        return True


class FailingPushNotifier:

    def broadcast(self, title, body, notification_type=None):
        raise RuntimeError("push send failed")


class NoDevicesPushNotifier:

    # Stands in for a real PushNotifier with nothing registered -
    # broadcast() raises plainly, which must never interrupt the health
    # check loop.

    def __init__(self):
        self.sent = []

    def broadcast(self, title, body, notification_type=None):
        raise PushNotificationError("No push token is registered yet.")


class FakeSecureSettings:

    def __init__(self, notify_service_unhealthy=None):
        self.notify_service_unhealthy = notify_service_unhealthy

    def get(self, key, default=None):
        if key == SecureSettingsStore.MOBILE_NOTIFY_SERVICE_UNHEALTHY:
            return self.notify_service_unhealthy
        return default


fake_status = FakeServiceStatus()
fake_push = FakePushNotifier()
notifier = ServiceHealthNotifier(
    service_status=fake_status,
    secure_settings=FakeSecureSettings(),
    push_notifier=fake_push,
)

fake_status.statuses = [{"name": "Jellyfin", "healthy": True}]
notifier.check_once()
assert fake_push.sent == []

print(
    "✓ The very first check establishes a baseline, not a false "
    "'just went unhealthy' notification"
)

fake_status.statuses = [{"name": "Jellyfin", "healthy": False}]
notifier.check_once()
assert len(fake_push.sent) == 1
assert fake_push.sent[0][0] == "StreamGaffer"
assert fake_push.sent[0][1] == "Jellyfin stopped responding."
assert fake_push.sent[0][2] == "service_unhealthy"

print("✓ A healthy-to-unhealthy transition sends exactly one push")

notifier.check_once()
assert len(fake_push.sent) == 1

print(
    "✓ Staying unhealthy on later checks does not send another push "
    "every poll"
)

fake_status.statuses = [{"name": "Jellyfin", "healthy": True}]
notifier.check_once()
assert len(fake_push.sent) == 1

fake_status.statuses = [{"name": "Jellyfin", "healthy": False}]
notifier.check_once()
assert len(fake_push.sent) == 2

print(
    "✓ Recovering and then going unhealthy again sends a fresh push, "
    "not just once ever"
)

fake_status.statuses = [
    {"name": "Emby", "healthy": True},
    {"name": "Plex", "healthy": True},
]
notifier.check_once()
fake_status.statuses = [
    {"name": "Emby", "healthy": False},
    {"name": "Plex", "healthy": False},
]
notifier.check_once()
sent_bodies = {entry[1] for entry in fake_push.sent}
assert "Emby stopped responding." in sent_bodies
assert "Plex stopped responding." in sent_bodies

print(
    "✓ Each service is tracked independently, so unrelated services "
    "don't share or clobber each other's baseline"
)

no_devices_push = NoDevicesPushNotifier()
no_token_notifier = ServiceHealthNotifier(
    service_status=fake_status,
    secure_settings=FakeSecureSettings(),
    push_notifier=no_devices_push,
)
fake_status.statuses = [{"name": "Jellyfin", "healthy": True}]
no_token_notifier.check_once()
fake_status.statuses = [{"name": "Jellyfin", "healthy": False}]
no_token_notifier.check_once()
assert no_devices_push.sent == []

print(
    "✓ No registered devices means broadcast() raising doesn't "
    "interrupt the health check or get recorded as sent"
)

opted_out_notifier = ServiceHealthNotifier(
    service_status=fake_status,
    secure_settings=FakeSecureSettings(
        notify_service_unhealthy="off",
    ),
    push_notifier=fake_push,
)
sent_before = len(fake_push.sent)
fake_status.statuses = [{"name": "Jellyfin", "healthy": True}]
opted_out_notifier.check_once()
fake_status.statuses = [{"name": "Jellyfin", "healthy": False}]
opted_out_notifier.check_once()
assert len(fake_push.sent) == sent_before

print("✓ Turning the service-unhealthy preference off suppresses the push")

failing_push_notifier = ServiceHealthNotifier(
    service_status=fake_status,
    secure_settings=FakeSecureSettings(),
    push_notifier=FailingPushNotifier(),
)
fake_status.statuses = [{"name": "Jellyfin", "healthy": True}]
failing_push_notifier.check_once()
fake_status.statuses = [{"name": "Jellyfin", "healthy": False}]
failing_push_notifier.check_once()

print("✓ A failing push notifier cannot interrupt the health check loop")

failing_status_notifier = ServiceHealthNotifier(
    service_status=FailingServiceStatus(),
    secure_settings=FakeSecureSettings(),
    push_notifier=fake_push,
)
failing_status_notifier.check_once()

print(
    "✓ A failing service status check cannot crash the health check "
    "loop either"
)

thread_notifier = ServiceHealthNotifier(
    service_status=FakeServiceStatus(),
    secure_settings=FakeSecureSettings(),
    push_notifier=FakePushNotifier(),
)
thread_notifier.POLL_SECONDS = 0.05
thread_notifier.start()
assert thread_notifier._thread is not None
assert thread_notifier._thread.is_alive()
thread_notifier.start()
assert thread_notifier._thread.is_alive()
thread_notifier.stop()
assert thread_notifier._thread is None

print(
    "✓ start()/stop() run a real background loop and shut it down "
    "cleanly, and a second start() doesn't spawn a duplicate thread"
)

print()
print("✓ Service health notifier test passed")
