import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.runtime import OrionRuntime
from app.lifecycle import (
    RuntimeStopSignal,
    arm_exit_safety_net,
    hard_exit,
    start_exit_watchdog,
)
from app.product_identity import (
    migrate_install_folder_user_data,
    migrate_legacy_sound_volume_tools,
    prepare_user_data_root,
)
from app.single_instance import acquire_single_instance


PROJECT_ROOT = Path(__file__).resolve().parent
USER_DATA_ROOT = prepare_user_data_root(PROJECT_ROOT)
LOG_DIRECTORY = USER_DATA_ROOT / "logs"
LOG_FILE = LOG_DIRECTORY / "orion.log"

class LogStream:

    encoding = "utf-8"
    errors = "replace"

    def __init__(self, logger, level):

        self.logger = logger
        self.level = level
        self._pending = ""

    def write(self, message):

        self._pending += message

        while "\n" in self._pending:

            line, self._pending = (
                self._pending.split(
                    "\n",
                    1,
                )
            )

            line = line.rstrip()

            if line:

                self.logger.log(
                    self.level,
                    line,
                )

        return len(message)

    def flush(self):

        line = self._pending.rstrip()

        if line:

            self.logger.log(
                self.level,
                line,
            )

        self._pending = ""

        for handler in self.logger.handlers:

            handler.flush()

    def isatty(self):

        return False

    def writable(self):

        return True


def configure_logging():

    LOG_DIRECTORY.mkdir(
        parents=True,
        exist_ok=True,
    )

    logger = logging.getLogger(
        "orion.background"
    )

    logger.setLevel(logging.INFO)
    logger.propagate = False

    if not logger.handlers:

        handler = RotatingFileHandler(
            LOG_FILE,
            maxBytes=5 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )

        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s | %(levelname)s | "
                "%(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )

        logger.addHandler(handler)

    sys.stdout = LogStream(
        logger,
        logging.INFO,
    )

    sys.stderr = LogStream(
        logger,
        logging.ERROR,
    )

    return logger


def main():

    os.chdir(USER_DATA_ROOT)
    migrate_install_folder_user_data(PROJECT_ROOT, USER_DATA_ROOT)

    if "--restart-wait" in sys.argv[1:]:
        from app.lifecycle import (
            launch_runtime,
            runtime_is_running,
            wait_then_reload_window,
        )

        wait_then_reload_window(runtime_is_running, launch_runtime)
        return

    logger = configure_logging()
    copied_helpers = migrate_legacy_sound_volume_tools()

    if copied_helpers:
        logger.info(
            "Copied SoundVolume helpers from the existing "
            "legacy Orion tools folder."
        )

    mutex = acquire_single_instance()

    if mutex is None:

        logger.info(
            "StreamGaffer is already running; "
            "second launch cancelled."
        )
        return

    logger.info(
        "StreamGaffer background runtime starting."
    )

    stop_signal = RuntimeStopSignal()

    try:

        def stop_requested():
            # The moment a stop is asked for, arm the outside force-end and
            # the thread dump, in case shutdown never finishes.
            requested = stop_signal.requested()

            if requested:
                arm_exit_safety_net(LOG_DIRECTORY)

            return requested

        runtime = OrionRuntime(
            stop_requested=stop_requested,
        )
        runtime.run()

    except Exception:

        logger.exception(
            "StreamGaffer stopped because of "
            "an unexpected error."
        )
        raise

    finally:

        logger.info(
            "StreamGaffer background runtime stopped."
        )

        stop_signal.close()

        # The single-instance lock is deliberately NOT released here. It
        # is let go when this process really ends, so a restart helper
        # waiting on it cannot start a replacement while this one is
        # still holding the ports. The watchdog makes sure it does end.
        arm_exit_safety_net(LOG_DIRECTORY)
        start_exit_watchdog(flush=sys.stderr.flush)

        # End the process here, now, instead of letting Python wind down.
        # Winding down flushes the log, and that waits for the log's lock; a
        # background thread frozen while holding it left the main thread
        # stuck there for ever on the test PC (9 October 2026, thread dump:
        # logging acquire <- flush <- background.py). The log is already
        # written line by line, so nothing is lost.
        hard_exit(1 if sys.exc_info()[0] is not None else 0)


if __name__ == "__main__":

    main()
