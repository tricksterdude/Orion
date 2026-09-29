from abc import ABC, abstractmethod


class ReceiverError(RuntimeError):
    pass


class ReceiverConfigurationError(ReceiverError):
    pass


class ReceiverUnavailableError(ReceiverError):
    pass


class ReceiverControlError(ReceiverError):
    pass


class ReceiverAdapter(ABC):

    adapter_id = "unknown"
    adapter_name = "Unknown receiver"

    @abstractmethod
    def status(self):

        raise NotImplementedError

    def set_power(self, enabled):

        raise ReceiverControlError(
            "This receiver adapter does not support power control."
        )

    def select_input(self, source):

        raise ReceiverControlError(
            "This receiver adapter does not support input control."
        )

    def set_muted(self, muted):

        raise ReceiverControlError(
            "This receiver adapter does not support mute control."
        )

    def set_volume(self, level_db):

        raise ReceiverControlError(
            "This receiver adapter does not support volume control."
        )
