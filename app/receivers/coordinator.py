import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from app.local_configuration import local_configuration
from app.receivers.base import (
    ReceiverConfigurationError,
    ReceiverControlError,
    ReceiverError,
)
from app.receivers.manager import ReceiverManager


class ReceiverCoordinator:

    CHECKPOINT_VERSION = 1
    OBSERVE = "observe"
    AUTOMATIC = "automatic"

    def __init__(
        self,
        configuration=None,
        manager=None,
        checkpoint_path="data/receiver_recovery.json",
        sleeper=None,
    ):

        self.configuration = configuration or local_configuration
        self.manager = manager or ReceiverManager(
            configuration=self.configuration
        )
        self.checkpoint_path = Path(checkpoint_path)
        self.sleeper = sleeper or time.sleep
        self._lock = threading.RLock()

    def _settings(self):

        try:

            audio = self.configuration.read("media").get(
                "audio",
                {},
            )

        except Exception:

            audio = {}

        return {
            "mode": str(
                audio.get("receiver_control") or self.OBSERVE
            ).strip(),
            "power": bool(
                audio.get("receiver_power_control", False)
            ),
            "input": bool(
                audio.get("receiver_input_control", False)
            ),
            "target_input": str(
                audio.get("receiver_input") or ""
            ).strip(),
            "unmute": bool(
                audio.get("receiver_unmute_control", False)
            ),
        }

    def status(self):

        settings = self._settings()

        return {
            **settings,
            "checkpoint_pending": self.checkpoint_path.is_file(),
        }

    def intended_state(self):

        settings = self._settings()

        try:
            adapter = self.manager.configured()
        except Exception:
            adapter = None

        if adapter is None:
            return None

        intended = {}

        if settings["mode"] == self.AUTOMATIC:
            if settings["power"]:
                intended["power"] = "on"
            if settings["input"]:
                intended["selected_input"] = settings["target_input"]
            if settings["unmute"]:
                intended["muted"] = False

        return intended

    def _write_checkpoint(self, status, targets):

        self.checkpoint_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )
        temporary = self.checkpoint_path.with_name(
            self.checkpoint_path.name + ".tmp"
        )
        document = {
            "version": self.CHECKPOINT_VERSION,
            "saved_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "adapter": status.adapter,
            "host": status.host,
            "previous": {
                "power": status.power,
                "selected_input": status.selected_input,
                "muted": status.muted,
            },
            "targets": targets,
        }

        try:

            temporary.write_text(
                json.dumps(document, indent=2) + "\n",
                encoding="utf-8",
            )
            os.replace(temporary, self.checkpoint_path)

        except OSError as error:

            temporary.unlink(missing_ok=True)

            raise ReceiverControlError(
                "StreamGaffer could not save the AVR recovery checkpoint."
            ) from error

    def _read_checkpoint(self):

        try:

            document = json.loads(
                self.checkpoint_path.read_text(
                    encoding="utf-8-sig"
                )
            )

        except (OSError, ValueError, UnicodeError) as error:

            raise ReceiverControlError(
                "The AVR recovery checkpoint is invalid."
            ) from error

        if (
            not isinstance(document, dict)
            or document.get("version") != self.CHECKPOINT_VERSION
            or not isinstance(document.get("previous"), dict)
            or not isinstance(document.get("targets"), dict)
        ):

            raise ReceiverControlError(
                "The AVR recovery checkpoint is invalid."
            )

        adapter_id, host = ReceiverManager.validate_configuration(
            document.get("adapter"),
            document.get("host"),
        )

        if adapter_id == "none":

            raise ReceiverControlError(
                "The AVR recovery checkpoint is invalid."
            )

        document["adapter"] = adapter_id
        document["host"] = host
        return document

    def _clear_checkpoint(self):

        try:

            self.checkpoint_path.unlink(missing_ok=True)
            return True

        except OSError:

            return False

    def _wait_for(self, adapter, predicate, attempts=12, delay=0.5):

        for _ in range(attempts):

            try:

                status = adapter.status()

                if predicate(status):

                    return status

            except ReceiverError:

                pass

            self.sleeper(delay)

        return None

    @staticmethod
    def _configuration_error(message):

        return {
            "status": "failed",
            "changed": False,
            "actions": [],
            "message": message,
        }

    def _prepared_checkpoint(self):

        checkpoint = self._read_checkpoint()
        adapter = self.manager.adapter(
            checkpoint["adapter"],
            checkpoint["host"],
        )
        current = adapter.status()
        targets = checkpoint["targets"]
        actions = []

        if "power" in targets:

            if current.power != targets["power"]:

                return None

            actions.append("power")

        if "selected_input" in targets:

            if (
                str(current.selected_input or "").upper()
                != str(targets["selected_input"]).upper()
            ):

                return None

            actions.append("input")

        if "muted" in targets:

            if current.muted is not targets["muted"]:

                return None

            actions.append("unmute")

        return {
            "status": "prepared",
            "changed": True,
            "actions": actions,
            "message": "The receiver is already prepared for playback.",
        }

    def begin(self, request=None):

        settings = self._settings()

        if settings["mode"] != self.AUTOMATIC:

            return {
                "status": "observe",
                "changed": False,
                "actions": [],
                "message": "Automatic AVR coordination is disabled.",
            }

        with self._lock:

            if self.checkpoint_path.exists():

                try:

                    prepared = self._prepared_checkpoint()

                except ReceiverError:

                    prepared = None

                if prepared is not None:

                    return prepared

                return self._configuration_error(
                    "A previous AVR recovery checkpoint is pending."
                )

            try:

                adapter = self.manager.configured()

                if adapter is None:

                    return self._configuration_error(
                        "Configure a receiver before enabling automatic AVR coordination."
                    )

                current = adapter.status()

                if not current.capabilities.control:

                    return self._configuration_error(
                        "The configured receiver supports monitoring but not control."
                    )

                required_capabilities = (
                    (
                        settings["power"],
                        current.capabilities.power,
                        "power",
                    ),
                    (
                        settings["input"],
                        current.capabilities.selected_input,
                        "input",
                    ),
                    (
                        settings["unmute"],
                        current.capabilities.mute,
                        "mute",
                    ),
                )

                for enabled, supported, name in required_capabilities:

                    if enabled and not supported:

                        return self._configuration_error(
                            f"The configured receiver does not support {name} control."
                        )

                targets = {}

                if settings["power"] and current.power != "on":

                    if current.power != "standby":

                        return self._configuration_error(
                            "StreamGaffer could not confirm the receiver's current power state."
                        )

                    targets["power"] = "on"

                if settings["input"]:

                    target_input = ReceiverManager.validate_input(
                        current.adapter,
                        settings["target_input"],
                    )

                    if current.selected_input is None:

                        return self._configuration_error(
                            "StreamGaffer could not save the receiver's current input safely."
                        )

                    if current.selected_input.upper() != target_input:

                        targets["selected_input"] = target_input

                if settings["unmute"] and current.muted is True:

                    targets["muted"] = False

                if not targets:

                    return {
                        "status": "current",
                        "changed": False,
                        "actions": [],
                        "message": "The receiver is already prepared for playback.",
                    }

                self._write_checkpoint(current, targets)
                actions = []

                if "power" in targets:

                    adapter.set_power(True)
                    verified = self._wait_for(
                        adapter,
                        lambda result: result.power == "on",
                        attempts=20,
                    )

                    if verified is None:

                        raise ReceiverControlError(
                            "The receiver did not confirm that it powered on."
                        )

                    actions.append("power")

                if "selected_input" in targets:

                    adapter.select_input(targets["selected_input"])
                    verified = self._wait_for(
                        adapter,
                        lambda result: (
                            str(result.selected_input or "").upper()
                            == targets["selected_input"]
                        ),
                    )

                    if verified is None:

                        raise ReceiverControlError(
                            "The receiver did not confirm the requested input."
                        )

                    actions.append("input")

                if "muted" in targets:

                    adapter.set_muted(False)
                    verified = self._wait_for(
                        adapter,
                        lambda result: result.muted is False,
                    )

                    if verified is None:

                        raise ReceiverControlError(
                            "The receiver did not confirm that mute was disabled."
                        )

                    actions.append("unmute")

                return {
                    "status": "prepared",
                    "changed": True,
                    "actions": actions,
                    "message": "StreamGaffer prepared the receiver for this playback session.",
                }

            except (
                ReceiverConfigurationError,
                ReceiverControlError,
                ReceiverError,
            ) as error:

                restored = self.restore()

                return {
                    "status": "failed",
                    "changed": False,
                    "actions": [],
                    "restored": restored,
                    "message": str(error),
                }

    def restore(self):

        with self._lock:

            if not self.checkpoint_path.exists():

                return True

            try:

                checkpoint = self._read_checkpoint()
                adapter = self.manager.adapter(
                    checkpoint["adapter"],
                    checkpoint["host"],
                )
                current = adapter.status()
                previous = checkpoint["previous"]
                targets = checkpoint["targets"]

                if (
                    "selected_input" in targets
                    and str(current.selected_input or "").upper()
                    == str(targets["selected_input"]).upper()
                ):

                    old_input = str(
                        previous.get("selected_input") or ""
                    ).strip()
                    adapter.select_input(old_input)
                    current = self._wait_for(
                        adapter,
                        lambda result: (
                            str(result.selected_input or "").upper()
                            == old_input.upper()
                        ),
                    )

                    if current is None:

                        return False

                if (
                    "muted" in targets
                    and current.muted is targets["muted"]
                ):

                    old_muted = previous.get("muted")

                    if not isinstance(old_muted, bool):

                        return False

                    adapter.set_muted(old_muted)
                    current = self._wait_for(
                        adapter,
                        lambda result: result.muted is old_muted,
                    )

                    if current is None:

                        return False

                return self._clear_checkpoint()

            except (
                ReceiverConfigurationError,
                ReceiverControlError,
                ReceiverError,
                TypeError,
                ValueError,
            ):

                return False

    def heal_active_target(self, expected):

        settings = self._settings()

        if (
            settings["mode"] != self.AUTOMATIC
            or not isinstance(expected, dict)
            or not self.checkpoint_path.exists()
        ):

            return {
                "status": "unsupported",
                "attempted": False,
                "message": (
                    "AVR correction was skipped because automatic control and "
                    "its checkpoint were not verified."
                ),
            }

        with self._lock:

            try:

                checkpoint = self._read_checkpoint()
                adapter = self.manager.configured()

                if (
                    adapter is None
                    or getattr(adapter, "adapter_id", None)
                    != checkpoint["adapter"]
                    or getattr(adapter, "host", None)
                    != checkpoint["host"]
                ):

                    return {
                        "status": "unsupported",
                        "attempted": False,
                        "message": (
                            "AVR correction was skipped because the configured "
                            "receiver no longer matches the checkpoint."
                        ),
                    }

                current = adapter.status()

                if not current.capabilities.control:

                    return {
                        "status": "unsupported",
                        "attempted": False,
                        "message": (
                            "AVR correction was skipped because this receiver is "
                            "not verified for control."
                        ),
                    }

                targets = checkpoint["targets"]
                previous = checkpoint["previous"]
                corrections = []

                checks = (
                    (
                        "power",
                        current.power,
                        current.capabilities.power,
                    ),
                    (
                        "selected_input",
                        current.selected_input,
                        current.capabilities.selected_input,
                    ),
                    (
                        "muted",
                        current.muted,
                        current.capabilities.mute,
                    ),
                )

                for key, observed, supported in checks:

                    if key not in expected:
                        continue

                    target = expected[key]
                    matches = (
                        self._normalised_receiver_value(key, observed)
                        == self._normalised_receiver_value(key, target)
                    )

                    if matches:
                        continue

                    if (
                        not supported
                        or key not in targets
                        or self._normalised_receiver_value(
                            key,
                            targets[key],
                        )
                        != self._normalised_receiver_value(key, target)
                    ):

                        return {
                            "status": "unsupported",
                            "attempted": False,
                            "message": (
                                "AVR correction was skipped because the mismatched "
                                "control was not checkpointed and allowed."
                            ),
                        }

                    if (
                        self._normalised_receiver_value(key, observed)
                        != self._normalised_receiver_value(
                            key,
                            previous.get(key),
                        )
                    ):

                        return {
                            "status": "manual",
                            "attempted": False,
                            "message": (
                                "The receiver change appears manual and was preserved."
                            ),
                        }

                    corrections.append((key, target))

                if not corrections:

                    return {
                        "status": "current",
                        "attempted": False,
                        "message": "The verified AVR target already matches.",
                    }

                attempted = False

                for key, target in corrections:

                    attempted = True

                    if key == "power":

                        if target != "on" or current.power != "standby":
                            raise ReceiverControlError(
                                "The receiver power correction was not safe."
                            )

                        adapter.set_power(True)
                        current = self._wait_for(
                            adapter,
                            lambda result: result.power == "on",
                            attempts=20,
                        )

                    elif key == "selected_input":

                        target = ReceiverManager.validate_input(
                            current.adapter,
                            target,
                        )
                        adapter.select_input(target)
                        current = self._wait_for(
                            adapter,
                            lambda result: (
                                str(result.selected_input or "").upper()
                                == target
                            ),
                        )

                    else:

                        if target is not False or current.muted is not True:
                            raise ReceiverControlError(
                                "The receiver mute correction was not safe."
                            )

                        adapter.set_muted(False)
                        current = self._wait_for(
                            adapter,
                            lambda result: result.muted is False,
                        )

                    if current is None:
                        raise ReceiverControlError(
                            "The receiver did not confirm the bounded correction."
                        )

                return {
                    "status": "corrected",
                    "attempted": attempted,
                    "message": (
                        "StreamGaffer restored the verified active-session AVR target."
                    ),
                }

            except (
                ReceiverConfigurationError,
                ReceiverControlError,
                ReceiverError,
                TypeError,
                ValueError,
            ):

                return {
                    "status": "failed",
                    "attempted": locals().get("attempted", False),
                    "message": (
                        "AVR correction stopped safely because its state could "
                        "not be verified."
                    ),
                }

    @staticmethod
    def _normalised_receiver_value(key, value):

        if key == "muted":
            return value if isinstance(value, bool) else None

        return str(value or "").strip().casefold()

    def recover_pending(self):

        if not self.checkpoint_path.exists():

            return {
                "status": "none",
                "message": None,
            }

        if self.restore():

            return {
                "status": "restored",
                "message": (
                    "StreamGaffer resolved the receiver checkpoint from an interrupted session."
                ),
            }

        return {
            "status": "failed",
            "message": (
                "StreamGaffer could not restore the saved receiver state. Automatic AVR "
                "coordination is disabled until this is resolved."
            ),
        }

    def has_pending_recovery(self):

        return self.checkpoint_path.exists()
