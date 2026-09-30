import os
import subprocess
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
original_runs = ffprobe_cli._runs
original_run = ffprobe_cli.subprocess.run

# Placeholder files cannot execute, so stand in for a healthy FFprobe.
ffprobe_cli._runs = lambda path: True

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

        winget_link.unlink()
        ffprobe_cli.shutil.which = (
            lambda *args, **kwargs: str(system_executable)
        )

        assert (
            ffprobe_cli.ffprobe_executable()
            == str(system_executable.resolve())
        )

        print("✓ A cached FFprobe that disappears is looked up again")

        ffprobe_cli.ffprobe_executable.cache_clear()
        system_executable.unlink()
        ffprobe_cli.shutil.which = (
            lambda *args, **kwargs: None
        )

        original_candidates = ffprobe_cli._candidate_paths
        ffprobe_cli._candidate_paths = lambda: iter(())

        assert ffprobe_cli.ffprobe_executable() == "ffprobe"

        system_executable.touch()
        ffprobe_cli.shutil.which = (
            lambda *args, **kwargs: str(system_executable)
        )

        assert (
            ffprobe_cli.ffprobe_executable()
            == str(system_executable.resolve())
        )

        ffprobe_cli._candidate_paths = original_candidates

        print("✓ An FFprobe installed later is picked up without a restart")

        broken = root / "broken" / "ffprobe.exe"
        broken.parent.mkdir()
        broken.touch()
        working = root / "working" / "ffprobe.exe"
        working.parent.mkdir()
        working.touch()
        os.environ["ORION_FFPROBE"] = str(broken)
        ffprobe_cli.shutil.which = (
            lambda *args, **kwargs: str(working)
        )
        ffprobe_cli._runs = (
            lambda path: Path(path).resolve() != broken.resolve()
        )
        ffprobe_cli.ffprobe_executable.cache_clear()

        assert (
            ffprobe_cli.ffprobe_executable()
            == str(working.resolve())
        )

        print("✓ A copy that exists but will not run is skipped")

        ffprobe_cli._runs = lambda path: False
        ffprobe_cli.ffprobe_executable.cache_clear()

        assert (
            ffprobe_cli.ffprobe_executable()
            == str(broken.resolve())
        )

        ffprobe_cli._runs = lambda path: True

        assert (
            ffprobe_cli.ffprobe_executable()
            == str(broken.resolve())
        )

        print("✓ An unverified copy is reported but not remembered")

        del os.environ["ORION_FFPROBE"]

        ffprobe_cli._runs = original_runs

        class Finished:

            def __init__(self, returncode):

                self.returncode = returncode

        def fake_run(outcome):

            def run(*args, **kwargs):

                if isinstance(outcome, BaseException):

                    raise outcome

                return Finished(outcome)

            return run

        ffprobe_cli.subprocess.run = fake_run(0)
        assert ffprobe_cli._runs("ffprobe")
        ffprobe_cli.subprocess.run = fake_run(1)
        assert not ffprobe_cli._runs("ffprobe")
        ffprobe_cli.subprocess.run = fake_run(OSError("stub"))
        assert not ffprobe_cli._runs("ffprobe")
        ffprobe_cli.subprocess.run = fake_run(
            subprocess.TimeoutExpired("ffprobe", 5)
        )
        assert ffprobe_cli._runs("ffprobe")

        print("✓ Only a failed or unlaunchable copy counts as broken")

finally:

    ffprobe_cli._runs = original_runs
    ffprobe_cli.subprocess.run = original_run
    os.environ.clear()
    os.environ.update(original_environment)
    sys.argv[:] = original_argv
    ffprobe_cli.shutil.which = original_which
    ffprobe_cli.ffprobe_executable.cache_clear()

print()
print("✓ FFprobe CLI test passed")
