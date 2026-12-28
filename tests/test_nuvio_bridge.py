import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.api.aiostreams_templates import TemplateUpdateError
from app.nuvio_bridge import (
    NuvioAIOStreamsBridge,
    NuvioPlaybackTelemetry,
    NuvioStreamRegistry,
    java_string_hash,
    stable_source_id,
)


def debrid_url(token, torrent_hash):
    """Build a URL shaped like a real AIOStreams via Orion debrid
    playback link: an outer signed token that changes on every query,
    wrapping a stable torrent-hash payload that doesn't."""

    metadata = base64.urlsafe_b64encode(
        json.dumps(
            {
                "type": "torrent",
                "title": "Cinema.Test.mkv",
                "hash": torrent_hash,
                "sources": [],
                "index": 0,
            }
        ).encode("utf-8")
    ).decode("ascii").rstrip("=")

    return (
        f"http://localhost:3500/api/v1/debrid/playback/"
        f"{token}/sig/{metadata}/tail"
    )


print("=" * 60)
print("NUVIO AIOSTREAMS BRIDGE TEST")
print("=" * 60)
print()


class Updates:

    @staticmethod
    def _load_state():
        return {
            "uuid": "11111111-2222-3333-4444-555555555555",
            "encrypted_password": "opaque/session+token",
            "applied_version": "3.2.5",
        }

    @staticmethod
    def _local_base_url(value):
        assert value == "http://127.0.0.1:3500"
        return value


class UnlinkedUpdates(Updates):

    @staticmethod
    def _load_state():
        return None


class Response:

    def __init__(self, document):
        self.content = json.dumps(document).encode("utf-8")
        self.status_code = 200
        self.headers = {"Content-Type": "application/json"}


class Session:

    def __init__(self):
        self.urls = []
        self.closed = False

    def get(self, url, **options):
        self.urls.append((url, options))

        if url.endswith("manifest.json"):
            return Response(
                {
                    "id": "com.aiostreams",
                    "name": "AIOStreams",
                    "resources": ["stream"],
                    "types": ["movie", "series"],
                }
            )

        return Response(
            {
                "streams": [
                    {
                        "url": "https://media.invalid/signed/one",
                        "behaviorHints": {
                            "filename": "Example.One.mkv"
                        },
                    },
                    {
                        "url": "https://media.invalid/signed/two",
                    },
                ]
            }
        )

    def close(self):
        self.closed = True


with TemporaryDirectory() as directory:
    services = Path(directory) / "services.json"
    services.write_text(
        json.dumps(
            {
                "services": [
                    {
                        "name": "AIOStreams",
                        "container": "aiostreams",
                        "url": "http://127.0.0.1:3500",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    registry = NuvioStreamRegistry()
    sessions = []

    def session_factory():
        session = Session()
        sessions.append(session)
        return session

    bridge = NuvioAIOStreamsBridge(
        registry=registry,
        template_updates=Updates(),
        services_path=services,
        session_factory=session_factory,
    )

    readiness = bridge.readiness(
        nuvio_status={
            "installed": True,
            "playback_detection": True,
        },
        enabled_providers=["AIOStreams", "Nuvio"],
    )
    assert readiness["ready"] is True
    assert readiness["service_configured"] is True
    assert readiness["linked"] is True
    assert readiness["provider_enabled"] is True
    assert readiness["manifest_url"] == bridge.manifest_url()
    assert readiness["template_version"] == "3.2.5"

    disabled = bridge.readiness(
        nuvio_status={
            "installed": True,
            "playback_detection": True,
        },
        enabled_providers=["AIOStreams"],
    )
    assert disabled["ready"] is False
    assert disabled["manifest_available"] is True
    assert "Enable Nuvio" in disabled["message"]

    unlinked_bridge = NuvioAIOStreamsBridge(
        registry=registry,
        template_updates=UnlinkedUpdates(),
        services_path=services,
        session_factory=session_factory,
    )
    unlinked = unlinked_bridge.readiness(
        nuvio_status={
            "installed": True,
            "playback_detection": True,
        },
        enabled_providers=["Nuvio"],
    )
    assert unlinked["linked"] is False
    assert unlinked["manifest_available"] is False
    assert unlinked["manifest_url"] is None

    print("✓ Existing AIOStreams links produce a safe setup checklist")

    # There is no verified-version allowlist any more: any installed
    # Nuvio is supported, and the running app says on screen when one
    # has not been seen to report playback yet.
    unconfirmed = bridge.readiness(
        nuvio_status={
            "installed": True,
            "telemetry_confirmed": False,
        },
        enabled_providers=["AIOStreams", "Nuvio"],
    )
    assert unconfirmed["ready"] is True
    assert unconfirmed["nuvio_supported"] is True

    not_installed = bridge.readiness(
        nuvio_status={"installed": False},
        enabled_providers=["AIOStreams", "Nuvio"],
    )
    assert not_installed["ready"] is False
    assert not_installed["nuvio_supported"] is False
    assert "Install Nuvio Desktop" in not_installed["message"]

    print("✓ Installed Nuvio is supported with no version gate, not installed fails closed")

    manifest = bridge.fetch("manifest.json")
    manifest_document = json.loads(manifest.body)
    assert manifest.status_code == 200
    assert manifest_document["id"].endswith(".orion.nuvio")
    assert manifest_document["name"].endswith(" via StreamGaffer")
    assert "opaque/session+token" not in manifest.body.decode("utf-8")
    assert sessions[-1].closed is True

    print("✓ Bridge manifest hides the saved AIOStreams credential")

    streams = bridge.fetch(
        "stream/movie/tt1234567.json",
        "bingeGroup=test",
    )
    assert streams.status_code == 200
    selected_url = "https://media.invalid/signed/one"
    selected = registry.resolve(
        "movie",
        "tt1234567",
        len(selected_url),
        java_string_hash(selected_url),
    )
    assert selected["url"] == selected_url
    assert selected["filename"] == "Example.One.mkv"
    assert "bingeGroup=test" in sessions[-1].urls[0][0]
    assert sessions[-1].urls[0][1]["allow_redirects"] is False

    print("✓ Exact response fingerprints are retained briefly in memory")

    ambiguous_registry = NuvioStreamRegistry()
    ambiguous_url = "https://media.invalid/shared"
    ambiguous_registry.remember(
        "series",
        "tt1234567:1:2",
        [{"url": ambiguous_url}],
    )
    ambiguous_registry.remember(
        "series",
        "tt1234567:1:3",
        [{"url": ambiguous_url}],
    )
    assert ambiguous_registry.resolve_recent(
        len(ambiguous_url),
        java_string_hash(ambiguous_url),
    ) is None

    print("✓ Ambiguous recent fingerprints fail closed")

    now = [100.0]
    telemetry = NuvioPlaybackTelemetry(
        registry=registry,
        clock=lambda: now[0],
    )
    telemetry.consume(
        "Debug: (StreamsRepo) Found 6 addons for stream "
        "type=movie id=tt1234567"
    )
    telemetry.consume(
        "Debug: (NativePlayerControls) attach requested "
        f"source=scheme=https length={len(selected_url)} "
        f"hash={java_string_hash(selected_url)} headers=0"
    )
    snapshot = telemetry.snapshot()
    assert snapshot["playing"] is False
    assert snapshot["selected"]["url"] == selected_url
    assert snapshot["selection_generation"] == 0

    telemetry.consume(
        "Debug: (NativePlayerControls) updateControls "
        "title=Example One pos=0 duration=7200"
    )
    assert telemetry.snapshot()["playing"] is False

    telemetry.consume(
        "Debug: (NativePlayerControls) updateControls "
        "title=Example One pos=1 duration=7200"
    )
    snapshot = telemetry.snapshot()
    assert snapshot["playing"] is True
    assert snapshot["selection_generation"] == 1

    quick_stop_now = [200.0]
    quick_stop = NuvioPlaybackTelemetry(
        registry=registry,
        clock=lambda: quick_stop_now[0],
    )
    quick_stop.consume(
        "Debug: (StreamsRepo) Found 6 addons for stream "
        "type=movie id=tt1234567"
    )
    quick_stop.consume(
        "Debug: (NativePlayerControls) attach requested "
        f"source=scheme=https length={len(selected_url)} "
        f"hash={java_string_hash(selected_url)} headers=0"
    )
    quick_stop.consume(
        "Debug: (NativePlayerControls) updateControls "
        "title=Example One pos=1 duration=7200"
    )
    quick_stop_now[0] += 1.0
    quick_stop.consume(
        "Debug: (NativePlayerControls) pre-navigation "
        "dispose started handle=99"
    )
    quick_stop.consume(
        "Debug: (NativePlayerControls) pre-navigation "
        "dispose completed handle=99"
    )

    # Nuvio can briefly reattach the same URL after Back. That must not
    # cancel the pending stop or publish a false next-title transition.
    quick_stop.consume(
        "Debug: (NativePlayerControls) attach requested "
        f"source=scheme=https length={len(selected_url)} "
        f"hash={java_string_hash(selected_url)} headers=0"
    )
    quick_stop.consume(
        "Debug: (NativePlayerControls) updateControls "
        "title=Example One pos=2 duration=7200"
    )
    stopping_quickly = quick_stop.snapshot()
    assert stopping_quickly["playing"] is False
    assert stopping_quickly["handover_pending"] is True
    assert stopping_quickly["stop_generation"] == 0
    assert stopping_quickly["selection_generation"] == 1

    quick_stop_now[0] += (
        quick_stop.HANDOVER_GRACE_SECONDS
        + 0.1
    )
    stopped_quickly = quick_stop.snapshot()
    assert stopped_quickly["playing"] is False
    assert stopped_quickly["selected"] is None
    assert stopped_quickly["stop_generation"] == 1

    print("✓ Same-stream Back reattachment remains a real pending stop")

    now[0] += telemetry.HANDOVER_GRACE_SECONDS + 0.1
    telemetry.consume(
        "Debug: (NativePlayerControls) pre-navigation "
        "dispose started handle=1"
    )
    stopping = telemetry.snapshot()
    assert stopping["playing"] is False
    assert stopping["handover_pending"] is True
    assert stopping["stop_generation"] == 0

    # The next episode can take longer than the basic stop grace to resolve.
    now[0] += 8.0
    next_url = "https://media.invalid/signed/next-episode"
    registry.remember(
        "series",
        "tt1234567:1:2",
        [{"url": next_url}],
    )
    telemetry.consume(
        "Debug: (StreamsRepo) Found 6 addons for stream "
        "type=series id=tt1234567:1:2"
    )
    now[0] += 20.0
    resolving = telemetry.snapshot()
    assert resolving["handover_pending"] is True
    assert resolving["stop_generation"] == 0
    telemetry.consume(
        "Debug: (NativePlayerControls) attach requested "
        f"source=scheme=https length={len(next_url)} "
        f"hash={java_string_hash(next_url)} headers=0"
    )
    telemetry.consume(
        "Debug: (NativePlayerControls) updateControls "
        "title=Example Two pos=1 duration=7200"
    )
    handover = telemetry.snapshot()
    assert handover["playing"] is True
    assert handover["handover_pending"] is False
    assert handover["selection_generation"] == 2
    assert handover["stop_generation"] == 0

    # Native Play Next Episode can omit both the StreamsRepo event and a
    # fresh updateControls line. The exact bridge fingerprint still proves
    # which new episode was attached and continues the active session.
    silent_next_url = "https://media.invalid/signed/silent-next"
    registry.remember(
        "series",
        "tt1234567:1:3",
        [{"url": silent_next_url}],
    )
    telemetry.consume(
        "Debug: (NativePlayerControls) attach requested "
        f"source=scheme=http length={len(silent_next_url)} "
        f"hash={java_string_hash(silent_next_url)} headers=0"
    )
    silent_handover = telemetry.snapshot()
    assert silent_handover["playing"] is True
    assert silent_handover["selection_generation"] == 3
    assert silent_handover["selected"]["content_id"] == (
        "tt1234567:1:3"
    )

    # A late completion event from the disposed first player must not
    # interrupt the newly attached episode.
    telemetry.consume(
        "Debug: (NativePlayerControls) pre-navigation "
        "dispose completed handle=1"
    )
    assert telemetry.snapshot()["playing"] is True
    assert telemetry.snapshot()["selection_generation"] == 3

    now[0] += telemetry.HANDOVER_GRACE_SECONDS + 0.1
    telemetry.consume(
        "Debug: (NativePlayerControls) pre-navigation "
        "dispose completed handle=2"
    )
    now[0] += telemetry.HANDOVER_GRACE_SECONDS + 0.1
    stopped = telemetry.snapshot()
    assert stopped["playing"] is False
    assert stopped["selected"] is None
    assert stopped["stop_generation"] == 1

    print("✓ Nuvio distinguishes next-episode handovers from real stops")

    try:
        bridge.fetch("../private.json")
    except TemplateUpdateError:
        pass
    else:
        raise AssertionError("Unsafe bridge path was accepted")

    print("✓ Unsafe proxy paths fail closed")

# AIOStreams re-signs a stream's outer playback token on every query,
# so Resume - which attaches using a URL cached from a much earlier
# query - can never be matched against a freshly refetched list by
# exact fingerprint alone. A stable torrent hash embedded in the URL
# survives the re-signing and bridges the gap.
old_url = debrid_url("old-signed-token", "abc123torrenthash")
new_url = debrid_url("freshly-resigned-token", "abc123torrenthash")

assert stable_source_id(old_url) == stable_source_id(new_url)
assert stable_source_id(old_url) == "torrent:abc123torrenthash"

different_url = debrid_url("some-token", "different-hash")
assert stable_source_id(different_url) != stable_source_id(old_url)

# A stream URL with no embedded torrent metadata (a direct addon URL,
# not one of AIOStreams' own debrid links) simply has no stable id -
# ordinary exact matching is the only option for those, unchanged.
assert (
    stable_source_id("https://example.invalid/direct/stream.mkv")
    is None
)

print(
    "✓ A stable source identity survives AIOStreams re-signing its "
    "outer token"
)

resume_now = [1000.0]
resume_registry = NuvioStreamRegistry(
    clock=lambda: resume_now[0]
)
resume_telemetry = NuvioPlaybackTelemetry(
    registry=resume_registry,
    clock=lambda: resume_now[0],
)

# The original session: AIOStreams offers old_url, Nuvio attaches to
# it and it resolves normally through the short-lived registry.
resume_registry.remember(
    "movie",
    "tt5551234",
    [{"url": old_url, "behaviorHints": {"filename": "Original.mkv"}}],
)
resume_telemetry.consume(
    "Debug: (NativePlayerControls) attach requested "
    f"source=scheme=http length={len(old_url)} "
    f"hash={java_string_hash(old_url)} headers=0"
)
assert resume_telemetry.snapshot()["selected"]["url"] == old_url

print("✓ The original session resolves normally through exact match")

# Time passes well beyond the short-lived registry's expiry, and the
# title is queried again - AIOStreams returns the same underlying
# torrent, but re-signed with a different outer token.
resume_now[0] += NuvioStreamRegistry.MAX_AGE_SECONDS + 60
resume_registry.remember(
    "movie",
    "tt5551234",
    [{"url": new_url, "behaviorHints": {"filename": "Resumed.mkv"}}],
)

# Resume attaches using the exact same fingerprint it cached from the
# original session - nothing in the short-lived registry matches it
# any more, but the stable identity does.
resume_telemetry.consume(
    "Debug: (StreamsRepo) Found 2 addons for stream "
    "type=movie id=tt5551234"
)
resume_telemetry.consume(
    "Debug: (NativePlayerControls) attach requested "
    f"source=scheme=http length={len(old_url)} "
    f"hash={java_string_hash(old_url)} headers=0"
)

resumed_selection = resume_telemetry.snapshot()["selected"]
assert resumed_selection is not None
assert resumed_selection["url"] == new_url
assert resumed_selection["content_type"] == "movie"
assert resumed_selection["content_id"] == "tt5551234"

print(
    "✓ Resume is matched to the current, playable URL via its "
    "stable source identity, long after the exact fingerprint expired"
)

print()
print("✓ Nuvio AIOStreams bridge test passed")
