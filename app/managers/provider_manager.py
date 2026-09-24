import json
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Thread

from app.local_configuration import (
    providers_config_path,
    services_config_path,
)
from app.providers.failover import (
    ProviderHealth,
    provider_failover_status,
)
from app.providers.playback.aiostreams import (
    AIOStreamsPlaybackProvider,
)
from app.providers.playback.usenetstreamer import (
    UsenetStreamerPlaybackProvider,
)
from app.providers.playback.nuvio import (
    NuvioPlaybackProvider,
)
from app.providers.playback.jellyfin import (
    JellyfinPlaybackProvider,
)
from app.providers.playback.emby import (
    EmbyPlaybackProvider,
)
from app.providers.playback.plex import (
    PlexPlaybackProvider,
)
from app.providers.playback.kodi import (
    KodiPlaybackProvider,
)
from app.providers.playback.mpv import (
    MpvPlaybackProvider,
)
from app.providers.playback.vlc import (
    VlcPlaybackProvider,
)
from app.providers.playback.mpc_hc import (
    MpcHcPlaybackProvider,
)
from app.providers.playback.mpc_be import (
    MpcBePlaybackProvider,
)
from app.providers.playback.potplayer import (
    PotPlayerPlaybackProvider,
)


class ProviderManager:

    REFRESH_INTERVAL = 15
    FAILURE_THRESHOLD = 3
    RECOVERY_THRESHOLD = 2
    STARTUP_RETRY_INTERVAL = 30

    PROVIDERS = {
        "AIOStreams": AIOStreamsPlaybackProvider,
        "UsenetStreamer": UsenetStreamerPlaybackProvider,
        "Nuvio": NuvioPlaybackProvider,
        "Jellyfin": JellyfinPlaybackProvider,
        "Emby": EmbyPlaybackProvider,
        "Plex": PlexPlaybackProvider,
        "Kodi": KodiPlaybackProvider,
        "mpv": MpvPlaybackProvider,
        "VLC": VlcPlaybackProvider,
        "MPC-HC": MpcHcPlaybackProvider,
        "MPC-BE": MpcBePlaybackProvider,
        "PotPlayer": PotPlayerPlaybackProvider,
    }

    def __init__(
        self,
        session,
        on_playback=None,
        on_stopped=None,
        enabled_providers=None,
        provider_types=None,
        failover=None,
        health_check=None,
        status_store=None,
        clock=None,
        startup_retry_interval=None,
    ):

        if enabled_providers is None:
            try:
                document = json.loads(
                    providers_config_path().read_text(
                        encoding="utf-8"
                    )
                )
                enabled_providers = document.get(
                    "providers",
                    [],
                )
                failover = (
                    failover
                    if failover is not None
                    else document.get("failover")
                )
            except (OSError, ValueError, TypeError):
                enabled_providers = []

        types = provider_types or self.PROVIDERS

        self.providers = [
            types[name](
                session,
                on_playback,
                on_stopped,
            )
            for name in enabled_providers
            if name in types
        ]
        self._providers_by_name = {
            provider.name: provider
            for provider in self.providers
        }
        self.failover = self._normalise_failover(
            failover
        )
        self.health_check = (
            health_check
            or ProviderHealth(
                services_path=services_config_path()
            ).check
        )
        self.status_store = (
            status_store or provider_failover_status
        )
        self.clock = clock or time.monotonic
        self._started = set()
        self._last_refresh = None
        self._refresh_thread = None
        self._stopping = Event()
        self._failures = {}
        self._recoveries = {}
        self._startup_retry_thread = None
        self._startup_retry_stop = Event()
        self.startup_retry_interval = (
            self.STARTUP_RETRY_INTERVAL
            if startup_retry_interval is None
            else startup_retry_interval
        )

    def _normalise_failover(self, failover):

        source = (
            failover
            if isinstance(failover, dict)
            else {}
        )
        preferred = str(
            source.get("preferred") or ""
        ).strip()
        backup = str(
            source.get("backup") or ""
        ).strip()
        enabled = source.get("enabled") is True
        valid = bool(
            enabled
            and preferred != backup
            and preferred in self._providers_by_name
            and backup in self._providers_by_name
        )

        return {
            "enabled": valid,
            "preferred": preferred or None,
            "backup": backup or None,
        }

    def _observe(self, name):

        provider = self._providers_by_name.get(name)

        if provider is None:
            return {
                "available": False,
                "healthy": False,
            }

        try:
            result = self.health_check(name, provider)
        except Exception:
            result = None

        if isinstance(result, dict):
            return {
                "available": bool(
                    result.get("available")
                ),
                "healthy": bool(result.get("healthy")),
            }

        return {
            "available": bool(result),
            "healthy": bool(result),
        }

    def _start(self, name):

        if name in self._started:
            return True

        provider = self._providers_by_name.get(name)

        if provider is None:
            return False

        try:
            provider.start()
        except Exception:
            return False

        self._started.add(name)
        print(f"✓ Starting {name}")
        return True

    def _stop(self, name):

        if name not in self._started:
            return

        provider = self._providers_by_name.get(name)

        try:
            provider.stop()
        except Exception:
            pass

        self._started.discard(name)

    def _select_only(self, name):

        if not self._start(name):
            return False

        for started in tuple(self._started):
            if started != name:
                self._stop(started)

        return True

    def _publish(self, state, summary):

        labels = {
            "preferred": "Preferred playback connection ready",
            "degraded": "Checking preferred playback connection",
            "backup": "Backup playback connection active",
            "held": "Current playback connection retained",
            "unavailable": "Playback connections unavailable",
        }
        self.status_store.set(
            {
                **self.failover,
                "state": state,
                "label": labels.get(
                    state,
                    "Monitoring fallback",
                ),
                "summary": summary,
                "active": sorted(self._started),
            }
        )

    def _count(self, mapping, name, condition):

        mapping[name] = (
            mapping.get(name, 0) + 1
            if condition
            else 0
        )
        return mapping[name]

    def start(self):

        self._stopping.clear()

        if not self.failover["enabled"]:
            pending = []

            for provider in self.providers:
                try:
                    available = provider.is_available()
                except Exception:
                    available = False

                if available:
                    self._start(provider.name)
                else:
                    pending.append(provider.name)

            self.status_store.set(
                {
                    "enabled": False,
                    "active": sorted(self._started),
                }
            )

            if pending:
                self._start_startup_retry(pending)

            return

        self.refresh(force=True)

    def _start_startup_retry(self, pending_names):
        """A provider unavailable at the exact moment StreamGaffer starts -
        such as Jellyfin's Docker container still coming up after a
        reboot - was previously skipped forever, with no way to join
        later short of a manual restart. Keep checking the ones that
        didn't start until they do, or until StreamGaffer stops."""

        if (
            self._startup_retry_thread is not None
            and self._startup_retry_thread.is_alive()
        ):
            return

        self._startup_retry_stop.clear()

        def retry_loop():
            remaining = set(pending_names)

            while remaining and not (
                self._startup_retry_stop.wait(
                    self.startup_retry_interval
                )
            ):
                for name in list(remaining):
                    provider = self._providers_by_name.get(
                        name
                    )

                    if provider is None:
                        remaining.discard(name)
                        continue

                    try:
                        available = (
                            provider.is_available()
                        )
                    except Exception:
                        available = False

                    if not available:
                        continue

                    if self._start(name):
                        remaining.discard(name)
                        self.status_store.set(
                            {
                                "enabled": False,
                                "active": sorted(
                                    self._started
                                ),
                            }
                        )

        self._startup_retry_thread = Thread(
            target=retry_loop,
            name="orion-provider-startup-retry",
            daemon=True,
        )
        self._startup_retry_thread.start()

    def refresh(self, session_active=False, force=False):

        if not self.failover["enabled"]:
            return self.status_store.get()

        now = self.clock()

        if (
            not force
            and self._last_refresh is not None
            and now - self._last_refresh
            < self.REFRESH_INTERVAL
        ):
            return self.status_store.get()

        self._last_refresh = now

        if force:
            return self._refresh_now(
                session_active=session_active
            )

        if (
            self._refresh_thread is not None
            and self._refresh_thread.is_alive()
        ):
            return self.status_store.get()

        self._refresh_thread = Thread(
            target=self._refresh_now,
            kwargs={"session_active": session_active},
            name="orion-provider-health",
            daemon=True,
        )
        self._refresh_thread.start()

        return self.status_store.get()

    def _refresh_now(self, session_active=False):

        preferred = self.failover["preferred"]
        backup = self.failover["backup"]

        with ThreadPoolExecutor(max_workers=2) as executor:
            preferred_future = executor.submit(
                self._observe,
                preferred,
            )
            backup_future = executor.submit(
                self._observe,
                backup,
            )
            preferred_health = preferred_future.result()
            backup_health = backup_future.result()

        if self._stopping.is_set():
            return self.status_store.get()

        active = next(iter(self._started), None)

        preferred_failures = self._count(
            self._failures,
            preferred,
            not preferred_health["healthy"],
        )
        preferred_recoveries = self._count(
            self._recoveries,
            preferred,
            preferred_health["healthy"],
        )

        if active is None:
            if preferred_health["healthy"]:
                if self._select_only(preferred):
                    state = "preferred"
                    summary = f"StreamGaffer is monitoring {preferred}."
                elif (
                    backup_health["healthy"]
                    and self._select_only(backup)
                ):
                    state = "backup"
                    summary = (
                        f"{preferred} could not start, so StreamGaffer is "
                        f"monitoring {backup}."
                    )
                else:
                    state = "unavailable"
                    summary = (
                        "Neither the preferred nor backup playback "
                        "connection could be started."
                    )
            elif (
                backup_health["healthy"]
                and self._select_only(backup)
            ):
                state = "backup"
                summary = (
                    f"{preferred} is unavailable, so StreamGaffer is "
                    f"monitoring {backup}."
                )
            elif preferred_health["available"]:
                if self._select_only(preferred):
                    state = "degraded"
                    summary = (
                        f"StreamGaffer is monitoring {preferred}, but no "
                        "healthy backup is currently available."
                    )
                else:
                    state = "unavailable"
                    summary = (
                        "Neither the preferred nor backup playback "
                        "connection could be started."
                    )
            else:
                state = "unavailable"
                summary = (
                    "Neither the preferred nor backup playback "
                    "connection is currently available."
                )

            self._publish(state, summary)
            return self.status_store.get()

        if active == preferred:
            if preferred_health["healthy"]:
                self._publish(
                    "preferred",
                    f"StreamGaffer is monitoring {preferred}.",
                )
            elif preferred_failures < self.FAILURE_THRESHOLD:
                self._publish(
                    "degraded",
                    f"StreamGaffer is confirming whether {preferred} "
                    "needs its backup.",
                )
            elif session_active:
                self._publish(
                    "held",
                    f"{preferred} needs attention, but StreamGaffer will "
                    "not switch monitoring connections during active "
                    "playback.",
                )
            elif backup_health["healthy"]:
                if self._select_only(backup):
                    self._publish(
                        "backup",
                        f"{preferred} remained unavailable, so StreamGaffer "
                        f"is monitoring {backup}.",
                    )
                else:
                    self._publish(
                        "held",
                        f"{backup} could not start, so StreamGaffer kept "
                        f"monitoring {preferred}.",
                    )
            else:
                self._stop(preferred)
                self._publish(
                    "unavailable",
                    "Neither the preferred nor backup playback "
                    "connection is currently healthy.",
                )

            return self.status_store.get()

        if active == backup:
            backup_failures = self._count(
                self._failures,
                backup,
                not backup_health["healthy"],
            )

            if (
                preferred_recoveries
                >= self.RECOVERY_THRESHOLD
            ):
                if session_active:
                    self._publish(
                        "held",
                        f"{preferred} recovered, but StreamGaffer will "
                        f"keep {backup} until playback stops.",
                    )
                else:
                    if self._select_only(preferred):
                        self._publish(
                            "preferred",
                            f"{preferred} recovered and is being "
                            "monitored again.",
                        )
                    else:
                        self._publish(
                            "backup",
                            f"{preferred} recovered but could not "
                            f"start, so StreamGaffer kept {backup}.",
                        )
            elif (
                backup_failures >= self.FAILURE_THRESHOLD
                and not session_active
            ):
                self._stop(backup)
                self._publish(
                    "unavailable",
                    "Neither the preferred nor backup playback "
                    "connection is currently healthy.",
                )
            else:
                self._publish(
                    "backup",
                    f"StreamGaffer is monitoring {backup} while it checks "
                    f"whether {preferred} has recovered.",
                )

        return self.status_store.get()

    def stop(self):

        self._stopping.set()
        self._startup_retry_stop.set()

        if (
            self._refresh_thread is not None
            and self._refresh_thread.is_alive()
        ):
            self._refresh_thread.join(timeout=6)

        if (
            self._startup_retry_thread is not None
            and self._startup_retry_thread.is_alive()
        ):
            self._startup_retry_thread.join(timeout=2)

        for name in tuple(self._started):
            self._stop(name)

    def reset(self):

        for provider in self.providers:

            reset = getattr(
                provider,
                "reset",
                None,
            )

            if callable(reset):

                reset()
