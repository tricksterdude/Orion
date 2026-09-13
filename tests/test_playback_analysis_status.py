from app.playback.analysis_status import PlaybackAnalysisStatus


print("=" * 60)
print("PLAYBACK ANALYSIS STATUS TEST")
print("=" * 60)
print()

status = PlaybackAnalysisStatus()
assert status.get()["state"] == "idle"

status.analysing("Nuvio")
assert status.get()["state"] == "analysing"

status.failed("Nuvio")
failure = status.get()
assert failure["state"] == "failed"
assert failure["player"] == "Nuvio"
assert "display and audio were left unchanged" in failure["summary"]

failure["summary"] = "changed outside the store"
assert "changed outside the store" not in status.get()["summary"]

status.succeeded("Nuvio")
assert status.get()["state"] == "ready"

print("✓ Playback analysis failures are safe and visible")
