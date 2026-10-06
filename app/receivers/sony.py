import ipaddress
import re

import requests

from app.receivers.base import (
    ReceiverAdapter,
    ReceiverConfigurationError,
    ReceiverControlError,
    ReceiverUnavailableError,
)
from app.receivers.models import (
    ReceiverCapabilities,
    ReceiverStatus,
)


class SonyReceiver(ReceiverAdapter):

    # Sony's "Audio Control API" (community name: Songpal) - a JSON-RPC
    # over HTTP protocol used by Sony's mainstream soundbar/receiver
    # line (STR-DN series, HT-ST series, and similar). This is
    # deliberately NOT Sony's premium "ES" AVR line, which has no
    # comparable public protocol - building that would mean guessing at
    # command bytes, so it was left out entirely rather than attempted.
    # Written for StreamGaffer. rytilahti/python-songpal (GPL-3.0), the
    # library behind Home Assistant's own Songpal integration, was
    # consulted for protocol facts only: the /sony/<service> address,
    # method names, field names and values. Sony also publishes these
    # message formats itself. This adapter does not depend on that
    # library, matching how every other receiver adapter in this
    # project is self-contained.

    adapter_id = "sony"
    adapter_name = "Sony (mainstream, Songpal - not ES)"
    DEFAULT_PORT = 10000
    HOST_PATTERN = re.compile(
        r"^(?=.{1,253}$)(?!-)(?:[A-Za-z0-9-]{1,63}\.)*"
        r"[A-Za-z0-9][A-Za-z0-9-]{0,62}$"
    )
    CAPABILITIES = ReceiverCapabilities(
        power=True,
        selected_input=True,
        volume=True,
        mute=True,
        sound_mode=False,
        signal_format=False,
        control=True,
    )

    # Inputs are identified by the device's own "uri" scheme (e.g.
    # "extInput:hdmi?port=1"), not a numeric or hex code like the other
    # adapters - Sony's own app discovers these per device via
    # avContent.getCurrentExternalTerminalsStatus. Accept whatever URI
    # the device itself reports rather than guessing a fixed list.
    INPUT_URI_PATTERN = re.compile(
        r"^[A-Za-z0-9][A-Za-z0-9:_./?=&-]{0,127}$"
    )

    def __init__(
        self,
        host,
        port=DEFAULT_PORT,
        timeout=3.0,
        request_factory=None,
    ):

        self.host = self.validate_host(host)

        try:

            self.port = int(port)

        except (TypeError, ValueError):

            raise ReceiverConfigurationError(
                "The receiver port is invalid."
            )

        if not 1 <= self.port <= 65535:

            raise ReceiverConfigurationError(
                "The receiver port is invalid."
            )

        self.timeout = float(timeout)
        self.request_factory = request_factory or requests.post

    @classmethod
    def validate_host(cls, value):

        host = str(value or "").strip()

        if not host or any(
            character in host
            for character in "/\\?#@"
        ):

            raise ReceiverConfigurationError(
                "Enter only the receiver's IP address or host name."
            )

        try:

            address = ipaddress.ip_address(host)

            if not (
                address.is_private
                or address.is_loopback
                or address.is_link_local
            ):

                raise ReceiverConfigurationError(
                    "The receiver must use a local network address."
                )

            return host

        except ValueError:

            pass

        if not cls.HOST_PATTERN.fullmatch(host):

            raise ReceiverConfigurationError(
                "The receiver address is invalid."
            )

        local_name = (
            "." not in host
            or host.casefold().endswith(
                (
                    ".local",
                    ".lan",
                    ".home",
                    ".home.arpa",
                    ".internal",
                )
            )
        )

        if not local_name:

            raise ReceiverConfigurationError(
                "The receiver must use a local network host name."
            )

        return host

    @classmethod
    def validate_input(cls, value):

        source = str(value or "").strip()

        if not cls.INPUT_URI_PATTERN.fullmatch(source):

            raise ReceiverConfigurationError(
                "The receiver input must be the exact URI the device "
                "itself reports (e.g. extInput:hdmi?port=1) - found "
                "via the device's own app or discovery, not a fixed "
                "list, since it varies per device."
            )

        return source

    def _endpoint(self, service):

        return f"http://{self.host}:{self.port}/sony/{service}"

    def _call(self, service, method, params=None, unavailable_message=None):

        payload = {
            "method": method,
            "params": [params] if params is not None else [],
            "version": "1.0",
            "id": 1,
        }

        try:

            response = self.request_factory(
                self._endpoint(service),
                json=payload,
                timeout=self.timeout,
            )
            data = response.json()

        except (
            requests.RequestException,
            ValueError,
            TypeError,
        ) as error:

            raise ReceiverUnavailableError(
                unavailable_message
                or (
                    "The receiver did not answer StreamGaffer's "
                    "read-only status request."
                )
            ) from error

        if not isinstance(data, dict) or "error" in data:

            raise ReceiverUnavailableError(
                unavailable_message
                or "The receiver reported an error."
            )

        result = data.get("result")

        if not isinstance(result, list):

            raise ReceiverUnavailableError(
                unavailable_message
                or "The receiver returned no readable status."
            )

        if len(result) == 1:

            return result[0]

        return result

    def _control(self, service, method, params=None):

        try:

            self._call(
                service,
                method,
                params=params,
                unavailable_message=(
                    "The receiver did not accept StreamGaffer's "
                    "control request."
                ),
            )

        except ReceiverUnavailableError as error:

            raise ReceiverControlError(str(error)) from error

        return True

    def set_power(self, enabled):

        if not isinstance(enabled, bool):

            raise ReceiverControlError(
                "StreamGaffer refused an invalid receiver power request."
            )

        return self._control(
            "system",
            "setPowerStatus",
            {"status": "active" if enabled else "off"},
        )

    def select_input(self, source):

        return self._control(
            "avContent",
            "setPlayContent",
            {"uri": self.validate_input(source), "output": ""},
        )

    def set_muted(self, muted):

        if not isinstance(muted, bool):

            raise ReceiverControlError(
                "StreamGaffer refused an invalid receiver mute request."
            )

        return self._control(
            "audio",
            "setAudioMute",
            {"mute": "on" if muted else "off", "output": ""},
        )

    def status(self):

        power = self._call("system", "getPowerStatus")

        if not isinstance(power, dict):

            raise ReceiverUnavailableError(
                "The receiver returned no readable status."
            )

        volume = self._call("audio", "getVolumeInformation", {})
        volume_entry = (
            volume[0]
            if isinstance(volume, list) and volume
            else volume
            if isinstance(volume, dict)
            else {}
        )

        # Input status needs a newer API version/params shape on some
        # devices (Sony's own client negotiates this per device); this
        # deliberately only tries the baseline form rather than
        # implementing full version negotiation, so a selected input
        # may not always be readable - it never blocks power/mute/
        # volume, which are the actions StreamGaffer actually needs.
        try:

            terminals = self._call(
                "avContent",
                "getCurrentExternalTerminalsStatus",
            )
            terminals_list = (
                terminals
                if isinstance(terminals, list)
                else [terminals]
                if isinstance(terminals, dict)
                else []
            )
            active_input = next(
                (
                    terminal.get("uri")
                    for terminal in terminals_list
                    if isinstance(terminal, dict)
                    and terminal.get("active") == "active"
                ),
                None,
            )

        except ReceiverUnavailableError:

            active_input = None

        raw_status = str(power.get("status") or "")
        raw_mute = str(volume_entry.get("mute") or "")

        try:

            volume_db = (
                float(volume_entry.get("volume"))
                if volume_entry.get("volume") not in (None, "")
                else None
            )

        except (TypeError, ValueError):

            volume_db = None

        return ReceiverStatus(
            adapter=self.adapter_id,
            name=self.adapter_name,
            host=self.host,
            available=True,
            capabilities=self.CAPABILITIES,
            power=(
                "on"
                if raw_status == "active"
                else "standby"
                if raw_status
                else None
            ),
            selected_input=active_input,
            volume_db=volume_db,
            muted=(
                raw_mute == "on"
                if raw_mute in {"on", "off"}
                else None
            ),
            sound_mode=None,
        )
