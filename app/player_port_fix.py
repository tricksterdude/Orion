"""One-click repair for a player whose web-interface port no longer
works with StreamGaffer.

Two real faults, both found live on Richard's PC on 2026-10-03:

1. Windows reserved the port the player and StreamGaffer agreed on
   (see app/windows_port_reservations.py), so the player cannot open
   it.
2. The player and StreamGaffer are set to different ports. Richard
   changed both players to a free port in their own options and
   pressed Apply; the players used it for that session but never wrote
   it to their settings, so the next launch went straight back to the
   reserved one.

Both have the same repair: with the player closed, write a port
Windows has not taken into the player's own settings and into
StreamGaffer's profile. MPC-HC and MPC-BE keep the port in the
registry and only read it at start-up (and write their settings back
on exit, which is why the player has to be closed first) - confirmed
live for MPC-HC: writing WebServerPort with it closed, it listened on
the new port on the next launch and kept the value after exit.
"""

import time

try:
    import winreg
except ImportError:  # pragma: no cover - Windows-only module
    winreg = None

from app.windows_port_reservations import (
    port_reservations as default_port_reservations,
)


class RegistryPortSetting:
    """A player's own web-interface port (and on/off switch) in the
    current user's registry."""

    def __init__(self, key_path, port_value, enable_value):

        self.key_path = key_path
        self.port_value = port_value
        self.enable_value = enable_value

    def read(self):
        """The stored port, or None when the player has never saved
        settings here (a portable copy keeps them in an .ini file)."""

        if winreg is None:
            return None

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                self.key_path,
            ) as key:
                value, kind = winreg.QueryValueEx(
                    key,
                    self.port_value,
                )
        except OSError:
            return None

        if kind != winreg.REG_DWORD or not 1 <= value <= 65535:
            return None

        return value

    def write(self, port):

        if winreg is None:
            raise OSError("The Windows registry is not available.")

        # OpenKey, not CreateKey: only ever change settings a real
        # install has already written, never invent the key.
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            self.key_path,
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            winreg.SetValueEx(
                key,
                self.port_value,
                0,
                winreg.REG_DWORD,
                int(port),
            )
            winreg.SetValueEx(
                key,
                self.enable_value,
                0,
                winreg.REG_DWORD,
                1,
            )


class PlayerPortFix:

    CLOSE_WAIT_SECONDS = 10.0

    def __init__(
        self,
        player_id,
        name,
        controller,
        profile_key,
        setting,
        configuration=None,
        port_reservations=None,
        other_profile_keys=(),
        is_running=None,
        sleep=None,
        clock=None,
    ):

        self.player_id = player_id
        self.name = name
        self.controller = controller
        self.profile_key = profile_key
        self.setting = setting
        self.configuration = (
            configuration or controller.configuration
        )
        self.port_reservations = (
            port_reservations
            if port_reservations is not None
            else getattr(
                controller,
                "port_reservations",
                default_port_reservations,
            )
        )
        self.other_profile_keys = tuple(other_profile_keys)
        self._is_running = is_running or (
            lambda: bool(controller._running_process_ids())
        )
        self.sleep = sleep or time.sleep
        self.clock = clock or time.monotonic

    def _playback(self):

        try:
            return dict(
                self.configuration.read("media").get("playback")
                or {}
            )
        except Exception:
            return {}

    def _profile_port(self, playback):

        try:
            return self.controller.validate_port(
                playback.get(self.profile_key)
            )
        except Exception:
            return self.controller.DEFAULT_PORT

    def plan(self):
        """None when nothing needs fixing, otherwise what is wrong and
        the port the fix would move the player to. Only worth calling
        for an installed player."""

        try:
            if self.controller.is_reachable():
                return None
        except Exception:
            return None

        playback = self._playback()
        profile_port = self._profile_port(playback)
        stored_port = self.setting.read()

        try:
            problem = self.controller.port_problem()
        except Exception:
            problem = None

        if problem is not None:
            target = problem.get("suggested_port")

            return {
                "kind": "reserved",
                "port": profile_port,
                "target_port": target,
                "can_fix": bool(target) and stored_port is not None,
                "message": problem["message"],
            }

        if stored_port is None or stored_port == profile_port:
            return None

        # The port StreamGaffer already has is free, so the player is
        # the one that moves - unless another player's saved port is
        # the same number.
        taken = {
            playback.get(key) for key in self.other_profile_keys
        }

        return {
            "kind": "mismatch",
            "port": profile_port,
            "target_port": profile_port,
            "can_fix": profile_port not in taken,
            "message": (
                f"{self.name} and StreamGaffer are set to different "
                "connection numbers (ports), so StreamGaffer cannot "
                f"see what {self.name} is playing. {self.name} is "
                f"set to {stored_port} and StreamGaffer to "
                f"{profile_port}."
            ),
        }

    def _close_player(self):
        """True once the player is no longer running. Closes it the
        same gentle way its own X button does, which is what saves
        the place in the film."""

        if not self._is_running():
            return True

        try:
            self.controller.close()
        except Exception:
            pass

        deadline = self.clock() + self.CLOSE_WAIT_SECONDS

        while self.clock() < deadline:
            if not self._is_running():
                return True

            self.sleep(0.25)

        return not self._is_running()

    def fix(self):

        plan = self.plan()

        if plan is None:
            return {
                "ok": True,
                "message": (
                    f"{self.name}'s connection is already working. "
                    "Nothing was changed."
                ),
            }

        if not plan["can_fix"]:
            return {
                "ok": False,
                "message": (
                    f"StreamGaffer could not fix {self.name} by "
                    f"itself. {plan['message']}"
                ),
            }

        target = plan["target_port"]

        try:
            was_running = self._is_running()
        except Exception:
            was_running = False

        try:
            closed = self._close_player()
        except Exception:
            closed = False

        if not closed:
            return {
                "ok": False,
                "message": (
                    f"StreamGaffer could not close {self.name}. "
                    f"Close {self.name} yourself, then press the "
                    "button again. Nothing was changed."
                ),
            }

        try:
            self.setting.write(target)
        except Exception:
            return {
                "ok": False,
                "message": (
                    f"Windows would not let StreamGaffer change "
                    f"{self.name}'s settings. Nothing was changed."
                ),
            }

        if target != plan["port"]:
            try:
                media = self.configuration.read("media")
                playback = dict(media.get("playback") or {})
                playback[self.profile_key] = target
                media["playback"] = playback
                self.configuration.write("media", media)
            except Exception:
                return {
                    "ok": False,
                    "message": (
                        f"{self.name} was changed to connection "
                        f"number {target}, but StreamGaffer could "
                        "not save the same number. Enter "
                        f"{target} for {self.name} in Setup."
                    ),
                }

        return {
            "ok": True,
            "message": (
                f"Fixed. {self.name} and StreamGaffer now use a "
                "connection Windows has not taken"
                + (
                    f". {self.name} was closed to do this and your "
                    "place was saved - open it again to carry on."
                    if was_running
                    else f". Open {self.name} and play as normal."
                )
            ),
        }


def default_player_port_fixes(mpc_hc, mpc_be):

    return (
        PlayerPortFix(
            "mpc-hc",
            "MPC-HC",
            mpc_hc,
            "mpc_hc_port",
            RegistryPortSetting(
                r"Software\MPC-HC\MPC-HC\Settings",
                "WebServerPort",
                "EnableWebServer",
            ),
            other_profile_keys=("mpc_be_port",),
        ),
        PlayerPortFix(
            "mpc-be",
            "MPC-BE",
            mpc_be,
            "mpc_be_port",
            RegistryPortSetting(
                r"Software\MPC-BE\WebServer",
                "Port",
                "EnableWebServer",
            ),
            other_profile_keys=("mpc_hc_port",),
        ),
    )
