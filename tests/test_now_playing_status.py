from app.now_playing_status import NowPlayingStatus


print("=" * 60)
print("NOW PLAYING STATUS TEST")
print("=" * 60)
print()


status = NowPlayingStatus()

assert status.get() is None

print("✓ Nothing playing reports None, not an empty title")

status.set("The Matrix")

assert status.get() == {"title": "The Matrix"}

print("✓ Setting a title reports it back")

status.set("  ")

assert status.get() is None

print("✓ A blank title is treated the same as no title")

status.set("Inception")
status.clear()

assert status.get() is None

print("✓ Clearing removes the title again")

status.set(None)

assert status.get() is None

print("✓ Setting None is a no-op, not an error")

print()
print("✓ Now playing status test passed")
