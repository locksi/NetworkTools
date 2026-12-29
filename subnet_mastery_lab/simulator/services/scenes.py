"""Small builders and the example networks used by lessons, labs and exercises."""

from . import topology


def _mac_free(kind, device_id, name, x, y, **extra):
    return {"id": device_id, "type": kind, "name": name, "x": x, "y": y, **extra}


def host(device_id, x, y, ip="", gateway="", kind="pc", name=None):
    address, _, prefix = ip.partition("/")
    interface = {"name": "Eth0", "ip": address, "prefix": prefix or None}
    return _mac_free(kind, device_id, name or device_id.upper(), x, y, gateway=gateway, interfaces=[interface])


def access(vlan):
    return {"mode": "access", "vlan": vlan}


def trunk(native=1, allowed="all"):
    return {"mode": "trunk", "native": native, "allowed": allowed}


def switch(device_id, x, y, vlans=(), ports=None, stp=True, priority=32768, name=None, kind="switch", **extra):
    return _mac_free(
        kind, device_id, name or device_id.upper(), x, y,
        vlans=[v if isinstance(v, dict) else {"id": v} for v in vlans],
        stp={"enabled": stp, "priority": priority},
        interfaces=[{"name": port, **settings} for port, settings in (ports or {}).items()], **extra)


def svi(vlan, ip, enabled=True):
    address, _, prefix = ip.partition("/")
    return {"vlan": vlan, "ip": address, "prefix": prefix or None, "enabled": enabled}


def sub(parent, vlan, ip, native=False, number=None, encapsulation="same"):
    address, _, prefix = ip.partition("/")
    return {"parent": parent, "number": number or vlan, "vlan": vlan if encapsulation == "same" else encapsulation,
            "ip": address, "prefix": prefix or None, "native": native, "enabled": True}


def router(device_id, x, y, subinterfaces=(), ports=None, routes=(), name=None):
    interfaces = []
    for port, ip in (ports or {}).items():
        address, _, prefix = ip.partition("/")
        interfaces.append({"name": port, "ip": address, "prefix": prefix or None})
    return _mac_free("router", device_id, name or device_id.upper(), x, y, interfaces=interfaces,
                     subinterfaces=list(subinterfaces), routes=[{"prefix": p, "next_hop": h} for p, h in routes])


def cable(a, b):
    """``"sw1:Port1"`` to a host id (its Eth0) or another ``device:port``."""
    ends = []
    for text in (a, b):
        device, _, port = text.partition(":")
        ends.append([device, port or "Eth0"])
    return {"a": ends[0], "b": ends[1]}


def document(devices, *cables):
    return topology.normalise({"devices": devices, "links": [cable(a, b) for a, b in cables]})


# --- example networks -----------------------------------------------------------

def flat():
    return document(
        [switch("sw1", 400, 120), host("a", 150, 320, "10.0.0.1/24"), host("b", 400, 340, "10.0.0.2/24"),
         host("c", 650, 320, "10.0.0.3/24")],
        ("a", "sw1:Port1"), ("b", "sw1:Port2"), ("c", "sw1:Port3"))


def two_switches(native_b=1, allowed="all"):
    def sw(device_id, x, native, permitted):
        return switch(device_id, x, 120, (10, 20),
                      {"Port1": access(10), "Port2": access(20), "Port24": trunk(native, permitted)})

    return document(
        [sw("sw1", 250, 1, allowed), sw("sw2", 650, native_b, "all"),
         host("a", 120, 320, "192.168.10.1/24"), host("b", 340, 340, "192.168.20.1/24"),
         host("c", 560, 340, "192.168.10.2/24"), host("d", 780, 320, "192.168.20.2/24")],
        ("a", "sw1:Port1"), ("b", "sw1:Port2"), ("c", "sw2:Port1"), ("d", "sw2:Port2"),
        ("sw1:Port24", "sw2:Port24"))


def stick():
    return document(
        [switch("sw1", 400, 230, (10, 20), {"Port1": access(10), "Port2": access(20), "Port24": trunk()}),
         router("r1", 400, 70, [sub("Gi0/0", 10, "192.168.10.1/24"), sub("Gi0/0", 20, "192.168.20.1/24")]),
         host("a", 200, 380, "192.168.10.10/24", "192.168.10.1"),
         host("b", 600, 380, "192.168.20.10/24", "192.168.20.1")],
        ("r1:Gi0/0", "sw1:Port24"), ("a", "sw1:Port1"), ("b", "sw1:Port2"))


def multilayer():
    return document(
        [switch("dsw1", 400, 150, (10, 20), {"Port1": access(10), "Port2": access(20)}, kind="l3switch",
                ip_routing=True, svis=[svi(10, "192.168.10.1/24"), svi(20, "192.168.20.1/24")]),
         host("a", 200, 350, "192.168.10.10/24", "192.168.10.1"),
         host("b", 600, 350, "192.168.20.10/24", "192.168.20.1")],
        ("a", "dsw1:Port1"), ("b", "dsw1:Port2"))


def triangle(priorities=(4096, 8192, 32768), stp=True):
    switches = [switch(f"sw{n}", x, y, stp=stp, priority=p)
                for n, x, y, p in ((1, 400, 80, priorities[0]), (2, 220, 270, priorities[1]),
                                   (3, 580, 270, priorities[2]))]
    return document(
        switches + [host("a", 650, 80, "10.0.0.1/24"), host("b", 100, 390, "10.0.0.2/24"),
                    host("c", 700, 390, "10.0.0.3/24")],
        ("sw1:Port1", "sw2:Port1"), ("sw2:Port2", "sw3:Port2"), ("sw3:Port3", "sw1:Port3"),
        ("a", "sw1:Port10"), ("b", "sw2:Port10"), ("c", "sw3:Port10"))


SCENES = {
    "flat": flat, "two": two_switches, "filtered": lambda: two_switches(allowed="20"),
    "native": lambda: two_switches(native_b=20), "stick": stick, "l3": multilayer, "triangle": triangle,
}
