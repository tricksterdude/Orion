import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.api.aiostreams_templates import TemplateUpdateError
from app.nuvio_bridge import (
    NuvioAIOStreamsBridge,
    NuvioPlaybackTelemetry,
    NuvioStreamRegistry,
    java_string_hash,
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

    manifest = bridge.fetch("manifest.json")
    manifest_document = json.loads(manifest.body)
    assert manifest.status_code == 200
    assert manifest_document["id"].endswith(".orion.nuvio")
    assert manifest_document["name"].endswith(" via Orion")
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

print()
print("✓ Nuvio AIOStreams bridge test passed")
