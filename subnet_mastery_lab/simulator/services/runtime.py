"""Learned state (MAC tables and ARP caches), kept apart from configuration."""

import json

MAC_AGE = 300   # simulated seconds
ARP_AGE = 240


def fresh():
    return {"time": 0, "mac": {}, "arp": {}, "seen": {}}


def _signature(net, device_id):
    device = net.devices[device_id]
    ports = [[i["name"], i.get("ip"), i.get("prefix"), i["mac"], net.state(device_id, i["name"]),
              list(net.peers.get((device_id, i["name"]), ()))] for i in device["interfaces"]]
    return json.dumps([device["power"], device.get("gateway"), ports])


def reconcile(state, net):
    """Drop what a configuration change has made untrue, and nothing else.

    A switch forgets a port whose cable or status changed. A host or router whose
    own settings changed forgets its ARP cache, and nobody keeps an entry for an
    address and MAC pairing that no longer exists.
    """
    state = json.loads(json.dumps(state)) if state else fresh()
    before = state.get("seen", {})
    ports = {f"{d}/{p}": [list(net.peers.get((d, p), ())), net.state(d, p)] for d, p in net.interfaces}
    owned = {(i.get("ip"), i["mac"]) for i in net.interfaces.values() if i.get("ip")}
    signatures = {d: _signature(net, d) for d in net.devices}

    for switch in list(state["mac"]):
        if switch not in net.devices or not net.devices[switch]["power"]:
            del state["mac"][switch]
            continue
        table = state["mac"][switch]
        for mac, entry in list(table.items()):
            key = f"{switch}/{entry['port']}"
            if not net.up(switch, entry["port"]) or before.get("ports", {}).get(key) != ports[key]:
                del table[mac]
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
