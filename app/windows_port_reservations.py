import errno
import re
import socket
import subprocess
import threading
import time
from urllib.parse import urlsplit


# Found live 2026-10-03 on Richard's own PC: after an overnight shutdown
# Windows reserved TCP 13533-13632 for itself (the kind of block
# Hyper-V/WSL/Docker take, reshuffled at every boot). That range holds
# 13579 and 13580, MPC-HC's and MPC-BE's web-interface ports, so the
# players could no longer open them and StreamGaffer silently saw
# nothing playing. Nothing anywhere said why.
#
# Checked on that same PC: a port reserved by an *administered*
# exclusion (the ones `netsh` marks with "*", added on purpose) can
# still be opened by an ordinary program. Only Windows' own dynamic
# reservations refuse it. So "listed by netsh" alone is not the test -
# trying to open the port is.
PORT_FREE = "free"
PORT_IN_USE = "in_use"
PORT_RESERVED = "reserved"
PORT_DENIED = "denied"
PORT_UNKNOWN = "unknown"

_WSAEACCES = 10013
_WSAEADDRINUSE = 10048

_RANGE_LINE = re.compile(r"^\s*(\d+)\s+(\d+)\s*(\*)?\s*$")

_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


def loopback_port(url):
    """The port in url when it points at this PC itself
    (localhost/127.0.0.1/::1), else None. A player on another device
    opens its port on that device, where this PC's reservations do not
    apply - so only a loopback address is worth checking."""

    try:
        parsed = urlsplit(str(url or ""))
        hostname = (parsed.hostname or "").casefold()
        port = parsed.port
    except ValueError:
        return None

    if hostname not in _LOOPBACK_HOSTS:
        return None

    if port is None:
        port = 443 if parsed.scheme == "https" else 80

    return port


def parse_excluded_port_ranges(text):
    """(start, end, administered) for each range in the output of
    `netsh int ipv4 show excludedportrange protocol=tcp`. Reads only
    the number rows, so it does not depend on the Windows display
    language."""

    ranges = []

    for line in str(text or "").splitlines():
        match = _RANGE_LINE.match(line)

        if not match:
            continue

        start, end = int(match.group(1)), int(match.group(2))

        if 0 < start <= end <= 65535:
            ranges.append((start, end, match.group(3) is not None))

    return tuple(ranges)


class WindowsPortReservations:

    CACHE_SECONDS = 60.0
    COMMAND_TIMEOUT = 5.0
    COMMAND = (
        "netsh",
        "int",
        "ipv4",
        "show",
        "excludedportrange",
        "protocol=tcp",
    )
    # Well clear of the 1024-5000 and 49152+ ranges Windows hands out
    # on its own, and of the 13xxx block it took on Richard's PC.
    SUGGESTED_PORTS = range(24680, 24700)

    def __init__(self, socket_factory=None, run=None, clock=None):

        self.socket_factory = socket_factory or socket.socket
        self.run = run or self._run_netsh
        self.clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._ranges = None
        self._ranges_at = None

    @classmethod
    def _run_netsh(cls):

        startupinfo = None
        creationflags = 0

        if hasattr(subprocess, "STARTUPINFO"):
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            creationflags = getattr(
                subprocess, "CREATE_NO_WINDOW", 0
            )

        completed = subprocess.run(
            cls.COMMAND,
            capture_output=True,
            text=True,
            timeout=cls.COMMAND_TIMEOUT,
            check=False,
            startupinfo=startupinfo,
            creationflags=creationflags,
        )

        return completed.stdout

    def excluded_ranges(self):
        """Windows' reserved TCP ranges, cached briefly - netsh is a
        subprocess, far too slow to run on every status poll."""

        now = self.clock()

        with self._lock:
            if (
                self._ranges is not None
                and now - self._ranges_at < self.CACHE_SECONDS
            ):
                return self._ranges

        try:
            ranges = parse_excluded_port_ranges(self.run())
        except Exception:
            ranges = ()

        with self._lock:
            self._ranges = ranges
            self._ranges_at = self.clock()

        return ranges

    def forget(self):
        """Drops the cached ranges - for right after something has
        changed them (see app/port_protection.py)."""

        with self._lock:
            self._ranges = None
            self._ranges_at = None

    def _in_excluded_range(self, port, administered=None):

        return any(
            start <= port <= end
            and (administered is None or administered == flag)
            for start, end, flag in self.excluded_ranges()
        )

    def _try_open(self, port, host):

        try:
            sock = self.socket_factory(
                socket.AF_INET, socket.SOCK_STREAM
            )
        except OSError:
            return PORT_UNKNOWN

        try:
            sock.bind((host, port))
        except OSError as error:
            code = getattr(error, "winerror", None) or error.errno

            if code in (_WSAEACCES, errno.EACCES):
                return PORT_DENIED

            if code in (_WSAEADDRINUSE, errno.EADDRINUSE):
                return PORT_IN_USE

            return PORT_UNKNOWN
        finally:
            try:
                sock.close()
            except OSError:
                pass

        return PORT_FREE

    def probe(self, port, host="127.0.0.1"):
        """What would happen if a program tried to open this port now.

        Opening it is tried first: it takes microseconds and is the
        real test. netsh is only consulted when Windows refuses, to
        tell "reserved by Windows" from some other refusal."""

        state = self._try_open(port, host)

        if state != PORT_DENIED:
            return state

        if self._in_excluded_range(port, administered=False):
            return PORT_RESERVED

        return PORT_DENIED

    def is_reserved(self, port):

        return self.probe(port) == PORT_RESERVED

    def suggest_port(self, avoid=()):
        """A port that can be opened right now and that Windows has
        not listed in any reserved range, or None."""

        avoid = {int(port) for port in avoid if port}

        for port in self.SUGGESTED_PORTS:
            if port in avoid or self._in_excluded_range(port):
                continue

            if self._try_open(port, "127.0.0.1") == PORT_FREE:
                return port

        return None


port_reservations = WindowsPortReservations()


def reserved_port_problem(reservations, url, name, how):
    """None, or a dict explaining that Windows has reserved the port
    `name` listens on at `url` on this PC.

    how(number) returns the sentence telling the user where to change
    it; number is the suggested free port, or "a different number"
    when none could be found. Shared by every player/server whose
    address the user types in (Kodi, VLC, Jellyfin, Emby, Plex)."""

    port = loopback_port(url)

    if port is None:
        return None

    try:
        if not reservations.is_reserved(port):
            return None

        suggested = reservations.suggest_port(avoid=(port,))
    except Exception:
        return None

    return {
        "port": port,
        "suggested_port": suggested,
        "message": (
            f"Windows has taken over the connection {name} uses to "
            f"talk to StreamGaffer (port {port}), so {name} cannot "
            "use it. This can happen after a restart, and it is not "
            f"a fault in {name}. "
            + how(suggested or "a different number")
        ),
    }
