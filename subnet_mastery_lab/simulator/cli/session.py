"""What one terminal remembers: its mode, what it is configuring, its history. Never configuration."""

from dataclasses import asdict, dataclass, field

HISTORY = 20            # lines kept, as on IOS by default
LENGTH = 24


@dataclass
class Session:
    device: str                                     # the document's identifier of the device
    profile: str
    mode: str
    targets: list = field(default_factory=list)     # interfaces or VLAN IDs being configured
    history: list = field(default_factory=list)
    length: int = LENGTH                            # lines per page; 0 never pauses
    asking: dict | None = None                      # a question the device has asked and waits on
    told: list = field(default_factory=list)        # remarks of the simulator that need saying only once

    def enter(self, mode, *targets):
        self.mode, self.targets = mode, list(targets)

    def remember(self, line):
        line = line.strip()
        if line and (not self.history or self.history[-1] != line):
            self.history = [*self.history, line][-HISTORY:]

    def as_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        return cls(**data)
