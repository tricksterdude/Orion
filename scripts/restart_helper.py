import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.lifecycle import (
    launch_runtime,
    runtime_is_running,
    wait_then_reload_window,
)


def main():
    wait_then_reload_window(runtime_is_running, launch_runtime)


if __name__ == "__main__":
    main()
