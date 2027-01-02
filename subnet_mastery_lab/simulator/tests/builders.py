"""Short descriptions of topologies for tests."""

from simulator.services import simulation, topology


def device(device_id, kind, name=None, x=0, y=0, **extra):
    return {"id": device_id, "type": kind, "name": device_id.upper() if name is None else name, "x": x, "y": y, **extra}


def host(device_id, address="", gateway="", kind="pc", **extra):
    ip, _, prefix = address.partition("/")
    ports = [{"name": "Eth0", "ip": ip, "prefix": prefix or None}]
    return device(device_id, kind, interfaces=ports, gateway=gateway, **extra)


def router(device_id, *addresses, routes=(), **extra):
    ports = []
    for index, address in enumerate(addresses):
        ip, _, prefix = address.partition("/")
        ports.append({"name": f"Gi0/{index}", "ip": ip, "prefix": prefix or None})
    return device(device_id, "router", interfaces=ports,
                  routes=[{"prefix": p, "next_hop": h} for p, h in routes], **extra)


def switch(device_id):
    return device(device_id, "switch")


def build(devices, *links):
    """Links as ("a", "b") use the next free port; ("a:Gi0/1", "b") name one."""
    ports = {"pc": ["Eth0"], "laptop": ["Eth0"], "server": ["Eth0", "Eth1"],
             "switch": [f"Port{n}" for n in range(1, 25)], "router": [f"Gi0/{n}" for n in range(4)],
             "l3switch": [f"Port{n}" for n in range(1, 25)]}
    free = {d["id"]: list(ports[d["type"]]) for d in devices}
    wires = []
    for link in links:
        ends = []
        for end in link:
            device_id, _, port = end.partition(":")
            port = port or free[device_id][0]
            free[device_id].remove(port)
            ends.append([device_id, port])
        wires.append({"a": ends[0], "b": ends[1]})
    return topology.normalise({"devices": devices, "links": wires})


def interface(document, device_id, name):
    return next(i for d in document["devices"] if d["id"] == device_id
                for i in d["interfaces"] if i["name"] == name)


def find(document, device_id):
    return next(d for d in document["devices"] if d["id"] == device_id)


def ping(document, source, destination, state=None, **options):
    return simulation.ping(document, state, source, destination, **options)


def two_routers(back_route=True):
    """PC1 - R1 - R2 - PC2, three networks."""
    return build(
        [host("p1", "10.1.0.10/24", "10.1.0.1"),
         router("r1", "10.1.0.1/24", "10.9.0.1/30", routes=[("10.2.0.0/24", "10.9.0.2")]),
         router("r2", "10.9.0.2/30", "10.2.0.1/24",
                routes=[("10.1.0.0/24", "10.9.0.1")] if back_route else []),
         host("p2", "10.2.0.10/24", "10.2.0.1")],
        ("p1", "r1:Gi0/0"), ("r1:Gi0/1", "r2:Gi0/0"), ("r2:Gi0/1", "p2"))


# --- switching helpers (Milestone 6) ----------------------------------------------

def vswitch(device_id, vlans=(), ports=None, stp=False, priority=32768, kind="switch", **extra):
    """A switch with VLANs and port settings: ports={"Port1": {"vlan": 10}}."""
    return device(device_id, kind, vlans=[v if isinstance(v, dict) else {"id": v} for v in vlans],
                  interfaces=[{"name": n, **cfg} for n, cfg in (ports or {}).items()],
                  stp={"enabled": stp, "priority": priority}, **extra)


def access(number):
    return {"mode": "access", "vlan": number}


def trunk(native=1, allowed="all", **extra):
    return {"mode": "trunk", "native": native, "allowed": allowed, **extra}


def sub(parent, number, address="", vlan="same", native=False, enabled=True):
    ip, _, prefix = address.partition("/")
    return {"parent": parent, "number": number, "vlan": number if vlan == "same" else vlan, "ip": ip,
            "prefix": prefix or None, "native": native, "enabled": enabled}


def svi(number, address="", enabled=True):
    ip, _, prefix = address.partition("/")
    return {"vlan": number, "ip": ip, "prefix": prefix or None, "enabled": enabled}


def two_vlans(native=1, allowed="all", native_b=None, allowed_b=None):
    """PC1 (10) and PC2 (20) on SW1, PC3 (10) and PC4 (20) on SW2, trunked on Port24."""
    def sw(device_id, n, a):
        return vswitch(device_id, (10, 20), {"Port1": access(10), "Port2": access(20), "Port24": trunk(n, a)})

    return build(
        [sw("s1", native, allowed), sw("s2", native if native_b is None else native_b,
                                       allowed if allowed_b is None else allowed_b),
         host("p1", "10.0.10.1/24"), host("p2", "10.0.20.1/24"),
         host("p3", "10.0.10.3/24"), host("p4", "10.0.20.3/24")],
        ("p1", "s1:Port1"), ("p2", "s1:Port2"), ("p3", "s2:Port1"), ("p4", "s2:Port2"),
        ("s1:Port24", "s2:Port24"))


def stick(native_vlan=None, subs=None, gateway_vlans=(10, 20, 30)):
    """Router-on-a-stick: one host per VLAN on SW1, R1 Gi0/0 on a trunk."""
    ports = {f"Port{i}": access(v) for i, v in enumerate(gateway_vlans, 1)}
    ports["Port24"] = trunk(native_vlan or 1)
    hosts = [host(f"p{v}", f"192.168.{v}.10/24", f"192.168.{v}.1") for v in gateway_vlans]
    if subs is None:
        subs = [sub("Gi0/0", v, f"192.168.{v}.1/24", native=v == native_vlan) for v in gateway_vlans]
    return build(
        [vswitch("s1", gateway_vlans, ports), router("r1", subinterfaces=subs)] + hosts,
        *[(f"p{v}", f"s1:Port{i}") for i, v in enumerate(gateway_vlans, 1)], ("r1:Gi0/0", "s1:Port24"))


def multilayer(routing=True, svis=None, extra_ports=None, routes=()):
    ports = {"Port1": access(10), "Port2": access(20), **(extra_ports or {})}
    return build(
        [vswitch("d1", (10, 20), ports, kind="l3switch", ip_routing=routing,
                 svis=[svi(10, "192.168.10.1/24"), svi(20, "192.168.20.1/24")] if svis is None else svis,
                 routes=[{"prefix": p, "next_hop": h} for p, h in routes]),
         host("p10", "192.168.10.10/24", "192.168.10.1"), host("p20", "192.168.20.10/24", "192.168.20.1")],
        ("p10", "d1:Port1"), ("p20", "d1:Port2"))


def triangle(priorities=(32768, 32768, 32768), costs=None, stp=True):
    """Three switches in a loop with a host on each. s1–s2 (Port1), s2–s3 (Port2), s3–s1 (Port3)."""
    costs = costs or {}

    def sw(n):
        ports = {p: {"cost": costs[(f"s{n}", p)]} for p in ("Port1", "Port2", "Port3") if (f"s{n}", p) in costs}
        return vswitch(f"s{n}", (), ports, stp=stp, priority=priorities[n - 1])

    return build(
        [sw(1), sw(2), sw(3), host("p1", "10.0.0.1/24"), host("p2", "10.0.0.2/24"), host("p3", "10.0.0.3/24")],
        ("s1:Port1", "s2:Port1"), ("s2:Port2", "s3:Port2"), ("s3:Port3", "s1:Port3"),
        ("p1", "s1:Port10"), ("p2", "s2:Port10"), ("p3", "s3:Port10"))


# --- EtherChannel and RSTP (Milestone 7) --------------------------------------------

def member(group, channel_mode="active", **settings):
    """A port in a channel group; give trunk() or access() settings as well."""
    return {**settings, "channel": {"group": group, "mode": channel_mode}}


def channelled(cables=2, near="active", far="active", stp=True, hosts=6, near_ports=None, far_ports=None, **extra):
    """SW1 and SW2 joined by ``cables`` trunks in channel 1, with hosts a1.. on SW1 and b1.. on SW2."""
    def sw(device_id, mode, ports):
        group = {f"Port{n}": member(1, mode, **trunk()) for n in range(1, cables + 1)} if mode else {
            f"Port{n}": trunk() for n in range(1, cables + 1)}
        return vswitch(device_id, (10,), {**group, **(ports or {})}, stp=stp, **extra)

    people = [(side, n) for side in "ab" for n in range(1, hosts + 1)]
    return build(
        [sw("s1", near, near_ports), sw("s2", far, far_ports)]
        + [host(f"{side}{n}", f"10.0.0.{n + (100 if side == 'b' else 0)}/24") for side, n in people],
        *[(f"s1:Port{n}", f"s2:Port{n}") for n in range(1, cables + 1)],
        *[(f"{side}{n}", f"s{1 if side == 'a' else 2}:Port{n + 10}") for side, n in people])
