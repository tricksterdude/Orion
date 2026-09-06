import ipaddress
import re
import socket
import time
import urllib.request
import xml.etree.ElementTree as ElementTree
from urllib.parse import urlsplit

from app.receivers.base import (
    ReceiverConfigurationError,
    ReceiverUnavailableError,
)
from app.receivers.denon_marantz import DenonMarantzReceiver


class ReceiverDiscovery:

    ADDRESS = ("239.255.255.250", 1900)
    SEARCH_TARGETS = (
        "urn:schemas-denon-com:device:ACT-Denon:1",
        "urn:schemas-upnp-org:device:MediaRenderer:1",
        "ssdp:all",
    )
    MAX_DESCRIPTION_BYTES = 256 * 1024
    PHYSICAL_FIELD = re.compile(
        r'(?:fn|name|model)\s*=\s*"([^"]+)"',
        re.IGNORECASE,
    )

    def __init__(
        self,
        socket_factory=None,
        url_opener=None,
        monotonic=None,
        interface_addresses=None,
        receiver_factory=None,
        timeout=2.5,
        description_timeout=0.75,
    ):

        self.socket_factory = socket_factory or socket.socket
        self.url_opener = url_opener or urllib.request.urlopen
        self.monotonic = monotonic or time.monotonic
        self.interface_addresses = (
            interface_addresses or self._interface_addresses
        )
        self.receiver_factory = (
            receiver_factory or DenonMarantzReceiver
        )
        self.timeout = float(timeout)
        self.description_timeout = float(description_timeout)

    @staticmethod
    def _local_address(value):

        try:
            address = ipaddress.ip_address(str(value or ""))
        except ValueError:
            return False

        return bool(
            address.is_private
            or address.is_link_local
            or address.is_loopback
        )

    @staticmethod
    def _headers(payload):

        try:
            text = payload.decode("iso-8859-1", errors="replace")
        except AttributeError:
            text = str(payload or "")

        lines = text.replace("\r\n", "\n").split("\n")

        if not lines or " 200 " not in f" {lines[0]} ":
            return {}

        headers = {}

        for line in lines[1:]:
            if ":" not in line:
                continue
            name, value = line.split(":", 1)
            headers[name.strip().casefold()] = value.strip()

        return headers

    @classmethod
    def _interface_addresses(cls):

        addresses = set()

        try:
            import psutil

            statistics = psutil.net_if_stats()

            for name, interface in psutil.net_if_addrs().items():
                state = statistics.get(name)

                if state is not None and not state.isup:
                    continue

                for address in interface:
                    if address.family != socket.AF_INET:
                        continue

                    parsed = ipaddress.ip_address(address.address)

                    if (
                        cls._local_address(address.address)
                        and not parsed.is_loopback
                        and not parsed.is_link_local
                    ):
                        addresses.add(address.address)
        except (ImportError, OSError, ValueError):
            pass

        if not addresses:
            try:
                for result in socket.getaddrinfo(
                    socket.gethostname(),
                    None,
                    socket.AF_INET,
                ):
                    address = result[4][0]

                    if (
                        cls._local_address(address)
                        and not ipaddress.ip_address(
                            address
                        ).is_loopback
                    ):
                        addresses.add(address)
            except (OSError, ValueError):
                pass

        return sorted(addresses)

    @staticmethod
    def _xml_value(root, name):

        wanted = name.casefold()

        for element in root.iter():
            local = element.tag.rsplit("}", 1)[-1].casefold()

            if local == wanted:
                return str(element.text or "").strip()

        return ""

    def _description(self, location, sender):

        parsed = urlsplit(str(location or ""))

        if (
            parsed.scheme != "http"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.hostname != sender
            or not self._local_address(parsed.hostname)
        ):
            return {}

        try:
            response = self.url_opener(
                location,
                timeout=self.description_timeout,
            )

            with response:
                payload = response.read(
                    self.MAX_DESCRIPTION_BYTES + 1
                )

            if len(payload) > self.MAX_DESCRIPTION_BYTES:
                return {}

            root = ElementTree.fromstring(payload)
        except (
            OSError,
            ValueError,
            ElementTree.ParseError,
        ):
            return {}

        return {
            "manufacturer": self._xml_value(
                root,
                "manufacturer",
            ),
            "model": self._xml_value(root, "modelName"),
            "name": self._xml_value(root, "friendlyName"),
        }

    @classmethod
    def _identity(cls, headers, description):

        physical = headers.get(
            "x-av-physical-unit-info",
            "",
        )
        details = " ".join(
            (
                headers.get("server", ""),
                headers.get("st", ""),
                headers.get("usn", ""),
                physical,
                description.get("manufacturer", ""),
                description.get("model", ""),
                description.get("name", ""),
            )
        ).casefold()

        if not any(
            marker in details
            for marker in (
                "denon",
                "marantz",
                "schemas-denon-com",
            )
        ):
            return None

        physical_names = cls.PHYSICAL_FIELD.findall(physical)
        name = (
            description.get("name")
            or (physical_names[0] if physical_names else "")
            or description.get("model")
            or "Denon / Marantz receiver"
        )

        return {
            "adapter": "denon_marantz",
            "family": "Denon / Marantz",
            "name": name[:120],
            "manufacturer": (
                description.get("manufacturer") or None
            ),
            "model": description.get("model") or None,
        }

    @classmethod
    def _request(cls, target):

        return (
            "M-SEARCH * HTTP/1.1\r\n"
            f"HOST: {cls.ADDRESS[0]}:{cls.ADDRESS[1]}\r\n"
            'MAN: "ssdp:discover"\r\n'
            "MX: 1\r\n"
            f"ST: {target}\r\n\r\n"
        ).encode("ascii")

    def _configured_candidate(self, configured):

        configured = configured or {}
        adapter = str(configured.get("adapter") or "none").strip()
        host = str(configured.get("host") or "").strip()

        if adapter != "denon_marantz" or not host:
            return None

        try:
            status = self.receiver_factory(host).status().as_dict()
        except (
            ReceiverConfigurationError,
            ReceiverUnavailableError,
            OSError,
        ):
            return None

        if not status.get("available"):
            return None

        name = str(configured.get("name") or "").strip()

        if name.casefold() in {"", "not configured"}:
            name = status.get("name") or "Denon / Marantz receiver"

        return {
            "id": f"denon_marantz-{host}",
            "adapter": "denon_marantz",
            "family": "Denon / Marantz",
            "name": name[:120],
            "manufacturer": None,
            "model": None,
            "host": host,
            "source": "Configured address · status verified",
            "verified": True,
        }

    def discover(self, configured_receiver=None):

        candidates = {}
        announcements = {}
        errors = []

        try:
            connection = self.socket_factory(
                socket.AF_INET,
                socket.SOCK_DGRAM,
                socket.IPPROTO_UDP,
            )
            connection.setsockopt(
                socket.IPPROTO_IP,
                socket.IP_MULTICAST_TTL,
                2,
            )
            connection.bind(("", 0))
            connection.settimeout(self.timeout)

            interfaces = list(self.interface_addresses()) or [None]

            for interface in interfaces:
                try:
                    if interface is not None:
                        connection.setsockopt(
                            socket.IPPROTO_IP,
                            socket.IP_MULTICAST_IF,
                            socket.inet_aton(interface),
                        )

                    for target in self.SEARCH_TARGETS:
                        connection.sendto(
                            self._request(target),
                            self.ADDRESS,
                        )
                except OSError:
                    continue

            deadline = self.monotonic() + self.timeout

            while self.monotonic() < deadline:
                remaining = max(deadline - self.monotonic(), 0.01)
                connection.settimeout(remaining)

                try:
                    payload, sender = connection.recvfrom(65535)
                except socket.timeout:
                    break

                host = str(sender[0] or "")

                if not self._local_address(host):
                    continue

                headers = self._headers(payload)

                if not headers:
                    continue

                announcement_key = (
                    host,
                    headers.get("location")
                    or headers.get("usn")
                    or headers.get("st"),
                )
                announcements[announcement_key] = (
                    headers,
                    host,
                )
        except OSError as error:
            errors.append(str(error))
        finally:
            try:
                connection.close()
            except (NameError, OSError):
                pass

        for headers, host in announcements.values():
            identity = self._identity(headers, {})
            description = {}

            if identity is None:
                description = self._description(
                    headers.get("location"),
                    host,
                )
                identity = self._identity(
                    headers,
                    description,
                )

            if identity is None:
                continue

            if not description and headers.get("location"):
                description = self._description(
                    headers.get("location"),
                    host,
                )
                enriched = self._identity(headers, description)

                if enriched is not None:
                    identity = enriched

            key = (identity["adapter"], host)
            candidates[key] = {
                "id": f'{identity["adapter"]}-{host}',
                **identity,
                "host": host,
                "source": "SSDP / UPnP",
                "verified": False,
            }

        configured = self._configured_candidate(
            configured_receiver
        )

        if configured is not None:
            key = (configured["adapter"], configured["host"])
            candidates.setdefault(key, configured)

        return {
            "candidates": sorted(
                candidates.values(),
                key=lambda item: (
                    item["family"].casefold(),
                    item["name"].casefold(),
                    item["host"],
                ),
            ),
            "errors": errors,
        }
