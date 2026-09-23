import copy
import re

from app.api.service_names import service_slug
from app.secure_settings import (
    SecureSettingsError,
    SecureSettingsStore,
)
from app.setup_profile import SetupProfileError


PLAYBACK_SERVERS = (
    {
        "id": "jellyfin",
        "label": "Jellyfin",
        "provider": "Jellyfin",
        "host_field": "jellyfin_host",
        "identity_field": "jellyfin_device_name",
        "secure_key": SecureSettingsStore.JELLYFIN_API_KEY,
    },
    {
        "id": "emby",
        "label": "Emby",
        "provider": "Emby",
        "host_field": "emby_host",
        "identity_field": "emby_device_name",
        "secure_key": SecureSettingsStore.EMBY_API_KEY,
    },
    {
        "id": "plex",
        "label": "Plex",
        "provider": "Plex",
        "host_field": "plex_host",
        "identity_field": "plex_device_name",
        "secure_key": SecureSettingsStore.PLEX_TOKEN,
    },
    {
        "id": "kodi",
        "label": "Kodi",
        "provider": "Kodi",
        "host_field": "kodi_host",
        "identity_field": "kodi_username",
        "secure_key": SecureSettingsStore.KODI_PASSWORD,
    },
    {
        "id": "vlc",
        "label": "VLC",
        "provider": "VLC",
        # VLC's web interface has no username - the host field is
        # reused here so the shared configured/clear logic below still
        # works without a second, meaningless field.
        "host_field": "vlc_host",
        "identity_field": "vlc_host",
        "secure_key": SecureSettingsStore.VLC_PASSWORD,
    },
)

# Monitored-service markers for providers that can sit on either side of
# failover. Playback servers also clear their saved address and key.
SERVICE_PROVIDERS = (
    ("AIOStreams", ("aiostreams",)),
    ("UsenetStreamer", ("usenetstreamer",)),
    ("Nuvio", ("nuvio",)),
    ("Jellyfin", ("jellyfin",)),
    ("Emby", ("emby",)),
    ("Plex", ("plex",)),
    ("Kodi", ("kodi",)),
    ("VLC", ("vlc",)),
)

_PLAYBACK_BY_ID = {
    server["id"]: server
    for server in PLAYBACK_SERVERS
}

_PLAYBACK_BY_PROVIDER = {
    server["provider"]: server
    for server in PLAYBACK_SERVERS
}


def _tokens(value):

    return {
        token.casefold()
        for token in re.split(
            r"[^A-Za-z0-9]+",
            str(value or ""),
        )
        if token
    }


def _matches_marker(service, marker):

    if not isinstance(service, dict):
        return False

    marker = marker.casefold()

    for field in ("name", "container"):

        value = service.get(field)

        if service_slug(value) == marker:
            return True

        if marker in _tokens(value):
            return True

    return False


def providers_for_service(service):

    exact = []
    partial = []

    for provider, markers in SERVICE_PROVIDERS:

        matched_exact = False
        matched_partial = False

        for marker in markers:

            name_slug = service_slug(service.get("name"))
            container_slug = service_slug(
                service.get("container")
            )

            if marker in {name_slug, container_slug}:
                matched_exact = True
                break

            if (
                marker in _tokens(service.get("name"))
                or marker in _tokens(service.get("container"))
            ):
                matched_partial = True

        if matched_exact and provider not in exact:
            exact.append(provider)
        elif (
            matched_partial
            and provider not in partial
        ):
            partial.append(provider)

    return exact or partial


def connection_states(profile, secure_settings):

    profile = profile or {}
    playback = (
        profile.get("media", {}).get("playback", {})
        if isinstance(profile.get("media"), dict)
        else {}
    )
    providers = profile.get("providers") or []
    services = profile.get("services") or []
    states = {}

    for server in PLAYBACK_SERVERS:

        try:
            key_configured = bool(
                secure_settings.configured(
                    server["secure_key"]
                )
            )
        except SecureSettingsError:
            key_configured = False

        matched_service = any(
            _matches_marker(service, server["id"])
            for service in services
            if isinstance(service, dict)
        )
        configured = bool(
            str(playback.get(server["host_field"]) or "").strip()
            or str(
                playback.get(server["identity_field"]) or ""
            ).strip()
            or server["provider"] in providers
            or key_configured
            or matched_service
        )
        states[server["id"]] = {
            "id": server["id"],
            "label": server["label"],
            "provider": server["provider"],
            "configured": configured,
        }

    return states


class MonitoredServiceRemoval:

    def __init__(
        self,
        registry,
        setup_profile,
        secure_settings,
    ):

        self.registry = registry
        self.setup_profile = setup_profile
        self.secure_settings = secure_settings

    @staticmethod
    def _result(status, message, **extra):

        result = {
            "status": status,
            "message": message,
        }
        result.update(extra)
        return result

    def _services(self):

        loaded = self.registry.read_services()

        if loaded["status"] != "ok":
            return loaded

        return loaded

    def forget_service(self, requested_slug):

        slug = service_slug(requested_slug)

        if not slug:
            return self._result(
                "invalid",
                "The service name is invalid.",
            )

        loaded = self._services()

        if loaded["status"] != "ok":
            return loaded

        service = next(
            (
                candidate
                for candidate in loaded["services"]
                if service_slug(candidate.get("name")) == slug
            ),
            None,
        )

        if service is None:
            return self._result(
                "missing",
                (
                    "That service is not monitored "
                    "by StreamGaffer."
                ),
            )

        providers = providers_for_service(service)
        servers = [
            _PLAYBACK_BY_PROVIDER[provider]
            for provider in providers
            if provider in _PLAYBACK_BY_PROVIDER
        ]

        return self._forget(
            services=[service],
            clear_servers=servers,
            failover_providers=providers,
        )

    def forget_connection(self, connection_id):

        server = _PLAYBACK_BY_ID.get(
            service_slug(connection_id)
        )

        if server is None:
            return self._result(
                "invalid",
                "That connection is not supported.",
            )

        loaded = self._services()

        if loaded["status"] != "ok":
            return loaded

        services = [
            service
            for service in loaded["services"]
            if _matches_marker(service, server["id"])
        ]

        return self._forget(
            services=services,
            clear_servers=[server],
            failover_providers=[server["provider"]],
        )

    def _forget(
        self,
        services,
        clear_servers,
        failover_providers,
    ):

        try:
            profile = copy.deepcopy(
                self.setup_profile.snapshot()
            )
        except SetupProfileError as error:
            if clear_servers or failover_providers:
                return self._result(
                    "failed",
                    (
                        "StreamGaffer could not read its "
                        "profile, so nothing was changed: "
                        f"{error}"
                    ),
                )

            return self._remove_services_only(services)

        before = copy.deepcopy(profile)
        removed_slugs = []

        for service in services:
            slug = service_slug(service.get("name"))

            if slug and slug not in removed_slugs:
                removed_slugs.append(slug)

        if removed_slugs:
            profile["services"] = [
                service
                for service in profile["services"]
                if service_slug(service.get("name"))
                not in removed_slugs
            ]

        for provider in failover_providers:
            self._retire_provider(
                profile,
                provider,
                drop_from_providers=(
                    provider in _PLAYBACK_BY_PROVIDER
                    and any(
                        server["provider"] == provider
                        for server in clear_servers
                    )
                ),
            )

        for server in clear_servers:
            playback = profile["media"]["playback"]
            playback[server["host_field"]] = ""
            playback[server["identity_field"]] = ""

        try:
            profile = self.setup_profile.validate(profile)
        except SetupProfileError as error:
            return self._result(
                "failed",
                (
                    "StreamGaffer did not remove it because "
                    "the profile would no longer be valid: "
                    f"{error}"
                ),
            )

        profile_changed = (
            profile["providers"] != before["providers"]
            or profile["provider_failover"]
            != before["provider_failover"]
            or profile["media"]["playback"]
            != before["media"]["playback"]
        )
        connection_present = (
            profile_changed
            or self._servers_configured(before, clear_servers)
        )

        if (
            not removed_slugs
            and not connection_present
        ):
            label = (
                clear_servers[0]["label"]
                if clear_servers
                else "That service"
            )
            return self._result(
                "missing",
                (
                    f"{label} is not configured "
                    "in StreamGaffer."
                ),
            )

        originals = self._capture_originals()
        removal = None

        if removed_slugs:
            removal = self.registry.remove_slugs(
                removed_slugs
            )

            if removal["status"] not in {
                "removed",
                "missing",
            }:
                self._restore_originals(originals)
                return removal

        try:
            if profile_changed:
                self.setup_profile.save(
                    profile,
                    mark_complete=(
                        self.setup_profile.completed()
                    ),
                )

            for server in clear_servers:
                self.secure_settings.delete(
                    server["secure_key"]
                )
        except Exception as error:
            self._restore_originals(originals)
            return self._result(
                "failed",
                (
                    "StreamGaffer could not finish removing "
                    "it, so the previous configuration was "
                    f"restored: {error}"
                ),
            )

        names = [
            str(service.get("name") or "").strip()
            for service in services
            if str(service.get("name") or "").strip()
        ]

        if names:
            label = (
                names[0]
                if len(names) == 1
                else ", ".join(names)
            )
        elif clear_servers:
            label = clear_servers[0]["label"]
        else:
            label = "The service"

        result = self._result(
            "removed",
            (
                f"{label} was removed from StreamGaffer. "
                "Its container, files, and media were left "
                "in place."
            ),
        )

        if removal and removal.get("backup"):
            result["backup"] = removal["backup"]

        return result

    def _remove_services_only(self, services):

        slugs = [
            service_slug(service.get("name"))
            for service in services
        ]
        slugs = [slug for slug in slugs if slug]

        if not slugs:
            return self._result(
                "missing",
                (
                    "That service is not monitored "
                    "by StreamGaffer."
                ),
            )

        removal = self.registry.remove_slugs(slugs)

        if removal["status"] != "removed":
            return removal

        names = [
            str(service.get("name") or "The service")
            for service in removal.get("services") or []
        ]
        label = names[0] if len(names) == 1 else ", ".join(
            names
        )
        return self._result(
            "removed",
            (
                f"{label} was removed from StreamGaffer. "
                "Its container, files, and media were left "
                "in place."
            ),
            backup=removal.get("backup"),
        )

    def _servers_configured(self, profile, servers):

        playback = profile["media"]["playback"]

        for server in servers:

            if str(
                playback.get(server["host_field"]) or ""
            ).strip():
                return True

            if str(
                playback.get(server["identity_field"]) or ""
            ).strip():
                return True

            if server["provider"] in profile["providers"]:
                return True

            try:
                if self.secure_settings.configured(
                    server["secure_key"]
                ):
                    return True
            except SecureSettingsError:
                return True

        return False

    @staticmethod
    def _retire_provider(
        profile,
        provider_name,
        drop_from_providers,
    ):

        if drop_from_providers:
            profile["providers"] = [
                name
                for name in profile["providers"]
                if name != provider_name
            ]

        failover = profile["provider_failover"]
        cleared_side = False

        if failover.get("preferred") == provider_name:
            failover["preferred"] = ""
            cleared_side = True

        if failover.get("backup") == provider_name:
            failover["backup"] = ""
            cleared_side = True

        if not cleared_side and not drop_from_providers:
            return

        preferred = str(failover.get("preferred") or "")
        backup = str(failover.get("backup") or "")
        providers = profile["providers"]

        if failover.get("enabled") and (
            not preferred
            or not backup
            or preferred == backup
            or preferred not in providers
            or backup not in providers
        ):
            failover["enabled"] = False

    def _capture_originals(self):

        services_path = self.registry.services_config
        media_path = self.setup_profile.configuration.local_path(
            "media"
        )
        providers_path = (
            self.setup_profile.configuration.local_path(
                "providers"
            )
        )
        secure_path = self.secure_settings.path

        return {
            "services": (
                services_path,
                self._read_bytes(services_path),
            ),
            "media": (
                media_path,
                self._read_bytes(media_path),
            ),
            "providers": (
                providers_path,
                self._read_bytes(providers_path),
            ),
            "secure": (
                secure_path,
                self._read_bytes(secure_path),
            ),
        }

    def _restore_originals(self, originals):

        for path, content in originals.values():

            try:
                if content is None:
                    path.unlink(missing_ok=True)
                else:
                    temporary = path.with_name(
                        f"{path.name}.restore"
                    )
                    temporary.write_bytes(content)
                    temporary.replace(path)
            except OSError:
                pass

    @staticmethod
    def _read_bytes(path):

        if not path.is_file():
            return None

        return path.read_bytes()
