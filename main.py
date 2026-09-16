from app.lifecycle import RuntimeStopSignal
from app.product_identity import migrate_legacy_sound_volume_tools
from app.runtime import OrionRuntime
from app.single_instance import (
    acquire_single_instance,
    release_single_instance,
)


def main():

    migrate_legacy_sound_volume_tools()
    mutex = acquire_single_instance()

    if mutex is None:

        print(
            "StreamGaffer is already running; "
            "second launch cancelled."
        )
        return

    stop_signal = RuntimeStopSignal()

    try:

        runtime = OrionRuntime(
            stop_requested=stop_signal.requested,
        )
        runtime.run()

    finally:

        stop_signal.close()
        release_single_instance(mutex)


if __name__ == "__main__":
    main()
