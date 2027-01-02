"""Learned state (MAC tables, ARP caches, spanning tree timers), kept apart from configuration."""

import json

from . import stp

MAC_AGE = 300   # simulated seconds
ARP_AGE = 240


def fresh():
    return {"time": 0, "mac": {}, "arp": {}, "seen": {}}


def _port_signature(net, key, vlans):
    item = net.settings(*key)
    return [list(net.peer(*key) or ()), net.state(*key), item.get("mode"), item.get("vlan"),
            item.get("native"), item.get("allowed"), item.get("routed"), vlans, net.stp["roles"].get(key, "")]


def _device_signature(net, device_id):
    device = net.devices[device_id]
    ports = [[n, i["ip"], i["prefix"], i["mac"], i["vlan"], net.l3_problem(device_id, n) == "",
              list(net.peers.get((device_id, i["port"]), ()))] for n, i in net.l3(device_id).items()]
    return json.dumps([device["power"], device.get("gateway"), device.get("ip_routing"), ports])


def _wire(key):
    return f"{key[0]}/{key[1]}"


def _spanning_tree(state, net):
    """Start the listening and learning timers for ports whose role has just changed.

    Only ports facing another switch wait; ports to end devices and routers are
    edge ports. Without an earlier record the network is taken as converged.
    """
    previous = state.get("stp")
    ports = {}
    changed = False
    roots = {switch: info["root"] for switch, info in net.stp["bridges"].items()}
    current = {_wire(key) for key, role in net.stp["roles"].items() if role != stp.EDGE}
    # A switch that lost one of its own ports, or hears of a different root, saw the change itself.
    lost = {name.split("/")[0] for name in (previous or {}).get("ports", {}) if name not in current}
    for key, role in net.stp["roles"].items():
        if role == stp.EDGE:
            continue
        name, peer = _wire(key), list(net.peer(*key))
        record = {"role": role, "peer": peer, "since": None}
        old = (previous or {}).get("ports", {}).get(name)
        if previous is not None:
            forwards = role != stp.BLOCKED
            if old and old["peer"] == peer and old["role"] != stp.BLOCKED:
                record["since"] = old["since"]          # already on its way or forwarding
            elif forwards:
                # A blocked port taking over after a failure elsewhere first waits
                # for the stored BPDU to expire (max age).
                indirect = (bool(old) and old["peer"] == peer and key[0] not in lost
                            and (previous.get("roots") or {}).get(key[0]) == roots.get(key[0]))
                record["since"] = state["time"] + (stp.MAX_AGE if indirect else 0)
            if not old or old["role"] != role or old["peer"] != peer:
                changed = True
        ports[name] = record
    if previous is not None and set(previous.get("ports", {})) != set(ports):
        changed = True
    state["stp"] = {"ports": ports, "roots": roots,
                    "changed": state["time"] if changed else (previous or {}).get("changed")}
    if changed:
        state["mac"] = {}       # a topology change: switches must relearn


def phases(state, net):
    """{(switch, port): "blocking" | "listening" | "learning"} for ports not yet forwarding."""
    out = {}
    records = (state.get("stp") or {}).get("ports", {})
    for key, role in net.stp["roles"].items():
        record = records.get(_wire(key))
        if role == stp.BLOCKED:
            out[key] = "blocking"
        elif record and record["since"] is not None:
            elapsed = state["time"] - record["since"]
            if elapsed < 0:
                out[key] = "blocking"
            elif elapsed < stp.FORWARD_DELAY:
                out[key] = "listening"
            elif elapsed < 2 * stp.FORWARD_DELAY:
                out[key] = "learning"
    return out


def reconcile(state, net):
    """Drop what a configuration change has made untrue, and nothing else.

    A switch forgets a port whose cable, status or VLAN settings changed. A host
    or router whose own settings changed forgets its ARP cache, and nobody keeps
    an entry for an address and MAC pairing that no longer exists. ``net`` is
    updated with the current spanning tree port states.
    """
    state = {**fresh(), **json.loads(json.dumps(state or {}))}
    before = state.get("seen", {})
    _spanning_tree(state, net)
    net.set_phases(phases(state, net))
    vlans = {d: [[v["id"], v["active"]] for v in net.devices[d]["vlans"]] for d in net.devices if net.is_switch(d)}
    ports = {_wire(k): _port_signature(net, k, vlans[k[0]]) for k in (*net.interfaces, *net.channels) if k[0] in vlans}
    owned = {(i["ip"], i["mac"]) for d in net.devices for i in net.l3(d).values() if i["ip"]}
    signatures = {d: _device_signature(net, d) for d in net.devices}

    for switch in list(state["mac"]):
        if switch not in net.devices or not net.devices[switch]["power"]:
            del state["mac"][switch]
            continue
        table = state["mac"][switch]
        for key, entry in list(table.items()):
            wire = f"{switch}/{entry['port']}"
            if (wire not in ports or not net.up(switch, entry["port"])
                    or net.logical(switch, entry["port"]) != entry["port"]      # the port has joined a bundle
                    or before.get("ports", {}).get(wire) != ports[wire]):
                del table[key]
    for device in list(state["arp"]):
        if device not in net.devices or before.get("devices", {}).get(device) != signatures[device]:
            del state["arp"][device]
            continue
        cache = state["arp"][device]
        for ip, entry in list(cache.items()):
            if (ip, entry["mac"]) not in owned:
                del cache[ip]
    state["seen"] = {"ports": ports, "devices": signatures}
    return state


def expire(state):
    for tables, age in ((state["mac"], MAC_AGE), (state["arp"], ARP_AGE)):
        for table in tables.values():
            for key, entry in list(table.items()):
                if state["time"] - entry["at"] >= age:
                    del table[key]


def restart(state, net, device_id):
    """A device has been switched off and on again: its tables are empty and its links start afresh."""
    state = {**fresh(), **json.loads(json.dumps(state or {}))}
    state["mac"].pop(device_id, None)
    state["arp"].pop(device_id, None)
    state.setdefault("started", {})[device_id] = state["time"]
    ports = (state.get("stp") or {}).get("ports", {})
    for port in [i["name"] for i in net.devices[device_id]["interfaces"]]:
        ports.pop(_wire((device_id, port)), None)
        if (device_id, port) in net.peers:
            ports.pop(_wire(net.peers[(device_id, port)]), None)
    return reconcile(state, net)
