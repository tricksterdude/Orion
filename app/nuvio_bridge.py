import base64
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


def java_string_hash(value):

    number = 0
    encoded = value.encode(
        "utf-16-be",
        errors="surrogatepass",
    )

    for index in range(0, len(encoded), 2):
        character = (
            encoded[index] << 8
            | encoded[index + 1]
        )
        number = (
            31 * number + character
        ) & 0xFFFFFFFF

    if number >= 0x80000000:
        number -= 0x100000000

    return number


STABLE_SOURCE_SEGMENT = re.compile(r"^[A-Za-z0-9_-]{8,}$")


def stable_source_id(url):
    """AIOStreams re-signs a stream's outer playback token on every
    query, so the exact URL - and the (length, hash) fingerprint
    Nuvio's own console reports - changes even for what is otherwise
    the same underlying source. That breaks Nuvio's Resume, which
    attaches using whatever URL it cached from a much earlier query;
    nothing freshly refetched will ever share that fingerprint again.

    Debrid-sourced playback URLs embed a stable torrent hash in one
    of their base64-encoded path segments, unaffected by the outer
    token changing - confirmed against real, live AIOStreams via
    StreamGaffer responses. Streams without this shape (direct addon URLs,
    non-debrid sources) simply have no stable id, and fall back to
    ordinary exact-fingerprint matching only."""

    try:
        parts = urlparse(url).path.split("/")
    except ValueError:
        return None

    for part in parts:

        if not part or not STABLE_SOURCE_SEGMENT.fullmatch(
            part
        ):
            continue

        try:
            padding = "=" * ((-len(part)) % 4)
            decoded = base64.urlsafe_b64decode(
                part + padding
            )
            payload = json.loads(decoded)
        except (ValueError, TypeError):
            continue

        if not isinstance(payload, dict):
            continue

        source_hash = payload.get("hash")

        if isinstance(source_hash, str) and source_hash:
            return f"torrent:{source_hash.casefold()}"

    return None


class NuvioStreamRegistry:

    MAX_QUERIES = 32
    MAX_AGE_SECONDS = 180
    MAX_STABLE_SOURCES = 64

    def __init__(self, clock=None):

        self.clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._queries = {}
        # A longer-lived index, separate from the short-lived
        # per-query fingerprints above: maps a stable source identity
        # to whatever fingerprint most recently pointed at it, and
        # that identity to the latest known-good candidate for it.
        # This is what lets a stale Resume fingerprint - unresolvable
        # against any freshly refetched query - still be matched to
        # a current, playable URL.
        self._stable_candidates = {}
        self._fingerprint_aliases = {}
        self._stable_order = []

    def remember(self, content_type, content_id, streams):

        fingerprints = {}
        stable_updates = []

        for stream in streams:

            if not isinstance(stream, dict):
                continue

            stream_url = stream.get("url")

            if not isinstance(stream_url, str):
                continue

            fingerprint = (
                len(stream_url),
                java_string_hash(stream_url),
            )
            candidate = {
                "url": stream_url,
                "filename": (
                    stream.get("behaviorHints")
                    or {}
                ).get("filename"),
                "source_host": (
                    urlparse(stream_url).hostname
                ),
            }

            fingerprints.setdefault(
                fingerprint,
                [],
            ).append(candidate)

            stable_id = stable_source_id(stream_url)

            if stable_id is not None:
                stable_updates.append(
                    (stable_id, fingerprint, candidate)
                )

        now = self.clock()

        with self._lock:
            self._discard_expired(now)
            self._queries[
                (content_type, content_id)
            ] = {
                "saved_at": now,
                "fingerprints": fingerprints,
            }

            while len(self._queries) > self.MAX_QUERIES:
                oldest = min(
                    self._queries,
                    key=lambda key: self._queries[
                        key
                    ]["saved_at"],
                )
                self._queries.pop(oldest, None)

            for (
                stable_id,
                fingerprint,
                candidate,
            ) in stable_updates:
                self._remember_stable_locked(
                    stable_id,
                    fingerprint,
                    candidate,
                )

    def _remember_stable_locked(
        self,
        stable_id,
        fingerprint,
        candidate,
    ):

        self._stable_candidates[stable_id] = candidate
        self._fingerprint_aliases[fingerprint] = stable_id

        if stable_id in self._stable_order:
            self._stable_order.remove(stable_id)

        self._stable_order.append(stable_id)

        while (
            len(self._stable_order)
            > self.MAX_STABLE_SOURCES
        ):
            evicted = self._stable_order.pop(0)
            self._stable_candidates.pop(evicted, None)

    def resolve_stable(self, length, fingerprint_hash):

        fingerprint = (
            int(length),
            int(fingerprint_hash),
        )

        with self._lock:
            stable_id = self._fingerprint_aliases.get(
                fingerprint
            )

            if stable_id is None:
                return None

            candidate = self._stable_candidates.get(
                stable_id
            )

            return (
                dict(candidate)
                if candidate is not None
                else None
            )

    def resolve(
        self,
        content_type,
        content_id,
        length,
        fingerprint_hash,
    ):

        now = self.clock()

        with self._lock:
            self._discard_expired(now)
            query = self._queries.get(
                (content_type, content_id)
            )

            if query is None:
                return None

            matches = query["fingerprints"].get(
                (int(length), int(fingerprint_hash)),
                [],
            )

            if len(matches) != 1:
                return None

            return dict(matches[0])

    def resolve_recent(self, length, fingerprint_hash):

        now = self.clock()
        fingerprint = (
            int(length),
            int(fingerprint_hash),
        )

        with self._lock:
            self._discard_expired(now)
            matches = []

            for content, query in self._queries.items():
                for candidate in query["fingerprints"].get(
                    fingerprint,
                    [],
                ):
                    matches.append(
                        (content, candidate)
                    )

            if len(matches) != 1:
                return None

            content, candidate = matches[0]
            selected = dict(candidate)
            selected["content_type"] = content[0]
            selected["content_id"] = content[1]

            return selected

    def _discard_expired(self, now):

        expired = [
            key
            for key, value in self._queries.items()
            if now - value["saved_at"]
            > self.MAX_AGE_SECONDS
        ]

        for key in expired:
            self._queries.pop(key, None)


class NuvioPlaybackTelemetry:

    HANDOVER_GRACE_SECONDS = 12.0
    NEXT_SELECTION_GRACE_SECONDS = 45.0
    # Resume can attach to a remembered stream immediately, before the
    # bridge's own refetch of that title's stream list has completed -
    # unlike a fresh manual selection, which necessarily waits for that
    # list before the user can pick anything. Without this grace
    # window, an attach that arrives first would never be matched, since
    # nothing has been recorded for its fingerprint yet.
    PENDING_ATTACH_TIMEOUT_SECONDS = 8.0
    CHECKPOINT_VERSION = 1
    # Nuvio's own process still being confirmed running is the real
    # safety gate here - this age limit only guards against a
    # completely different, long-past session. It needs to be
    # generous enough to survive a realistic restart or maintenance
    # gap, not just a same-minute crash recovery.
    CHECKPOINT_MAX_AGE_SECONDS = 3600.0

    STREAM_EVENT = re.compile(
        r"\(StreamsRepo\) Found \d+ addons "
        r"for stream type=(movie|series) "
        r"id=(\S+)"
    )
    ATTACH_EVENT = re.compile(
        r"\(NativePlayerControls\) attach requested "
        r".*?length=(\d+) hash=(-?\d+)"
    )
    PLAYING_EVENT = re.compile(
        r"\(NativePlayerControls\) updateControls "
        r".*?title=(.*?) pos=(\d+) duration=(\d+)"
    )
    STOP_EVENT = re.compile(
        r"\(NativePlayerControls\) "
        r"pre-navigation dispose (started|completed)"
        r"(?: .*?\bhandle=(\S+))?"
    )

    def __init__(
        self,
        registry=None,
        clock=None,
        checkpoint_path=None,
    ):

        self.registry = registry or NuvioStreamRegistry()
        self.clock = clock or time.monotonic
        self.checkpoint_path = Path(
            checkpoint_path
            or "data/nuvio_playback_recovery.json"
        )
        self._lock = threading.Lock()
        self._content_type = None
        self._content_id = None
        self._selected = None
        self._title = None
        self._playing = False
        self._selection_generation = 0
        self._stop_generation = 0
        self._pending_stop_at = None
        self._pending_stop_handle = None
        self._ignored_stop_handles = {}
        self._suppressed_resume_url = None
        self._pending_attach = None

    def _finish_pending_stop(self):

        if (
            self._pending_stop_at is None
            or self.clock() < self._pending_stop_at
        ):
            return

        self._pending_stop_at = None
        self._pending_stop_handle = None
        self._suppressed_resume_url = None
        self._playing = False
        self._selected = None
        self._stop_generation += 1
        self._clear_checkpoint()

    def _discard_ignored_stops(self, now):

        expired = [
            handle
            for handle, deadline
            in self._ignored_stop_handles.items()
            if now > deadline
        ]

        for handle in expired:
            self._ignored_stop_handles.pop(
                handle,
                None,
            )

    def _write_checkpoint_locked(self):

        if self._selected is None:
            return

        try:
            self.checkpoint_path.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            temporary_path = self.checkpoint_path.with_name(
                f"{self.checkpoint_path.name}.tmp"
            )
            payload = {
                "version": self.CHECKPOINT_VERSION,
                "saved_at": time.time(),
                "selected": dict(self._selected),
            }

            with open(
                temporary_path,
                "w",
                encoding="utf-8",
            ) as handle:
                json.dump(payload, handle)

            temporary_path.replace(self.checkpoint_path)
        except OSError:
            pass

    def _clear_checkpoint(self):

        try:
            self.checkpoint_path.unlink()
        except OSError:
            pass

    def load_checkpoint(self):
        """Read the last known selection saved before StreamGaffer last
        stopped. Nuvio only reports playback through one-time console
        events, so a fresh StreamGaffer process cannot ask it what is
        currently playing the way it can poll Jellyfin or AIOStreams;
        this checkpoint is the only way to rejoin a title that was
        already playing across a restart."""

        try:
            payload = json.loads(
                self.checkpoint_path.read_text(
                    encoding="utf-8"
                )
            )
        except (OSError, ValueError, TypeError):
            return None

        if (
            not isinstance(payload, dict)
            or payload.get("version")
            != self.CHECKPOINT_VERSION
        ):
            return None

        saved_at = payload.get("saved_at")

        if not isinstance(saved_at, (int, float)):
            return None

        if (
            time.time() - saved_at
            > self.CHECKPOINT_MAX_AGE_SECONDS
        ):
            return None

        selected = payload.get("selected")

        if (
            not isinstance(selected, dict)
            or not selected.get("url")
        ):
            return None

        return dict(selected)

    def adopt_recovered_selection(self, selected):

        with self._lock:
            self._content_type = selected.get(
                "content_type"
            )
            self._content_id = selected.get("content_id")
            self._selected = dict(selected)
            self._playing = True
            self._selection_generation += 1

    def _resolve_attach(
        self,
        content_type,
        content_id,
        length,
        fingerprint_hash,
        handover_active,
        force_playing=False,
    ):
        """Try to match a native attach against the bridge registry
        and, if found, apply it. Returns whether a match was found."""

        selected = None

        if content_type and content_id:
            selected = self.registry.resolve(
                content_type,
                content_id,
                length,
                fingerprint_hash,
            )

            if selected is not None:
                selected["content_type"] = content_type
                selected["content_id"] = content_id

        if selected is None:
            # Nuvio's Play Next Episode path can omit the normal
            # StreamsRepo console event. The bridge has still recorded
            # the exact, short-lived response fingerprints, so resolve
            # the attachment across those recent queries. Ambiguous
            # fingerprints continue to fail closed.
            selected = self.registry.resolve_recent(
                length,
                fingerprint_hash,
            )

        if selected is None:
            # Resume attaches using a URL cached from a much earlier
            # query - AIOStreams re-signs its outer playback token on
            # every request, so that fingerprint will never appear in
            # anything freshly refetched. A stable source identity
            # embedded in the URL itself, surviving the re-signing,
            # is the last resort. Each stable identity maps to exactly
            # one current candidate, so this still fails closed rather
            # than guessing among several options.
            stable = self.registry.resolve_stable(
                length,
                fingerprint_hash,
            )

            if stable is not None and content_type and content_id:
                stable["content_type"] = content_type
                stable["content_id"] = content_id
                selected = stable

        if selected is None:
            return False

        incoming = (
            selected["content_type"],
            selected["content_id"],
        )
        current = (content_type, content_id)

        with self._lock:
            previous_url = (
                self._selected.get("url")
                if self._selected is not None
                else None
            )
            incoming_url = selected.get("url")

            # Back navigation can briefly attach the exact same native
            # stream again while its stop grace is active. Keep waiting
            # for the real stop instead of publishing a false
            # next-title selection and refreshing HDMI twice.
            if previous_url and incoming_url == previous_url:
                self._selected = selected

                if self._pending_stop_at is not None:
                    self._suppressed_resume_url = incoming_url

                return True

            now = self.clock()

            if handover_active and self._pending_stop_handle:
                self._ignored_stop_handles[
                    self._pending_stop_handle
                ] = (now + self.HANDOVER_GRACE_SECONDS)

            self._content_type = incoming[0]
            self._content_id = incoming[1]
            self._selected = selected
            self._pending_stop_at = None
            self._pending_stop_handle = None
            self._suppressed_resume_url = None

            if (
                handover_active and incoming != current
            ) or force_playing:
                # A new, exact bridged attachment is sufficient
                # evidence of an active handover even when Nuvio does
                # not emit another updateControls line. force_playing
                # covers the equivalent case for a delayed resolution:
                # Nuvio already confirmed real playback progress while
                # this attach was still pending a match, so that
                # confirmation must not be lost now that it resolves.
                self._playing = True
                self._selection_generation += 1
                self._write_checkpoint_locked()
            else:
                self._playing = False

        return True

    def retry_pending_attach(self):
        """Re-attempt matching an attach that arrived before the bridge
        had recorded its stream, such as Nuvio's Resume path. Meant to
        be polled by the playback provider's own watch loop."""

        with self._lock:
            pending = self._pending_attach

            if pending is None:
                return

            if self.clock() > pending["expires_at"]:
                self._pending_attach = None
                return

        resolved = self._resolve_attach(
            pending["content_type"],
            pending["content_id"],
            pending["length"],
            pending["hash"],
            pending["handover_active"],
            force_playing=pending.get(
                "confirmed_playing",
                False,
            ),
        )

        if resolved:
            with self._lock:
                self._pending_attach = None

    def consume(self, line):

        stream = self.STREAM_EVENT.search(line)

        if stream:
            with self._lock:
                content_type = stream.group(1)
                content_id = stream.group(2)
                previous = (
                    self._content_type,
                    self._content_id,
                )
                incoming = (content_type, content_id)
                self._content_type = content_type
                self._content_id = content_id

                # Stream resolution for a different episode is positive
                # evidence that Nuvio is handing over rather than stopping.
                # Keep the current cinema checkpoints while the new player
                # loads; a matched attach will cancel the pending stop.
                if (
                    self._pending_stop_at is not None
                    and incoming != previous
                ):
                    self._pending_stop_at = (
                        self.clock()
                        + self.NEXT_SELECTION_GRACE_SECONDS
                    )
            return

        attach = self.ATTACH_EVENT.search(line)

        if attach:
            with self._lock:
                content_type = self._content_type
                content_id = self._content_id
                handover_active = (
                    self._playing
                    or self._pending_stop_at is not None
                )

            length = int(attach.group(1))
            fingerprint_hash = int(attach.group(2))

            resolved = self._resolve_attach(
                content_type,
                content_id,
                length,
                fingerprint_hash,
                handover_active,
            )

            if not resolved:
                # Nothing has been recorded for this fingerprint yet -
                # most likely a Resume that attached before the bridge's
                # refetch of this title's streams completed. Keep trying
                # for a short window instead of giving up immediately.
                with self._lock:
                    self._pending_attach = {
                        "content_type": content_type,
                        "content_id": content_id,
                        "length": length,
                        "hash": fingerprint_hash,
                        "handover_active": handover_active,
                        "confirmed_playing": False,
                        "expires_at": (
                            self.clock()
                            + self.PENDING_ATTACH_TIMEOUT_SECONDS
                        ),
                    }
            return

        playing = self.PLAYING_EVENT.search(line)

        if playing:
            position = int(playing.group(2))
            duration = int(playing.group(3))

            if duration > 0 and position > 0:
                with self._lock:
                    self._title = playing.group(1).strip()

                    if (
                        self._pending_stop_at is not None
                        and self._selected is not None
                        and self._suppressed_resume_url
                        == self._selected.get("url")
                    ):
                        return

                    if (
                        self._selected is not None
                        and not self._playing
                    ):
                        self._playing = True
                        self._pending_stop_at = None
                        self._selection_generation += 1
                        self._write_checkpoint_locked()
                    elif (
                        self._selected is None
                        and self._pending_attach is not None
                    ):
                        # This attach hasn't resolved yet, but Nuvio
                        # has already confirmed real playback progress
                        # for it - that confirmation must not be lost
                        # once the bridge catches up and it resolves.
                        self._pending_attach[
                            "confirmed_playing"
                        ] = True
            return

        stop = self.STOP_EVENT.search(line)

        if stop:
            with self._lock:
                now = self.clock()
                phase = stop.group(1)
                handle = stop.group(2)
                self._discard_ignored_stops(now)

                # A started event seen before the next attachment records
                # the old native-player handle.  Ignore only that handle's
                # late completion after the handover; a real stop of the
                # current player must still begin the normal grace period.
                if (
                    phase == "completed"
                    and handle
                    and handle in self._ignored_stop_handles
                ):
                    self._ignored_stop_handles.pop(
                        handle,
                        None,
                    )
                    return

                if self._playing or self._selected:
                    self._playing = False
                    self._pending_stop_at = (
                        now
                        + self.HANDOVER_GRACE_SECONDS
                    )
                    self._pending_stop_handle = handle

    def process_stopped(self):
        """Fires when StreamGaffer's capture of Nuvio's console output ends -
        which happens both when Nuvio genuinely exits AND whenever
        StreamGaffer's own process is restarting and tears down that capture
        itself. It must not clear the saved checkpoint: that would
        erase the very thing a restart needs to rejoin an
        already-playing session. Only a real stop event parsed from
        Nuvio's own output (_finish_pending_stop) does that."""

        with self._lock:
            if self._playing or self._selected:
                self._playing = False
                self._selected = None
                self._pending_stop_at = None
                self._pending_stop_handle = None
                self._ignored_stop_handles.clear()
                self._suppressed_resume_url = None
                self._stop_generation += 1

    def snapshot(self):

        with self._lock:
            self._discard_ignored_stops(
                self.clock()
            )
            self._finish_pending_stop()

            return {
                "playing": self._playing,
                "selected": (
                    dict(self._selected)
                    if self._selected is not None
                    else None
                ),
                "title": self._title,
                "selection_generation": (
                    self._selection_generation
                ),
                "stop_generation": self._stop_generation,
                "handover_pending": (
                    self._pending_stop_at is not None
                ),
            }


@dataclass(frozen=True)
class NuvioBridgeResponse:

    body: bytes
    status_code: int
    content_type: str


class NuvioAIOStreamsBridge:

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
        registry=None,
        template_updates=None,
        services_path=None,
        session_factory=None,
    ):

        self.registry = registry or NuvioStreamRegistry()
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

        return (
            "http://127.0.0.1:8765/"
            "players/nuvio/bridge/manifest.json"
        )

    def readiness(
        self,
        nuvio_status=None,
        enabled_providers=None,
    ):

        nuvio_status = dict(nuvio_status or {})
        enabled_providers = {
            str(name).strip().casefold()
            for name in (enabled_providers or [])
        }

        service_configured = False
        service_error = None

        try:
            self._base_url()
            service_configured = True
        except TemplateUpdateError as error:
            service_error = str(error)

        linked = False
        link_error = None
        template_version = None

        try:
            state = self.template_updates._load_state()
        except TemplateUpdateError as error:
            state = None
            link_error = str(error)

        if isinstance(state, dict):
            linked = bool(
                state.get("uuid")
                and state.get("encrypted_password")
            )
            template_version = state.get(
                "applied_version"
            )

        installed = bool(nuvio_status.get("installed"))
        # There is no verified-version allowlist any more: detection is
        # attempted for every installed Nuvio version, and the running
        # app says on screen when one has not been seen to work yet (see
        # NuvioController.telemetry_confirmed()).
        supported = installed
        provider_enabled = (
            "nuvio" in enabled_providers
        )
        manifest_available = (
            service_configured and linked
        )
        ready = all(
            (
                manifest_available,
                installed,
                supported,
                provider_enabled,
            )
        )

        if not service_configured:
            message = (
                service_error
                or "Add the local AIOStreams service first."
            )
        elif not linked:
            message = (
                link_error
                or "Link the existing AIOStreams configuration securely."
            )
        elif not installed:
            message = "Install Nuvio Desktop to continue."
        elif not provider_enabled:
            message = (
                "Enable Nuvio playback monitoring, then restart StreamGaffer."
            )
        else:
            message = (
                "AIOStreams via StreamGaffer is ready to install in Nuvio."
            )

        return {
            "ready": ready,
            "message": message,
            "service_configured": service_configured,
            "linked": linked,
            "nuvio_installed": installed,
            "nuvio_supported": supported,
            "provider_enabled": provider_enabled,
            "manifest_available": manifest_available,
            "manifest_url": (
                self.manifest_url()
                if manifest_available
                else None
            ),
            "template_version": template_version,
        }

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
                "Relink AIOStreams in StreamGaffer before installing "
                "the Nuvio bridge."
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

            return NuvioBridgeResponse(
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
                    identifier + ".orion.nuvio"
                )
                name = str(
                    document.get("name")
                    or "AIOStreams"
                )
                document["name"] = (
                    name + " via StreamGaffer"
                )

            return json.dumps(document).encode("utf-8")

        match = self.STREAM_PATH.fullmatch(subpath)

        if match and isinstance(document, dict):
            streams = document.get("streams", [])

            if isinstance(streams, list):
                self.registry.remember(
                    match.group(1),
                    match.group(2),
                    streams,
                )

        return body


nuvio_stream_registry = NuvioStreamRegistry()
nuvio_playback_telemetry = NuvioPlaybackTelemetry(
    registry=nuvio_stream_registry
)
nuvio_aiostreams_bridge = NuvioAIOStreamsBridge(
    registry=nuvio_stream_registry
)
