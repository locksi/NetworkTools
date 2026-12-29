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
             "switch": [f"Port{n}" for n in range(1, 25)], "router": [f"Gi0/{n}" for n in range(4)]}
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
