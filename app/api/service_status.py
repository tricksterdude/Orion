import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

from app.api.service_names import service_slug
from app.health_manager import HealthManager
from app.local_configuration import services_config_path


class ServiceStatus:

    def __init__(
        self,
        service_manager=None,
        health_manager=None,
    ):

        self.service_manager = (
            service_manager
        )

        if service_manager is None:

            self.services = (
                self._load_configured_services()
            )

        else:

            self.services = (
                service_manager.get_all()
            )

        if health_manager is None:

            health_manager = HealthManager()

        self.health = health_manager

    @staticmethod
    def _load_configured_services():

        config_path = services_config_path()

        with config_path.open(
            "r",
            encoding="utf-8",
        ) as file:

            data = json.load(file)

        return [
            SimpleNamespace(**service)
            for service in data["services"]
        ]

    def reload(self):

        if self.service_manager is None:

            self.services = (
                self._load_configured_services()
            )

        else:

            self.services = (
                self.service_manager.get_all()
            )

        return self.services

    @staticmethod
    def _slug(name):

        return service_slug(name)

    @staticmethod
    def _health_url(service):

        health_url = getattr(service, "health_url", None)

        if health_url:
            return health_url

        url = service.url

        # Plex answers almost nothing without an X-Plex-Token, including
        # its web root, so an unauthenticated check against the plain
        # URL gets a 401 and reports a working server as offline.
        # /identity is Plex's documented unauthenticated endpoint. This
        # covers services added before health_url was stored for Plex.
        container = str(
            getattr(service, "container", "") or ""
        ).casefold()
        name = str(service.name or "").casefold()

        if url and "plex" in (container or name):
            return url.rstrip("/") + "/identity"

        return url

    def _check(self, service):

        result = self.health.check(
            self._health_url(service)
        )

        return {
            "name": service.name,
            "slug": self._slug(
                service.name
            ),
            "container": getattr(
                service,
                "container",
                None,
            ),
            "port": service.port,
            "url": service.url,
            "healthy": result["healthy"],
            "status_code": result["status_code"],
            "response_time": result[
                "response_time"
            ],
        }

    def get_all(self):

        if not self.services:

            return []

        with ThreadPoolExecutor(
            max_workers=len(self.services)
        ) as executor:

            statuses = list(
                executor.map(
                    self._check,
                    self.services,
                )
            )

        return statuses

    def get(self, requested_slug):

        requested_slug = self._slug(
            requested_slug
        )

        for service in self.services:

            if (
                self._slug(service.name)
                == requested_slug
            ):

                return self._check(
                    service
                )

        return None
