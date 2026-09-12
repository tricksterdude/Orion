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

    @abstractmethod
    def status(self, client_key):
        raise NotImplementedError

    @abstractmethod
    def pair(self):
        raise NotImplementedError

