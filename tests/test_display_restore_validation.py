from app.display.restore import DisplayRestore

print("=" * 60)
print("DISPLAY RESTORE VALIDATION TEST")
print("=" * 60)
print()

restore = DisplayRestore(desktop_refresh=120)
assert restore.desktop_refresh == 120
print("✓ Accepts an integer desktop refresh rate")

# Real Windows desktops can legitimately sit at fractional
# NTSC-derived rates (23.976 / 29.97 / 59.94 Hz), and
# SetupProfileManager already saves these as floats.
restore = DisplayRestore(desktop_refresh=23.976)
assert restore.desktop_refresh == 23.976
print("✓ Accepts a fractional cinema desktop refresh rate")

restore = DisplayRestore(desktop_refresh=None)
assert restore.desktop_refresh is None
print("✓ Accepts no desktop refresh rate")

for bad_value in (0, -1, -23.976, True, False, "60"):

    try:

        DisplayRestore(desktop_refresh=bad_value)

    except ValueError:

        pass

    else:

        raise AssertionError(
            f"Expected ValueError for desktop_refresh={bad_value!r}"
        )

print("✓ Rejects zero, negative, boolean, and non-numeric values")

print()
print("=" * 60)
print("ALL DISPLAY RESTORE VALIDATION TESTS PASSED")
print("=" * 60)
