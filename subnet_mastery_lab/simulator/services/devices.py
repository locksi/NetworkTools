"""The device registry. A new device type is added here; only these are offered."""

from dataclasses import dataclass


@dataclass(frozen=True)
class DeviceType:
    code: str
    label: str
    category: str
    prefix: str        # default hostname stem
    ports: tuple
    bridges: bool = False   # forwards frames between its ports
    routes: bool = False    # forwards IPv4 packets between its interfaces
    shell: str = "ios"      # which command line it has unless told otherwise
    tags: bool = False      # can have 802.1Q subinterfaces

    @property
    def addressable(self):
        return not self.bridges

    @property
    def is_host(self):
        return not (self.bridges or self.routes)


DEVICE_TYPES = {d.code: d for d in (
    DeviceType("pc", "Desktop computer", "End devices", "PC", ("Eth0",), shell="windows"),
    DeviceType("laptop", "Laptop", "End devices", "Laptop", ("Eth0",), shell="windows"),
    DeviceType("server", "Server", "End devices", "Server", ("Eth0", "Eth1"), shell="linux", tags=True),
    DeviceType("switch", "Layer 2 switch", "Network devices", "SW",
               tuple(f"Port{n}" for n in range(1, 25)), bridges=True),
    DeviceType("l3switch", "Layer 3 switch", "Network devices", "DSW",
               tuple(f"Port{n}" for n in range(1, 25)), bridges=True, routes=True),
    DeviceType("router", "IPv4 router", "Network devices", "R",
               tuple(f"Gi0/{n}" for n in range(4)), routes=True, tags=True),
)}
