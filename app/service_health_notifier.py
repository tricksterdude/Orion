import threading

from app.push_notifications import push_notifier as default_push_notifier
from app.secure_settings import SecureSettingsStore


class ServiceHealthNotifier:
    """Pushes a mobile notification when a configured service goes
    unhealthy - not something anything else in StreamGaffer already
    watches for in the background. Unlike CinemaStateMonitor's
    receiver-disconnect/cinema-mismatch pushes, which piggyback on a
    poll loop that already runs during playback, service health has to
    be watched independently of whether anything is playing, so this
    runs its own lightweight loop.
    """

    POLL_SECONDS = 120.0

    def __init__(
        self,
        service_status,
        secure_settings=None,
        push_notifier=None,
    ):

        self.service_status = service_status
        self.secure_settings = (
            secure_settings or SecureSettingsStore()
        )
        self.push_notifier = push_notifier or default_push_notifier

        # Only a service seen healthy on a previous check and now
        # unhealthy is worth waking someone up for - not one that has
        # simply never been checked yet (e.g. right after startup) and
        # not one still unhealthy on a later check, which would
        # otherwise fire again every poll for as long as it stays down.
        self._last_healthy = {}
        self._stop_event = threading.Event()
        self._thread = None

    @staticmethod
    def _friendly_name(name):

        text = str(name or "").strip()
        return (text[:1].upper() + text[1:]) if text else "A service"

    def check_once(self):

        try:
            statuses = self.service_status.get_all()
        except Exception:
            return

        for service in statuses:
            name = service.get("name")
            healthy = service.get("healthy")
            previous = self._last_healthy.get(name)
            self._last_healthy[name] = healthy

            if previous is True and healthy is False:
                self._notify(name)

    def _notify(self, service_name):

        try:
            fcm_token = self.secure_settings.get(
                SecureSettingsStore.MOBILE_PUSH_TOKEN
            )

            if not fcm_token:
                return

            if (
                self.secure_settings.get(
                    SecureSettingsStore.MOBILE_NOTIFY_SERVICE_UNHEALTHY
                )
                == "off"
            ):
                return

            self.push_notifier.send(
                fcm_token,
                "StreamGaffer",
                f"{self._friendly_name(service_name)} stopped "
                "responding.",
            )
        except Exception:
            # A failed notification must never interrupt the health
            # loop itself.
            pass

    def _run(self):

        while not self._stop_event.is_set():
            self.check_once()
            self._stop_event.wait(self.POLL_SECONDS)

    def start(self):

        if self._thread is not None:
            return

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="orion-service-health-notifier",
            daemon=True,
        )
        self._thread.start()

    def stop(self):

        self._stop_event.set()

        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
