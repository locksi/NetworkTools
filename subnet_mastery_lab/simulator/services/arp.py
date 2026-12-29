"""Address resolution on the local broadcast domain."""

from . import ethernet, ipv4


def _cache(sim, device, ip, mac, port):
    sim.state["arp"].setdefault(device, {})[ip] = {"mac": mac, "port": port, "at": sim.state["time"]}
    return {"table": "arp", "device": device, "key": ip, "mac": mac, "port": port}


def send(sim, device, port, next_hop, packet):
    """Send an IPv4 packet to a neighbour, asking for its MAC address first if needed."""
    entry = sim.state["arp"].get(device, {}).get(next_hop)
    if entry and entry["port"] == port:
        ipv4.put_on_wire(sim, device, port, entry["mac"], next_hop, packet)
        return
    name, interface = sim.net.name(device), sim.net.l3(device)[port]
    key = (device, port, next_hop)
    waiting = sim.pending.setdefault(key, [])
    waiting.append(packet)
    if len(waiting) > 1:
        return
    body = {"op": "request", "sender_ip": interface["ip"], "sender_mac": interface["mac"],
            "target_ip": next_hop}
    sim.send_frame(device, port, ethernet.frame(interface["mac"], ethernet.BROADCAST, "arp", body),
                 f"{name} has no ARP entry for {next_hop}, so it broadcasts “who has {next_hop}?”.",
                 "arp-request")


def receive(sim, device, port, data):
    body, name = data["body"], sim.net.name(device)
    interface = sim.net.l3(device)[port]
    if body["op"] == "request":
        if body["target_ip"] != interface.get("ip"):
            extra = " A router does not forward ARP broadcasts." if sim.net.routes_ip(device) else ""
            sim.emit(device, "ignore", f"{name} ignores the ARP request: {body['target_ip']} is not the "
                                       f"address of {port}.{extra}", frame=data, ingress=port)
            return
        learned = _cache(sim, device, body["sender_ip"], body["sender_mac"], port)
        sim.emit(device, "learn", f"{name} records the sender {body['sender_ip']} in its ARP cache.",
                 frame=data, ingress=port, learn=learned)
        reply = {"op": "reply", "sender_ip": interface["ip"], "sender_mac": interface["mac"],
                 "target_ip": body["sender_ip"]}
        sim.send_frame(device, port, ethernet.frame(interface["mac"], body["sender_mac"], "arp", reply),
                     f"{name} replies: {interface['ip']} is at {interface['mac']}.", "arp-reply")
        return
    learned = _cache(sim, device, body["sender_ip"], body["sender_mac"], port)
    sim.emit(device, "learn", f"{name} caches {body['sender_ip']} → {body['sender_mac']}.",
             frame=data, ingress=port, learn=learned)
    for packet in sim.pending.pop((device, port, body["sender_ip"]), []):
        ipv4.put_on_wire(sim, device, port, body["sender_mac"], body["sender_ip"], packet)


def explain_silence(sim, device, port, target):
    """Simulator diagnosis of why nobody answered. A real host cannot see this."""
    net = sim.net
    problem = net.l3_problem(device, port)
    if problem:
        return f"{net.name(device)} {port} is down: {problem}"
    owners = net.owners(target)
    if not owners:
        return f"no interface in this topology has the address {target}"
    reached, _, blocked, _ = net.reach(device, port)
    for owner, owner_port in owners:
        down = net.l3_problem(owner, owner_port)
        if down:
            return f"{net.name(owner)} {owner_port} has {target} but is down: {down}"
        if (owner, owner_port) not in reached:
            text = (f"{target} belongs to {net.name(owner)}, which is not in the same broadcast domain "
                    "(there is no working layer 2 path, and ARP does not cross routers)")
            mine, theirs = net.vlan_of(device, port), net.vlan_of(owner, owner_port)
            if mine and theirs and mine != theirs:
                text += f". {net.name(device)} is in VLAN {mine} and {net.name(owner)} is in VLAN {theirs}"
            elif blocked:
                text += ". On the way: " + "; ".join(dict.fromkeys(blocked[:3]))
            return text
    return f"{target} did not answer (the reply may not be able to get back)"


def explain_loss(sim):
    """A packet was sent to a cached MAC address and simply never arrived."""
    if not sim.last_hop:
        return "No echo reply came back."
    device, port, target = sim.last_hop
    name = sim.net.name(device)
    problem = sim.net.l3_problem(device, port)
    if problem:
        return f"{name} {port} is not up, so the packet never left: {problem}."
    return (f"{name} sent the packet using its cached ARP entry for {target}, but it was not delivered: "
            f"{explain_silence(sim, device, port, target)}.")


def give_up(sim, key, packets):
    device, port, target = key
    name = sim.net.name(device)
    why = explain_silence(sim, device, port, target)
    sim.emit(device, "drop", f"{name} gets no ARP reply for {target} and discards the packet.", egress=port)
    for packet in packets:
        sim.fail(device, "arp_failed", f"{name} could not resolve {target}: {why}.", packet)
        if sim.net.routes_ip(device) and device != sim.source:
            ipv4.send_error(sim, device, packet, "unreachable", "host")
        elif device == sim.source and packet["icmp"]["type"] == "echo-request":
            sim.error = {"type": "unresolved", "from": ""}
