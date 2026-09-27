import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.mpv_privilege_bridge import BridgeServerError, run_bridge_server


def main():

    parser = argparse.ArgumentParser()
    parser.add_argument("--parent-pid", type=int, required=True)
    parser.add_argument("--parent-created", type=int, default=None)
    args = parser.parse_args()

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
