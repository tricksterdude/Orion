from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class PlayerCapability:

    identifier: str
    name: str
    profile_name: str
    provider: str | None
    launch_endpoint: str
    status: Callable[[], dict]
    launch: Callable[[], dict] | None = None


class PlayerCapabilityRegistry:

    def __init__(self, players, refresh=None):

        # Called before every snapshot, so a player installed, removed or
        # moved while StreamGaffer is running is noticed straight away
        # instead of at the next restart (test PC, 6 October 2026: MPC-HC
        # reinstalled as 2.8.1 still read "not available").
        self._refresh = refresh
        self._players = tuple(players)
        identifiers = [player.identifier for player in self._players]

        if len(identifiers) != len(set(identifiers)):
            raise ValueError("Player capability identifiers must be unique.")

    @classmethod
    def for_controllers(
        cls,
        stremio,
        nuvio,
        mpc_hc=None,
        mpc_be=None,
        jellyfin_media_player=None,
        emby_theater=None,
        plex_desktop=None,
        vlc=None,
        launchers=None,
        refresh=None,
    ):

        def status_for(controller, name):

            def read_status():

                resolved = (
                    controller()
                    if callable(controller)
                    and not hasattr(controller, "status")
                    else controller
                )

                if resolved is None:
                    return {
                        "state": "unavailable",
                        "ready": False,
                        "can_launch": False,
                        "message": (
                            f"{name} detection is unavailable."
                        ),
                    }

                return resolved.status()

            return read_status

        def launch_for(identifier, controller):

            custom = (launchers or {}).get(identifier)

            if custom is not None:
                return custom

            resolved = (
                controller()
                if callable(controller)
                and not hasattr(controller, "launch")
                else controller
            )

            if resolved is None or not hasattr(resolved, "launch"):
                return None

            return resolved.launch

        players = [
            PlayerCapability(
                    identifier="stremio",
                    name="Stremio",
                    profile_name="Stremio",
                    provider=None,
                    launch_endpoint=(
                        "home.stremio_launch_route"
                    ),
                    status=status_for(stremio, "Stremio"),
                    launch=launch_for("stremio", stremio),
                ),
            PlayerCapability(
                    identifier="nuvio",
                    name="Nuvio",
                    profile_name="Nuvio Desktop",
                    provider="Nuvio",
                    launch_endpoint="home.nuvio_launch_route",
                    status=status_for(nuvio, "Nuvio"),
                    launch=launch_for("nuvio", nuvio),
                ),
        ]

        if mpc_hc is not None:
            players.append(
                PlayerCapability(
                    identifier="mpc-hc",
                    name="MPC-HC",
                    profile_name="MPC-HC",
                    provider="MPC-HC",
                    launch_endpoint="home.mpc_hc_launch_route",
                    status=status_for(mpc_hc, "MPC-HC"),
                    launch=launch_for("mpc-hc", mpc_hc),
                )
            )

        if mpc_be is not None:
            players.append(
                PlayerCapability(
                    identifier="mpc-be",
                    name="MPC-BE",
                    profile_name="MPC-BE",
                    provider="MPC-BE",
                    launch_endpoint="home.mpc_be_launch_route",
                    status=status_for(mpc_be, "MPC-BE"),
                    launch=launch_for("mpc-be", mpc_be),
                )
            )

        # Jellyfin Media Player and Emby Theater are just the installed
        # GUI client - not a profile_name here, since playback detection
        # for both already goes through their server's own Sessions API
        # (JellyfinController/EmbyController), never through this
        # client. "provider" stays None for the same reason: this isn't
        # a playback source choice, it's only a convenience launch
        # button.
        if jellyfin_media_player is not None:
            players.append(
                PlayerCapability(
                    identifier="jellyfin-media-player",
                    name="Jellyfin Media Player",
                    profile_name="Jellyfin Media Player",
                    provider=None,
                    launch_endpoint=(
                        "home.jellyfin_media_player_launch_route"
                    ),
                    status=status_for(
                        jellyfin_media_player,
                        "Jellyfin Media Player",
                    ),
                    launch=launch_for(
                        "jellyfin-media-player",
                        jellyfin_media_player,
                    ),
                )
            )

        if emby_theater is not None:
            players.append(
                PlayerCapability(
                    identifier="emby-theater",
                    name="Emby Theater",
                    profile_name="Emby Theater",
                    provider=None,
                    launch_endpoint=(
                        "home.emby_theater_launch_route"
                    ),
                    status=status_for(emby_theater, "Emby Theater"),
                    launch=launch_for(
                        "emby-theater", emby_theater
                    ),
                )
            )

        # Plex's and VLC's desktop apps: a launch button only. Plex is read
        # from its server's sessions API like Jellyfin/Emby (so no
        # provider); VLC is a playback source in its own right.
        if plex_desktop is not None:
            players.append(
                PlayerCapability(
                    identifier="plex",
                    name="Plex",
                    profile_name="Plex",
                    provider=None,
                    launch_endpoint="home.plex_launch_route",
                    status=status_for(plex_desktop, "Plex"),
                    launch=launch_for("plex", plex_desktop),
                )
            )

        if vlc is not None:
            players.append(
                PlayerCapability(
                    identifier="vlc",
                    name="VLC",
                    profile_name="VLC",
                    provider="VLC",
                    launch_endpoint="home.vlc_launch_route",
                    status=status_for(vlc, "VLC"),
                    launch=launch_for("vlc", vlc),
                )
            )

        return cls(players, refresh=refresh)

    @staticmethod
    def _normalise(player, status):

        state = str(status.get("state") or "unavailable")
        installed = (
            bool(status.get("installed"))
            if "installed" in status
            else state != "unavailable"
        )
        running = bool(
            status.get("running")
            or state in {"ready", "restart_required"}
        )
        available = bool(installed)
        can_open = bool(
            available
            and (
                status.get("can_launch")
                or status.get("ready")
                or running
            )
        )

        return {
            **status,
            "id": player.identifier,
            "name": player.name,
            "profile_name": player.profile_name,
            "provider": player.provider,
            "launch_endpoint": player.launch_endpoint,
            "state": state,
            "installed": installed,
            "running": running,
            "available": available,
            "can_open": can_open,
        }

    def _status_for_player(self, player):

        try:
            status = dict(player.status() or {})
        except Exception:
            status = {
                "state": "unavailable",
                "ready": False,
                "can_launch": False,
                "message": (
                    f"{player.name} detection is unavailable."
                ),
            }

        return self._normalise(player, status)

    def snapshot(self):

        # Each player's own status() is an independent check (a
        # network request, a process scan) - done one after another,
        # an unreachable or closed player's own timeout adds to every
        # other player's, serially. Found live 2026-10-02 contributing
        # to the mobile apps' own Quick Launch menu taking several
        # seconds to load even after each individual check's own
        # timeout was already bounded - same fix shape as
        # service_status.py's own get_all() already uses.
        if self._refresh is not None:
            try:
                self._refresh()
            except Exception:
                pass

        if not self._players:
            return []

        with ThreadPoolExecutor(
            max_workers=len(self._players)
        ) as executor:
            return list(
                executor.map(self._status_for_player, self._players)
            )

    def profile_names(self):

        return tuple(
            player.profile_name
            for player in self._players
        )

    def public_catalog(self):

        return [
            {
                "id": player["id"],
                "name": player["name"],
                "available": player["available"],
                "can_open": player["can_open"],
                "running": player["running"],
            }
            for player in self.snapshot()
        ]

    def launch(self, identifier):

        normalised = str(identifier or "").strip().casefold()

        for player in self._players:
            if player.identifier.casefold() != normalised:
                continue

            if player.launch is None:
                raise KeyError(normalised)

            return player.launch()

        raise KeyError(normalised)

    def replacement_profile(self, current_profile, players=None):

        current = str(current_profile or "").strip().casefold()
        players = (
            list(players)
            if players is not None
            else self.snapshot()
        )
        configured = next(
            (
                player
                for player in players
                if player["profile_name"].casefold() == current
            ),
            None,
        )

        if configured is None or configured["available"]:
            return None

        replacement = next(
            (
                player
                for player in players
                if player["available"]
            ),
            None,
        )

        return (
            replacement["profile_name"]
            if replacement is not None
            else None
        )
