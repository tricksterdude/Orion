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

    @classmethod
    def _health_url(cls, service):

        explicit = getattr(service, "health_url", None)

        if explicit:
            return explicit

        # Plex's own root path requires a valid X-Plex-Token and
        # otherwise answers 401, which this health check would then read
        # as "unhealthy" even when the container is genuinely fine -
        # confirmed real, reported live: Plex showed as offline on the
        # dashboard while its Docker container was healthy. Plex's own
        # documented /identity endpoint answers 200 with no token
        # required, specifically meant for this kind of reachability
        # check. Only Plex gets this treatment - no other service here
        # is known to need it, and guessing one for an unfamiliar
        # service would be worse than just using its plain URL.
        if cls._slug(getattr(service, "name", "")) == "plex":
            return f"{service.url.rstrip('/')}/identity"

        return service.url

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
