import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from app import ffprobe_cli


print("=" * 60)
print("FFPROBE CLI TEST")
print("=" * 60)
print()


original_environment = os.environ.copy()
original_which = ffprobe_cli.shutil.which
original_argv = list(sys.argv)

try:

    with TemporaryDirectory() as temporary_directory:

        root = Path(temporary_directory)
        packaged_executable = root / "installed" / "background.exe"
        packaged_executable.parent.mkdir(parents=True)
        packaged_executable.touch()
        bundled_executable = (
            packaged_executable.parent
            / "ffprobe"
            / "ffprobe.exe"
        )
        bundled_executable.parent.mkdir()
        bundled_executable.touch()
        system_executable = root / "system" / "ffprobe.exe"
        system_executable.parent.mkdir()
        system_executable.touch()

        sys.argv[0] = str(packaged_executable)
        ffprobe_cli.shutil.which = (
            lambda *args, **kwargs: str(system_executable)
        )
        ffprobe_cli.ffprobe_executable.cache_clear()

        assert (
            ffprobe_cli.ffprobe_executable()
            == str(bundled_executable.resolve())
        )
        assert not ffprobe_cli.bundled_ffprobe_missing()

        print("✓ Packaged FFprobe is preferred before PATH")

        configured_executable = root / "configured-ffprobe.exe"
        configured_executable.touch()
        os.environ["ORION_FFPROBE"] = str(configured_executable)
        ffprobe_cli.ffprobe_executable.cache_clear()

        assert (
            ffprobe_cli.ffprobe_executable()
            == str(configured_executable.resolve())
        )
        assert not ffprobe_cli.bundled_ffprobe_missing()

        print("✓ Explicit FFprobe override wins over the bundle")

        del os.environ["ORION_FFPROBE"]
        bundled_executable.unlink()
        ffprobe_cli.ffprobe_executable.cache_clear()

        assert ffprobe_cli.bundled_ffprobe_missing()
        assert (
            ffprobe_cli.ffprobe_executable()
            == str(system_executable.resolve())
        )

        print("✓ Missing packaged bundle still falls back to PATH")

        sys.argv[0] = str(root / "source" / "background.py")
        ffprobe_cli.shutil.which = (
            lambda *args, **kwargs: None
        )
        local_app_data = root / "LocalAppData"
        winget_link = (
            local_app_data
            / "Microsoft"
            / "WinGet"
            / "Links"
            / "ffprobe.exe"
        )
        winget_link.parent.mkdir(parents=True)
        winget_link.touch()
        os.environ["LOCALAPPDATA"] = str(local_app_data)
        ffprobe_cli.ffprobe_executable.cache_clear()

        assert not ffprobe_cli.bundled_ffprobe_missing()
        assert (
            ffprobe_cli.ffprobe_executable()
            == str(winget_link.resolve())
        )

        print("✓ Source install works without a bundled copy")

finally:

    os.environ.clear()
    os.environ.update(original_environment)
    sys.argv[:] = original_argv
    ffprobe_cli.shutil.which = original_which
    ffprobe_cli.ffprobe_executable.cache_clear()

print()
print("✓ FFprobe CLI test passed")
