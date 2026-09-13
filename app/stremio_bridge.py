import json
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlparse

import requests

from app.api.aiostreams_templates import (
    AIOStreamsTemplateUpdates,
    TemplateUpdateError,
)
from app.local_configuration import services_config_path


class StremioPlaybackTelemetry:
    """Stremio's current desktop shell exposes no way for Orion to
    verify what it is actually playing - unlike Jellyfin's Sessions
    API or Nuvio's own console events, there is no live signal left
    to confirm a real attach. This is a deliberate best-effort
    approximation instead of a verified fact: it treats a single,
    unambiguous stream option that stays the most recent AIOStreams
    request for DEBOUNCE_SECONDS, with nothing newer requested since,
    as evidence that playback probably started. Browsing a title's
    stream list without pressing play can still trigger it."""

    DEBOUNCE_SECONDS = 8.0

    def __init__(self, clock=None):

        self.clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._content_type = None
        self._content_id = None
        self._selected = None
        self._requested_at = None
        self._confirmed_key = None

    def record_request(self, content_type, content_id, streams):

        candidates = [
            stream
            for stream in streams
            if (
                isinstance(stream, dict)
                and isinstance(stream.get("url"), str)
            )
        ]

        with self._lock:
            self._content_type = content_type
            self._content_id = content_id
            self._selected = (
                candidates[0]
                if len(candidates) == 1
                else None
            )
            self._requested_at = self.clock()

    def confirmed_selection(self):

        with self._lock:

            if self._selected is None:
                return None

            key = (self._content_type, self._content_id)

            if key == self._confirmed_key:
                return None

            if (
                self.clock() - self._requested_at
                < self.DEBOUNCE_SECONDS
            ):
                return None

            self._confirmed_key = key
            stream_url = self._selected["url"]
            behavior = (
                self._selected.get("behaviorHints")
                or {}
            )

        return {
            "url": stream_url,
            "filename": behavior.get("filename"),
            "source_host": urlparse(
                stream_url
            ).hostname,
        }

    def reset(self):

        with self._lock:
            self._content_type = None
            self._content_id = None
            self._selected = None
            self._requested_at = None
            self._confirmed_key = None


@dataclass(frozen=True)
class StremioBridgeResponse:

    body: bytes
    status_code: int
    content_type: str


class StremioAIOStreamsBridge:

    PATH_PATTERN = re.compile(
        r"^[A-Za-z0-9._~!$&'()*+,;=:@%/-]+$"
    )
    STREAM_PATH = re.compile(
        r"^stream/(movie|series)/(.+)\.json$"
    )
    MAX_QUERY_LENGTH = 4096
    MAX_RESPONSE_BYTES = 10 * 1024 * 1024

    def __init__(
        self,
        telemetry=None,
        template_updates=None,
        services_path=None,
        session_factory=None,
    ):

        self.telemetry = (
            telemetry or StremioPlaybackTelemetry()
        )
        self.template_updates = (
            template_updates
            or AIOStreamsTemplateUpdates()
        )
        self.services_path = Path(
            services_path
            or services_config_path()
        )
        self.session_factory = (
            session_factory or requests.Session
        )

    @staticmethod
    def manifest_url():

        # Stremio's own addon-install fetch has been seen rejecting a
        # raw 127.0.0.1 URL ("Failed to fetch") while accepting the
        # equivalent localhost address, unlike Nuvio's bridge.
        return (
            "http://localhost:8765/"
            "players/stremio/bridge/manifest.json"
        )

    def _base_url(self):

        try:
            document = json.loads(
                self.services_path.read_text(
                    encoding="utf-8"
                )
            )
        except (OSError, ValueError, TypeError) as error:
            raise TemplateUpdateError(
                "The local AIOStreams service is not configured."
            ) from error

        for service in document.get("services", []):

            if not isinstance(service, dict):
                continue

            identifiers = {
                str(service.get("name", "")).casefold(),
                str(service.get("container", "")).casefold(),
            }

            if "aiostreams" not in identifiers:
                continue

            return self.template_updates._local_base_url(
                str(service.get("url", ""))
            )

        raise TemplateUpdateError(
            "The local AIOStreams service is not configured."
        )

    def _upstream_url(self, subpath, query_string=""):

        if (
            not subpath
            or len(subpath) > 2048
            or ".." in subpath
            or "\\" in subpath
            or not self.PATH_PATTERN.fullmatch(subpath)
        ):
            raise TemplateUpdateError(
                "The requested AIOStreams path is invalid."
            )

        if len(query_string) > self.MAX_QUERY_LENGTH:
            raise TemplateUpdateError(
                "The AIOStreams query is too large."
            )

        state = self.template_updates._load_state()

        if not state or not state.get("encrypted_password"):
            raise TemplateUpdateError(
                "Relink AIOStreams in Orion before installing "
                "the Stremio bridge."
            )

        target = (
            f"{self._base_url()}/stremio/"
            f"{quote(state['uuid'], safe='')}/"
            f"{quote(state['encrypted_password'], safe='')}/"
            f"{subpath}"
        )

        if query_string:
            target += f"?{query_string}"

        return target

    def fetch(self, subpath, query_string=""):

        target = self._upstream_url(
            subpath,
            query_string,
        )
        session = self.session_factory()

        try:
            response = session.get(
                target,
                timeout=20,
                allow_redirects=False,
            )
            body = response.content

            if len(body) > self.MAX_RESPONSE_BYTES:
                raise TemplateUpdateError(
                    "The AIOStreams response was too large."
                )

            content_type = response.headers.get(
                "Content-Type",
                "application/json",
            )

            if response.status_code == 200:
                body = self._prepare_body(
                    subpath,
                    body,
                )

            return StremioBridgeResponse(
                body=body,
                status_code=response.status_code,
                content_type=content_type,
            )
        except requests.RequestException as error:
            raise TemplateUpdateError(
                "The local AIOStreams service could not be reached."
            ) from error
        finally:
            session.close()

    def _prepare_body(self, subpath, body):

        try:
            document = json.loads(
                body.decode("utf-8")
            )
        except (UnicodeDecodeError, ValueError, TypeError):
            return body

        if subpath == "manifest.json":
            if isinstance(document, dict):
                identifier = str(
                    document.get("id")
                    or "aiostreams"
                )
                document["id"] = (
                    identifier + ".orion.stremio"
                )
                name = str(
                    document.get("name")
                    or "AIOStreams"
                )
                document["name"] = (
                    name + " via Orion"
                )

            return json.dumps(document).encode("utf-8")

        match = self.STREAM_PATH.fullmatch(subpath)

        if match and isinstance(document, dict):
            streams = document.get("streams", [])

            if isinstance(streams, list):
                self.telemetry.record_request(
                    match.group(1),
                    match.group(2),
                    streams,
                )

        return body


stremio_playback_telemetry = StremioPlaybackTelemetry()
stremio_aiostreams_bridge = StremioAIOStreamsBridge(
    telemetry=stremio_playback_telemetry
)
