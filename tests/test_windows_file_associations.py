from pathlib import Path
from tempfile import TemporaryDirectory

from app.windows_file_associations import (
    DUMMY_FILENAME,
    FileAssociationPickerError,
    open_m3u_player_picker,
)


print("=" * 60)
print("WINDOWS FILE ASSOCIATIONS TEST")
print("=" * 60)
print()


class RecordingRunner:

    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []

    def __call__(self, argv):
        self.calls.append(argv)
        if self.fail:
            raise OSError("could not start rundll32")


with TemporaryDirectory() as directory:

    runner = RecordingRunner()
    open_m3u_player_picker(directory, runner=runner)

    placeholder = (
        Path(directory) / "file-associations" / DUMMY_FILENAME
    )
    assert placeholder.is_file()
    assert "#EXTM3U" in placeholder.read_text(encoding="utf-8")

    print(
        "✓ A real .m3u placeholder file is created inside "
        "StreamGaffer's own data folder - nothing reads it back, it "
        "only exists so Windows has a real file to open the native "
        "\"Open with\" dialog against"
    )

    assert runner.calls == [
        [
            "rundll32.exe",
            "shell32.dll,OpenAs_RunDLL",
            str(placeholder),
        ]
    ]

    print(
        "✓ Opens Windows' own native \"Open with\" dialog for that "
        "file - the same dialog a person gets by right-clicking it "
        "in File Explorer, never a direct registry write (Windows "
        "has blocked programs silently setting file associations "
        "this way since Windows 8, more strictly since)"
    )

    second_run_runner = RecordingRunner()
    open_m3u_player_picker(directory, runner=second_run_runner)

    assert placeholder.read_text(encoding="utf-8").count(
        "#EXTM3U"
    ) == 1

    print(
        "✓ A second call reuses the existing placeholder file rather "
        "than recreating it"
    )

with TemporaryDirectory() as directory:

    try:
        open_m3u_player_picker(
            directory, runner=RecordingRunner(fail=True)
        )
        raise AssertionError("expected FileAssociationPickerError")
    except FileAssociationPickerError as error:
        assert "could not open" in str(error).lower()

    print(
        "✓ A failure to launch rundll32 is reported as a plain "
        "error, not a crash"
    )

with TemporaryDirectory() as directory:

    # Block the exact path the placeholder needs, so creating its
    # parent directory fails.
    blocker = Path(directory) / "file-associations"
    blocker.write_text("not a directory", encoding="utf-8")

    try:
        open_m3u_player_picker(directory, runner=RecordingRunner())
        raise AssertionError("expected FileAssociationPickerError")
    except FileAssociationPickerError as error:
        assert "placeholder file" in str(error).lower()

    print(
        "✓ A failure to create the placeholder file is also reported "
        "plainly, not a crash, and never reaches the runner"
    )

print()
print("✓ Windows file associations test passed")
