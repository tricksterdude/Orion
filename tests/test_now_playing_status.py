from app.now_playing_status import NowPlayingStatus


print("=" * 60)
print("NOW PLAYING STATUS TEST")
print("=" * 60)
print()


status = NowPlayingStatus()

assert status.get() is None

print("✓ Nothing playing reports None, not an empty title")

status.set("The Matrix")

assert status.get() == {
    "title": "The Matrix",
    "resolution": None,
    "hdr": None,
    "audio_format": None,
}

print(
    "✓ Setting just a title reports it back, with the format badges "
    "null rather than absent"
)

status.set(
    "Inception",
    resolution="3840x2160",
    dynamic_range="Dolby Vision",
    immersive_audio="Dolby Atmos",
)

assert status.get() == {
    "title": "Inception",
    "resolution": "3840x2160",
    "hdr": "Dolby Vision",
    "audio_format": "Dolby Atmos",
}

print("✓ Setting the full format detail reports all of it back")

status.set("  ")

assert status.get() is None

print("✓ A blank title is treated the same as no title")

status.set("Inception", resolution="3840x2160")
status.clear()

assert status.get() is None

print("✓ Clearing removes the title and every format badge")

status.set(None)

assert status.get() is None

print("✓ Setting None is a no-op, not an error")

print()
print("✓ Now playing status test passed")
