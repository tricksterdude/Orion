from pathlib import Path
from tempfile import TemporaryDirectory

from app.mpv_helper_protection import (
    ensure_protected_copy,
    install_protected_copy,
    protected_copy_is_current,
    protected_helper_directory,
    protected_helper_path,
    resolve_helper_launch_path,
)


print("=" * 60)
print("MPV HELPER PROTECTION TEST")
print("=" * 60)
print()


directory = protected_helper_directory(program_files=r"C:\Program Files")
assert str(directory) == r"C:\Program Files\StreamGaffer\mpv-helper"

print(
    "✓ The protected directory lives under Program Files, not a "
    "per-user folder"
)

try:
    protected_helper_directory(program_files="")
    raised = False
except RuntimeError:
    raised = True

assert raised

print(
    "✓ With no ProgramFiles environment variable, this refuses to "
    "guess a path rather than silently defeating its own point"
)

path = protected_helper_path(
    "mpv_elevation_helper.exe",
    program_files=r"C:\Program Files",
)
assert str(path) == (
    r"C:\Program Files\StreamGaffer\mpv-helper\mpv_elevation_helper.exe"
)

print("✓ protected_helper_path() names the exact file inside that directory")

with TemporaryDirectory() as temp_directory:

    root = Path(temp_directory)
    source = root / "source" / "source.exe"
    source.parent.mkdir()
    source.write_bytes(b"version one")
    protected = root / "protected" / "helper.exe"

    assert protected_copy_is_current(source, protected) is False

    print("✓ No protected copy yet is correctly reported as not current")

    installed = install_protected_copy(source, protected)

    assert installed == protected
    assert protected.is_file()
    assert protected.read_bytes() == b"version one"

    print(
        "✓ install_protected_copy() creates the directory and copies "
        "the file"
    )

    assert protected_copy_is_current(source, protected) is True

    print(
        "✓ A freshly installed copy matches the source and is reported "
        "as current"
    )

    source.write_bytes(b"version two - a newer build")

    assert protected_copy_is_current(source, protected) is False

    print(
        "✓ A newer source build is correctly detected as stale against "
        "the old protected copy - an update will actually take effect"
    )

    temp_file = protected.parent / f"{protected.name}.updating"
    assert not temp_file.exists()

    print(
        "✓ install_protected_copy() leaves no leftover temp file "
        "behind after a normal install"
    )

with TemporaryDirectory() as temp_directory:

    root = Path(temp_directory)
    program_files = root / "Program Files"
    source = root / "per-user" / "helper.exe"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"build A")

    result = ensure_protected_copy(
        source, "helper.exe", program_files=str(program_files)
    )

    expected_path = (
        program_files / "StreamGaffer" / "mpv-helper" / "helper.exe"
    )
    assert result == expected_path
    assert expected_path.read_bytes() == b"build A"

    print(
        "✓ ensure_protected_copy() installs a fresh copy end to end "
        "under the resolved protected directory"
    )

    # Calling it again with the same source is a no-op - it must be safe
    # to call on every elevated helper startup.
    again = ensure_protected_copy(
        source, "helper.exe", program_files=str(program_files)
    )
    assert again == expected_path

    print(
        "✓ Calling it again with an unchanged source is a harmless "
        "no-op"
    )

    source.write_bytes(b"build B - newer")
    updated = ensure_protected_copy(
        source, "helper.exe", program_files=str(program_files)
    )
    assert updated == expected_path
    assert expected_path.read_bytes() == b"build B - newer"

    print("✓ A newer source build replaces the protected copy in place")

    # Once a current protected copy exists, it - not the per-user path -
    # is what gets launched.
    chosen = resolve_helper_launch_path(
        source, "helper.exe", program_files=str(program_files)
    )
    assert chosen == expected_path

    print(
        "✓ Once a protected copy is current, it is chosen over the "
        "per-user path - the per-user file is never elevated again"
    )

    source.write_bytes(b"build C - newer still, not yet installed")
    chosen_stale = resolve_helper_launch_path(
        source, "helper.exe", program_files=str(program_files)
    )
    assert chosen_stale == source

    print(
        "✓ If the protected copy ever falls behind the per-user build "
        "again, that one bootstrap elevation falls back to the "
        "per-user path - which is exactly what updates it"
    )

# The compiled helper is a folder (exe plus the runtime files it loads), so
# the protected copy has to be the whole folder or the protected exe would
# not start.
with TemporaryDirectory() as temp_directory:

    root = Path(temp_directory)
    program_files = root / "Program Files"
    source = root / "per-user" / "mpv_elevation_helper" / "helper.exe"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"exe A")
    (source.parent / "python3.dll").write_bytes(b"runtime A")
    (source.parent / "lib").mkdir()
    (source.parent / "lib" / "ssl.pyd").write_bytes(b"library A")

    protected_directory = (
        program_files / "StreamGaffer" / "mpv-helper"
    )
    result = ensure_protected_copy(
        source, "helper.exe", program_files=str(program_files)
    )

    assert result == protected_directory / "helper.exe"
    assert (protected_directory / "python3.dll").read_bytes() == b"runtime A"
    assert (protected_directory / "lib" / "ssl.pyd").read_bytes() == b"library A"
    assert not list(protected_directory.rglob("*.updating"))

    print(
        "✓ The protected copy includes every runtime file next to the "
        "helper, in subfolders too, and leaves no temp files"
    )

    # A changed runtime file alone makes the protected copy stale.
    (source.parent / "python3.dll").write_bytes(b"runtime B")
    assert protected_copy_is_current(source, protected_directory / "helper.exe") is False
    chosen = resolve_helper_launch_path(
        source, "helper.exe", program_files=str(program_files)
    )
    assert chosen == source
    ensure_protected_copy(
        source, "helper.exe", program_files=str(program_files)
    )
    assert (protected_directory / "python3.dll").read_bytes() == b"runtime B"

    print(
        "✓ A newer runtime file alone is noticed and refreshed, not just "
        "a newer exe"
    )

    # Running from the protected copy itself is always current: nothing to
    # copy over itself.
    assert protected_copy_is_current(
        protected_directory / "helper.exe", protected_directory / "helper.exe"
    ) is True

    # A protected copy missing a runtime file is not a complete copy.
    (protected_directory / "lib" / "ssl.pyd").unlink()
    assert protected_copy_is_current(source, protected_directory / "helper.exe") is False

    print(
        "✓ A protected copy with a runtime file missing is not treated as "
        "complete"
    )
print()
print("✓ Mpv helper protection test passed")
