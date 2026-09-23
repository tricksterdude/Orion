from abc import ABC, abstractmethod


class TelevisionError(RuntimeError):
    pass


class TelevisionConfigurationError(TelevisionError):
    pass


class TelevisionUnavailableError(TelevisionError):
    pass


class TelevisionPairingError(TelevisionError):
    pass


class TelevisionAdapter(ABC):

    adapter_id = "unknown"
    adapter_name = "Unknown television"
    PAIRING_REQUIRES_CODE = False

    @abstractmethod
    def status(self, client_key):
        raise NotImplementedError

    @abstractmethod
    def pair(self):
        raise NotImplementedError

    def start_pairing(self):
        raise TelevisionPairingError(
            "This television adapter does not use a two-step pairing code."
        )

    def finish_pairing(self, code):
        raise TelevisionPairingError(
            "This television adapter does not use a two-step pairing code."
        )

    def cancel_pairing(self):
        pass

