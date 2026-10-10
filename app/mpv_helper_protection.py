import hashlib
import os
import shutil
from pathlib import Path


# The elevated mpv-detection helper (app/mpv_privilege_bridge.py,
# scripts/mpv_elevation_helper.py) ships next to the rest of a packaged,
# per-user StreamGaffer install - a folder any ordinary, non-elevated
# program running as the same Windows user can write into. Something else
# on the machine could plant a look-alike file there, and the next time
# StreamGaffer triggers its "Allow this app to make changes?" prompt,
# Windows would elevate whatever is actually sitting at that path - with
# no way for the person clicking Yes to tell a substitute from the real
# thing. See docs/mpv-helper-protected-install.md for the full writeup
# (findings from Gemini/Codex/Cursor, Richard's decision, the chosen
# design) - this module is that design's core piece: once the helper has
# been elevated once, it copies itself into a directory ordinary processes
# cannot write to, and every later elevation uses only that copy.
#
# Not yet code-signed - StreamGaffer has no code-signing certificate yet
# (see docs/standout-roadmap.md, "signing deferred"). Freshness here is
# checked by content hash, not a real signature. Once a certificate
# exists, protected_copy_is_current() below is the one place that needs a
# real WinVerifyTrust-style check added - everything else in this module
# stays the same.

PROTECTED_DIRECTORY_NAME = "StreamGaffer"
PROTECTED_HELPER_SUBDIRECTORY = "mpv-helper"


def protected_helper_directory(program_files=None):
    """Where the protected copy of the helper lives.

    An ordinary (non-elevated) Windows user can create files inside their
    own per-user install folder, but not under Program Files - that
    directory's default ACL already gives standard users read/execute
    only. Takes an explicit override for tests; real callers rely on the
    %ProgramFiles% environment variable Windows always sets.
    """

    base = (
        program_files
        if program_files is not None
        else os.environ.get("ProgramFiles")
    )

    if not base:
        # No sane fallback - if this isn't set, something is badly wrong
        # with the Windows environment, and guessing a path here would
        # silently defeat the entire point of this module.
        raise RuntimeError(
            "The ProgramFiles environment variable is not set - cannot "
            "determine a protected install location."
        )

    return (
        Path(base)
        / PROTECTED_DIRECTORY_NAME
        / PROTECTED_HELPER_SUBDIRECTORY
    )


def protected_helper_path(helper_name, program_files=None):

    return protected_helper_directory(program_files) / helper_name


def _file_hash(path):

    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def _tree_files(root):
    """Every file under a helper folder, as paths relative to it.

    The compiled helper is not a single file: it is an .exe plus the
    Python runtime and library files it loads, all in one folder. The
    protected copy has to be that whole folder, not just the .exe, or the
    protected .exe would not start."""

    root = Path(root)

    return sorted(
        path.relative_to(root)
        for path in root.rglob("*")
        if path.is_file() and path.suffix != ".updating"
    )


def protected_copy_is_current(source_path, protected_path):
    """Whether the protected copy exists and matches the current build.

    A simple content-hash comparison of every file in the helper's folder,
    not a cryptographic guarantee of anything on its own (see the module
    docstring) - its job here is only to detect "a newer packaged build
    shipped, the protected copy is stale" so updates actually take effect,
    not to detect tampering. Tampering protection comes from the
    destination directory's own ACL (ordinary processes can't write there
    at all), not from this check.
    """

    source_path = Path(source_path)
    protected_path = Path(protected_path)

    if not protected_path.is_file() or not source_path.is_file():
        return False

    source_root = source_path.parent
    protected_root = protected_path.parent

    try:
        if source_root.resolve() == protected_root.resolve():
            return True
    except OSError:
        pass

    for relative in _tree_files(source_root):
        counterpart = (
            protected_path
            if relative == Path(source_path.name)
            else protected_root / relative
        )
        source_hash = _file_hash(source_root / relative)
        protected_hash = _file_hash(counterpart)

        if source_hash is None or source_hash != protected_hash:
            return False

    return True


def install_protected_copy(source_path, protected_path):
    """Copies the already-elevated helper into its protected location.

    Must only be called from a process that is already running elevated -
    an ordinary process cannot create files under Program Files, which is
    exactly the property this whole module relies on. Creates the
    destination directory if needed (inherits Program Files' own
    protection - a directory created under it does not need its own
    explicit ACL to already be unwritable by standard users).

    Copies the helper's whole folder, the .exe last, so the .exe being
    present means the copy is complete.
    """

    source_path = Path(source_path)
    protected_path = Path(protected_path)
    source_root = source_path.parent
    protected_root = protected_path.parent
    protected_root.mkdir(parents=True, exist_ok=True)

    # (relative source path, destination) for every file, exe last.
    pairs = [
        (relative, protected_root / relative)
        for relative in _tree_files(source_root)
        if relative != Path(source_path.name)
    ] + [(Path(source_path.name), protected_path)]

    for relative, destination in pairs:
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = destination.with_name(
            f"{destination.name}.updating"
        )
        shutil.copy2(source_root / relative, temporary_path)
        # Rename rather than copy directly onto the live path, so a helper
        # launched mid-update never sees a half-written file.
        temporary_path.replace(destination)

    return protected_path

def ensure_protected_copy(source_path, helper_name, program_files=None):
    """Installs or refreshes the protected copy if this one is stale.

    Safe to call on every elevated helper startup - a no-op once the
    protected copy already matches the current source. Returns the
    protected path on success, or None if installing failed (the helper
    keeps serving from wherever it was actually launched either way; a
    failed install here must never stop the helper from doing its job).
    """

    protected_path = protected_helper_path(helper_name, program_files)

    if protected_copy_is_current(source_path, protected_path):
        return protected_path

    try:
        return install_protected_copy(source_path, protected_path)
    except OSError:
        return None


def protected_copy_exists(helper_name, program_files=None):
    """Whether setup has ever completed, regardless of freshness.

    Used to decide whether the background mpv-detection path may launch
    the elevated helper silently (see ElevatedMpvBridge in
    app/mpv_privilege_bridge.py): the very first elevation - the only one
    that ever runs the per-user-folder file - must happen through an
    explicit, explained user action (the Setup toggle), never a surprise
    UAC prompt firing mid-film. Once that first elevation has installed
    a protected copy, this is enough to let the normal automatic
    background path take over, even if that particular copy is briefly
    stale (resolve_helper_launch_path() handles refreshing it).
    """

    try:
        return protected_helper_path(
            helper_name, program_files
        ).is_file()
    except RuntimeError:
        return False


def resolve_helper_launch_path(
    per_user_path,
    helper_name,
    program_files=None,
):
    """Which path launch_elevated_helper() should actually elevate.

    Prefers an already-installed, up-to-date protected copy. Falls back
    to the per-user path when no current protected copy exists: the first
    elevation after install or an update (that elevation also installs the
    protected copy, via ensure_protected_copy() above), and also whenever
    the per-user files differ from the protected copy for any reason. A
    hash cannot tell a newer build from a tampered file, so this does not
    close the substitution window completely; only signing the helper
    would (see the module docstring).
    """

    protected_path = protected_helper_path(helper_name, program_files)

    if protected_copy_is_current(per_user_path, protected_path):
        return protected_path

    return Path(per_user_path)
