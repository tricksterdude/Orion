from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class TelevisionCapabilities:

    power_state: bool = False
    foreground_app: bool = False
    picture_mode: bool = False
    signal_resolution: bool = False
    signal_refresh_rate: bool = False
    signal_dynamic_range: bool = False
    control: bool = False

    def as_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class TelevisionStatus:

    adapter: str
    name: str
    available: bool
    capabilities: TelevisionCapabilities
    model: str | None = None
    power: str | None = None
    foreground_app: str | None = None
    picture_mode: str | None = None
    output_verified: bool = False
    signal: dict | None = None

    def as_dict(self):
        document = asdict(self)
        document["capabilities"] = self.capabilities.as_dict()
        return document

