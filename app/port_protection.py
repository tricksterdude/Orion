"""Stops Windows taking the ports StreamGaffer and its players need.

Follows on from app/windows_port_reservations.py (detection) and
app/player_port_fix.py (repair). Windows hands blocks of ports to
Hyper-V/WSL/Docker at boot; a port inside an *administered* exclusion
(`netsh int ipv4 add excludedportrange ... store=persistent`) is left
out of those blocks for good, and ordinary programs can still open it
- checked on Richard's PC, where Docker Desktop already protects its
own services' ports exactly this way.

Adding an exclusion needs administrator rights, so this asks Windows
for permission once (the usual "Do you want to allow..." prompt) and
runs only netsh, with nothing but whole numbers on its command line.

Windows may refuse to protect a port that a running program already
has open - StreamGaffer's own ports while StreamGaffer is running.
Anything still unprotected after the prompt is remembered and tried
once more the next time StreamGaffer starts, before it opens them.
"""

import ctypes
import os
from ctypes import wintypes
from pathlib import Path

from app.product_identity import user_data_root
from app.windows_port_reservations import (
    loopback_port,
    port_reservations as default_port_reservations,
)


ELEVATION_DONE = "done"
ELEVATION_DECLINED = "declined"
ELEVATION_FAILED = "failed"

_ERROR_CANCELLED = 1223
_SEE_MASK_NOCLOSEPROCESS = 0x00000040
_SW_HIDE = 0
_WAIT_MILLISECONDS = 30000

# A dynamic block this wide is Windows handing ports to Hyper-V, WSL
# or Docker - the PCs this problem actually happens on. Every PC has
# a few one-port entries (5357 and the like), which mean nothing.
_AT_RISK_RANGE_SIZE = 50


class _ShellExecuteInfo(ctypes.Structure):

    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("fMask", wintypes.ULONG),
        ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR),
        ("lpFile", wintypes.LPCWSTR),
        ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR),
        ("nShow", ctypes.c_int),
        ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", wintypes.LPCWSTR),
        ("hkeyClass", wintypes.HKEY),
        ("dwHotKey", wintypes.DWORD),
        ("hIcon", wintypes.HANDLE),
        ("hProcess", wintypes.HANDLE),
    ]


def exclusion_command(ports, system_root=None):
    """(program, parameters) that adds one administered exclusion per
    port. Full System32 paths, and every port forced through int(), so
    nothing but numbers ever reaches the elevated command line."""

    system32 = (
        Path(system_root or os.environ.get("SystemRoot", r"C:\Windows"))
        / "System32"
    )
    netsh = system32 / "netsh.exe"
    commands = " & ".join(
        f'"{netsh}" int ipv4 add excludedportrange protocol=tcp '
        f"startport={int(port)} numberofports=1 store=persistent"
        for port in ports
    )

    return str(system32 / "cmd.exe"), f'/d /c "{commands}"'


def run_elevated(ports):
    """Shows the Windows permission prompt and adds the exclusions.
    Says whether it ran, was declined, or could not be started - not
    whether each port ended up protected; the caller re-reads netsh
    for that."""

    program, parameters = exclusion_command(ports)

    try:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    except (AttributeError, OSError):
        return ELEVATION_FAILED

    info = _ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = _SEE_MASK_NOCLOSEPROCESS
    info.lpVerb = "runas"
    info.lpFile = program
    info.lpParameters = parameters
    info.nShow = _SW_HIDE

    shell32.ShellExecuteExW.argtypes = [
        ctypes.POINTER(_ShellExecuteInfo)
    ]
    shell32.ShellExecuteExW.restype = wintypes.BOOL

    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        if ctypes.get_last_error() == _ERROR_CANCELLED:
            return ELEVATION_DECLINED

        return ELEVATION_FAILED

    if info.hProcess:
        kernel32.WaitForSingleObject.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
        ]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.WaitForSingleObject(
            info.hProcess, _WAIT_MILLISECONDS
        )
        kernel32.CloseHandle(info.hProcess)

    return ELEVATION_DONE


def _default_pending_path():

    return user_data_root() / "data" / "port_protection.pending"


class PortProtection:

    def __init__(
        self,
        targets,
        reservations=None,
        elevate=None,
        pending_path=None,
        own_names=None,
    ):

        # Names in targets() that are StreamGaffer itself. None means
        # all of them, which is what a restart can finish.
        self._own_names = (
            None if own_names is None else set(own_names)
        )

        # targets() -> [(name, port), ...] for everything that should
        # be protected on this PC right now.
        self.targets = targets
        self.reservations = (
            reservations
            if reservations is not None
            else default_port_reservations
        )
        self.elevate = elevate or run_elevated
        self.pending_path = Path(
            pending_path
            if pending_path is not None
            else _default_pending_path()
        )

    @property
    def own_names(self):

        if self._own_names is None:
            return {name for name, _port in self._targets()}

        return self._own_names

    def _targets(self):

        seen = set()
        targets = []

        for name, port in self.targets():
            try:
                port = int(port)
            except (TypeError, ValueError):
                continue

            if 1 <= port <= 65535 and port not in seen:
                seen.add(port)
                targets.append((name, port))

        return targets

    def _state(self, port):

        ranges = self.reservations.excluded_ranges()

        if any(
            start <= port <= end and administered
            for start, end, administered in ranges
        ):
            return "protected"

        # Already inside one of Windows' own blocks: protecting it now
        # is too late, the player has to move first (the Fix button).
        if any(
            start <= port <= end and not administered
            for start, end, administered in ranges
        ):
            return "taken"

        return "unprotected"

    def at_risk(self):
        """Whether this PC is one where Windows really does hand out
        blocks of ports (Hyper-V, WSL or Docker is in use)."""

        return any(
            not administered
            and end - start + 1 >= _AT_RISK_RANGE_SIZE
            for start, end, administered in (
                self.reservations.excluded_ranges()
            )
        )

    def status(self):

        ports = [
            {"name": name, "port": port, "state": self._state(port)}
            for name, port in self._targets()
        ]

        return {
            "ports": ports,
            "unprotected": [
                entry for entry in ports
                if entry["state"] == "unprotected"
            ],
            "protected": [
                entry for entry in ports
                if entry["state"] == "protected"
            ],
            "at_risk": self.at_risk(),
            "pending": self.is_pending(),
        }

    def is_pending(self):

        try:
            return self.pending_path.is_file()
        except OSError:
            return False

    def _set_pending(self, pending):

        try:
            if pending:
                self.pending_path.parent.mkdir(
                    parents=True, exist_ok=True
                )
                self.pending_path.write_text("1", encoding="utf-8")
            else:
                self.pending_path.unlink()
        except OSError:
            pass

    def _apply(self):
        """Runs the prompt for whatever is unprotected and returns
        (outcome, names now protected, names still unprotected)."""

        before = self.status()["unprotected"]

        if not before:
            return ELEVATION_DONE, [], []

        outcome = self.elevate([entry["port"] for entry in before])
        self.reservations.forget()

        still = {
            entry["port"] for entry in self.status()["unprotected"]
        }

        return (
            outcome,
            [e["name"] for e in before if e["port"] not in still],
            [e["name"] for e in before if e["port"] in still],
        )

    def protect(self):

        try:
            outcome, done, remaining = self._apply()
        except Exception:
            outcome, done, remaining = ELEVATION_FAILED, [], []

        if outcome == ELEVATION_DECLINED:
            return {
                "ok": False,
                "message": (
                    "Windows was not given permission, so nothing "
                    "was changed. Press the button again and choose "
                    "Yes when Windows asks."
                ),
            }

        if outcome == ELEVATION_FAILED:
            return {
                "ok": False,
                "message": (
                    "StreamGaffer could not ask Windows for "
                    "permission. Nothing was changed."
                ),
            }

        if not done and not remaining:
            return {
                "ok": True,
                "message": (
                    "Everything is already protected. Nothing was "
                    "changed."
                ),
            }

        # StreamGaffer's own connections are finished by restarting
        # StreamGaffer; a player's only by closing that player, which
        # a restart of StreamGaffer does nothing for.
        own = [name for name in remaining if name in self.own_names]
        others = [
            name for name in remaining if name not in self.own_names
        ]

        self._set_pending(bool(own))

        if not remaining:
            return {
                "ok": True,
                "message": (
                    "Protected. Windows can no longer take the "
                    "connections StreamGaffer and your players use."
                ),
            }

        message = (
            f"{_join(done)} {'is' if len(done) == 1 else 'are'}"
            " now protected. "
            if done
            else ""
        )

        if others:
            message += (
                f"{_join(others)} could not be protected while "
                f"open. Close {'it' if len(others) == 1 else 'them'}"
                " and press Protect my connections again. "
            )

        if own:
            message += (
                f"{_join(own)} could not be protected while in use. "
                "Press Restart StreamGaffer to finish: Windows will "
                "ask for permission once more as it starts."
            )

        return {
            "ok": True,
            "restart": bool(own),
            "message": message.strip(),
        }

    def finish_pending(self):
        """Called once at start-up, before StreamGaffer opens its own
        ports. Only does anything when protect() left work behind, and
        never asks twice: the reminder is dropped before the prompt."""

        if not self.is_pending():
            return False

        self._set_pending(False)

        try:
            self._apply()
        except Exception:
            pass

        return True


def _join(names):

    names = list(names)

    if len(names) <= 1:
        return "".join(names)

    return ", ".join(names[:-1]) + " and " + names[-1]


def default_targets(own_ports, players, address_players=()):
    """own_ports: [(name, port)] for StreamGaffer itself. players:
    [(name, controller)] - each installed player's saved port.
    address_players: [(name, controller)] for players and servers
    whose address the user types in (Kodi, VLC, Jellyfin, Emby,
    Plex) - only when that address is this PC itself."""

    def targets():

        result = list(own_ports)

        for name, controller in players:
            try:
                if controller.is_installed():
                    result.append(
                        (name, controller._playback_settings()["port"])
                    )
            except Exception:
                continue

        for name, controller in address_players:
            try:
                if not controller.is_configured():
                    continue

                port = loopback_port(controller._base_url())
            except Exception:
                continue

            if port is not None:
                result.append((name, port))

        return result

    return targets
