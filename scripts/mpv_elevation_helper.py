import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.lifecycle import current_executable_path
from app.mpv_helper_protection import ensure_protected_copy
from app.mpv_privilege_bridge import (
    BridgeServerError,
    HELPER_EXECUTABLE_NAME,
    run_bridge_server,
)
from app.product_identity import running_packaged_install


def main():

    parser = argparse.ArgumentParser()
    parser.add_argument("--parent-pid", type=int, required=True)
    parser.add_argument("--parent-created", type=int, default=None)
    args = parser.parse_args()

    # This process is already running elevated (StreamGaffer only ever
    # launches it via a UAC prompt) - the one moment it can write into a
    # directory ordinary processes can't. See
    # app/mpv_helper_protection.py for why this matters. Dev/source runs
    # (this script invoked directly via python.exe) have no packaged exe
    # to protect, so this only does anything for a real packaged build.
    # Must never block serving the bridge even if it fails.
    if running_packaged_install():
        try:
            # Not sys.executable: in a compiled build that is not always
            # the helper's own exe, and the copy is made from whatever
            # folder this path sits in.
            ensure_protected_copy(
                current_executable_path(), HELPER_EXECUTABLE_NAME
            )
        except Exception:
            pass

    try:
        run_bridge_server(
            parent_pid=args.parent_pid,
            parent_creation_time=args.parent_created,
        )
    except BridgeServerError as error:
        # Fail closed: an elevated helper that can't serve safely (parent
        # gone, pipe name taken by someone else, ...) exits rather than
        # lingering.
        print(f"mpv elevation helper exiting: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
