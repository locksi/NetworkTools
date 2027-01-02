"""Classic IEEE 802.1D Spanning Tree as one common tree for all VLANs.

Switches exchange configuration BPDUs in rounds until nothing changes, exactly
comparing (root ID, root path cost, sender bridge ID, sender port ID). The
result is the converged tree; the port state timers are applied in runtime.py.
A switch with STP turned off passes BPDUs through as ordinary frames.
"""

DEFAULT_COST = 19           # the classic 802.1D cost of a 100 Mb/s link; an educational default
PORT_PRIORITY = 128
CHANNEL_BASE = 64
ROOT, DESIGNATED, BLOCKED, EDGE = "root", "designated", "blocked", "edge"
FORWARD_DELAY, MAX_AGE = 15, 20
MAX_BPDU_LOG = 400


def bridge_mac(net, switch):
    """The lowest port MAC identifies the bridge, as real switches use a base address."""
    return min(i["mac"] for i in net.devices[switch]["interfaces"])


def port_number(port):
    """Port-channels are numbered from 65, clear of every physical port."""
    if port.startswith("Po") and port[2:].isdigit():
        return CHANNEL_BASE + int(port[2:])
    return int("".join(ch for ch in port.rsplit("/", 1)[-1] if ch.isdigit()) or 0)


def port_id(port):
    return (PORT_PRIORITY, port_number(port))


def port_cost(net, switch, name):
    channel = net.channels.get((switch, name))
    return channel["cost"] if channel else net.interfaces[(switch, name)]["cost"] or DEFAULT_COST


def bridge_text(bid):
    return f"{bid[0]}.{bid[1]}"


def _runs_stp(net, device_id):
    device = net.devices[device_id]
    return net.is_switch(device_id) and device["power"] and device.get("stp", {}).get("enabled", False)


def _neighbours(net, start):
    """STP ports on the same segment as ``start``, looking through non-STP switches."""
    peer = net.peer(*start)
    if not net.switchport(*peer):
        return []
    if _runs_stp(net, peer[0]):
        return [peer]
    found, seen, waiting = [], {start}, [peer]
    while waiting:
        key = waiting.pop()
        if key in seen or not net.switchport(*key):
            continue
        seen.add(key)
        if _runs_stp(net, key[0]):
            found.append(key)
            continue
        for name in net.live(key[0]):
            other = (key[0], name)
            if other != key:
                seen.add(other)
                waiting.append(net.peer(*other))
    return sorted(found)


def compute(net):
    switches = [d for d in net.devices if _runs_stp(net, d)]
    bids = {d: (net.devices[d]["stp"]["priority"], bridge_mac(net, d)) for d in switches}
    ports, roles = {}, {}
    for switch in switches:
        for name in net.live(switch):
            key = (switch, name)
            others = _neighbours(net, key)
            if others:
                ports[key] = {"others": others, "cost": port_cost(net, switch, name)}
            else:
                roles[key] = EDGE
    best = {d: {"root": bids[d], "cost": 0, "port": None} for d in switches}
    log = []

    def offer(key):
        """The BPDU a switch would send out of a port."""
        switch = key[0]
        return (best[switch]["root"], best[switch]["cost"], bids[switch], port_id(key[1]))

    for number in range(1, 2 * len(switches) + 6):
        sent = {key: offer(key) for key in ports}
        updated = {}
        for switch in switches:
            choice, own = None, (bids[switch], 0, bids[switch], (0, 0), (0, 0))
            for key, info in ports.items():
                if key[0] != switch:
                    continue
                for other in info["others"]:
                    root, cost, sender, sender_port = sent[other]
                    if sender == bids[switch]:
                        continue
                    candidate = (root, cost + info["cost"], sender, sender_port, port_id(key[1]))
                    if candidate < own and (choice is None or candidate < choice[0]):
                        choice = (candidate, key[1])
            updated[switch] = ({"root": choice[0][0], "cost": choice[0][1], "port": choice[1]}
                               if choice else {"root": bids[switch], "cost": 0, "port": None})
        for key, info in sorted(ports.items()):
            root, cost, sender, sender_port = sent[key]
            # A switch sends on a port only while it believes itself designated there.
            if best[key[0]]["port"] != key[1] and len(log) < MAX_BPDU_LOG:
                for other in info["others"]:
                    log.append({"round": number, "from": key[0], "port": key[1], "to": other[0],
                                "ingress": other[1], "root": bridge_text(root), "cost": cost,
                                "bridge": bridge_text(sender), "port_id": f"{sender_port[0]}.{sender_port[1]}"})
        if updated == best:
            break
        best = updated

    for key, info in ports.items():
        switch = key[0]
        if best[switch]["port"] == key[1]:
            roles[key] = ROOT
        else:
            mine = offer(key)
            roles[key] = DESIGNATED if all(mine < offer(other) for other in info["others"]) else BLOCKED
    return {
        "roles": roles,
        "costs": {key: info["cost"] for key, info in ports.items()},
        "bridges": {d: {"id": bridge_text(bids[d]), "priority": bids[d][0], "mac": bids[d][1],
                        "root": bridge_text(best[d]["root"]), "cost": best[d]["cost"],
                        "root_port": best[d]["port"] or "", "is_root": best[d]["root"] == bids[d]}
                    for d in switches},
        "bpdus": log,
    }


def why_blocked(net, switch, port):
    info = net.stp["bridges"].get(switch)
    if not info:
        return ""
    other = next(iter(_neighbours(net, (switch, port))), None)
    against = f" {net.name(other[0])} offers the better BPDU on this segment." if other else ""
    return (f"{net.name(switch)} {port} is neither its root port (that is {info['root_port'] or 'none'}) nor "
            f"the designated port for the segment.{against}")
