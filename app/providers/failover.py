import copy
import json
import threading
from pathlib import Path

from app.health_manager import HealthManager
from app.local_configuration import services_config_path


class ProviderHealth:

    SERVICE_MARKERS = {
        "AIOStreams": ("aiostreams",),
        "Nuvio": ("aiostreams",),
        "UsenetStreamer": ("usenetstreamer",),
    }

    def __init__(
        self,
        health_manager=None,
        services_path=None,
    ):

        self.health = health_manager or HealthManager()
        self.services_path = Path(
            services_path or services_config_path()
        )

    def _services(self):

        try:
            document = json.loads(
                self.services_path.read_text(
                    encoding="utf-8"
                )
            )
        except (OSError, ValueError, TypeError):
            return []

        services = document.get("services", [])

        return services if isinstance(services, list) else []

    @staticmethod
    def _service_text(service):

        return " ".join(
            str(service.get(field) or "")
            for field in ("name", "container")
        ).casefold()

    def check(self, name, provider):

        try:
            available = bool(provider.is_available())
        except Exception:
            available = False

        if not available:
            return {
                "available": False,
                "healthy": False,
            }

        markers = self.SERVICE_MARKERS.get(name, ())
        matching = [
            service
            for service in self._services()
            if isinstance(service, dict)
            and any(
                marker in self._service_text(service)
                for marker in markers
            )
        ]

        if not matching:
            return {
                "available": True,
                "healthy": True,
            }

        healthy = False

        for service in matching:
            url = service.get("url")

            if not url:
                continue

            try:
                if self.health.check(url).get("healthy"):
                    healthy = True
                    break
            except Exception:
                continue

        return {
            "available": True,
            "healthy": healthy,
        }


class ProviderFailoverStatus:

    def __init__(self):

        self._lock = threading.Lock()
        self._state = self._default()

    @staticmethod
    def _default():

        return {
            "enabled": False,
            "state": "disabled",
            "label": "All playback connections monitored",
            "summary": (
                "Enabled playback connections are monitored independently."
            ),
            "preferred": None,
            "backup": None,
            "active": [],
        }

    def set(self, state):

        safe = self._default()
        safe.update(
            {
                key: state.get(key)
                for key in safe
                if key in state
            }
        )
        safe["enabled"] = bool(safe["enabled"])
        safe["active"] = [
            str(name)
            for name in (safe.get("active") or [])
        ]

        with self._lock:
            self._state = safe

    def get(self):

        with self._lock:
            return copy.deepcopy(self._state)


provider_failover_status = ProviderFailoverStatus()
