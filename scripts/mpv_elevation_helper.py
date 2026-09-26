import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.mpv_privilege_bridge import run_bridge_server


def main():

    parser = argparse.ArgumentParser()
    parser.add_argument("--parent-pid", type=int, required=True)
    args = parser.parse_args()

    run_bridge_server(parent_pid=args.parent_pid)


if __name__ == "__main__":
    main()
