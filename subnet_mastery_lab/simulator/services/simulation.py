"""The simulated backend: the interface any future emulation backend must also offer.

``analyse(document, state)`` describes the network; ``ping(...)`` runs traffic
through it. Nothing here touches real interfaces or sends real packets.
"""

from . import arp, diagnostics, ipv4, runtime, stp
from .engine import LimitReached, Simulation
from .network import STATE_TEXT, Network
from .topology import TopologyError, address

MAX_COUNT = 5
LOOP_TEXT = ("These switches are cabled in a loop that nothing is blocking. Spanning Tree Protocol is off "
             "on the looped switches, so a broadcast would circulate for ever. Turn STP on, or remove one of "
             "the highlighted cables.")


def mac_table(net, state, switch):
    entries = state["mac"].get(switch, {}).values()
    return [{"mac": e["mac"], "port": e["port"], "vlan": e.get("vlan", 1)}
            for e in sorted(entries, key=lambda e: (e.get("vlan", 1), stp.port_number(e["port"]), e["mac"]))]


def tables(net, state):
    out = {}
    for device_id in net.devices:
        kind = net.kind(device_id)
        entry = {}
        if kind.bridges:
            entry["mac"] = mac_table(net, state, device_id)
        if not kind.bridges or kind.routes:
            entry["arp"] = [{"ip": ip, "mac": e["mac"], "port": e["port"]}
                            for ip, e in sorted(state["arp"].get(device_id, {}).items())]
            entry["routes"] = net.routes(device_id)
        out[device_id] = entry
    return out


def _spanning_tree(net, state):
    records = (state.get("stp") or {}).get("ports", {})
    out = {}
    for switch, info in net.stp["bridges"].items():
        ports = {}
        for (device, port), role in net.stp["roles"].items():
            if device != switch:
                continue
            phase = net.phase(device, port)
            remaining = 0
            record = records.get(f"{device}/{port}")
            if record and record.get("since") is not None and phase != "forwarding" and role != "blocked":
                remaining = max(0, record["since"] + 2 * stp.FORWARD_DELAY - state["time"])
            ports[port] = {"role": role, "state": phase, "cost": net.stp["costs"].get((device, port), ""),
                           "id": f"{stp.PORT_PRIORITY}.{stp.port_number(port)}", "remaining": remaining,
                           "why": stp.why_blocked(net, device, port) if role == "blocked" else ""}
        out[switch] = dict(info, ports=ports)
    return out


def _link(net, index, link, loops):
    a, b = tuple(link["a"]), tuple(link["b"])
    status = "up" if net.up(*a) else "down"
    blocked = [end for end in (a, b) if net.up(*end) and net.phase(*end) != "forwarding"]
    entry = {"status": status, "note": status, "kind": "", "vlans": [], "label": "", "native": None,
             "allowed": "", "blocked": [list(end) for end in blocked]}
    if index in loops:
        entry.update(status="warning", note="layer 2 loop")
    elif status == "up" and blocked:
        phase = net.phase(*blocked[0])
        entry.update(status="blocked" if phase == "blocking" else "converging", note=f"{phase} (spanning tree)")
    ends = [end for end in (a, b) if net.switchport(*end)]
    if not ends:
        return entry
    trunks = [end for end in ends if net.interfaces[end]["mode"] == "trunk"]
    item = net.interfaces[(trunks or ends)[0]]
    if trunks:
        carried = [v["id"] for v in net.devices[trunks[0][0]]["vlans"] if net.egress(*trunks[0], v["id"])[0]]
        entry.update(kind="trunk", vlans=carried, native=item["native"], allowed=item["allowed"],
                     label=f"trunk · native {item['native']} · allowed {item['allowed']}")
        if len(ends) == 2 and len(trunks) == 1:
            entry.update(kind="mismatch", label="mode mismatch: trunk to access")
        elif len(trunks) == 2 and net.interfaces[a]["native"] != net.interfaces[b]["native"]:
            entry.update(label=f"trunk · native mismatch {net.interfaces[a]['native']}/{net.interfaces[b]['native']}")
    else:
        entry.update(kind="access", vlans=[item["vlan"]], label=f"access VLAN {item['vlan']}")
    return entry


def analyse(document, state=None):
    net = Network(document)
    state = runtime.reconcile(state, net)
    loops = net.layer2_loop_links()
    links = [_link(net, index, link, loops) for index, link in enumerate(document["links"])]
    vlans = {}
    for device in document["devices"]:
        for info in device.get("vlans", []):
            vlans.setdefault(info["id"], {"id": info["id"], "name": info["name"], "color": info["color"]})
            if info["color"]:
                vlans[info["id"]]["color"] = info["color"]
    return {
        "links": links,
        "interfaces": {d: {i["name"]: net.state(d, i["name"]) for i in net.devices[d]["interfaces"]}
                       for d in net.devices},
        "state_text": STATE_TEXT,
        "tables": tables(net, state),
        "warnings": [LOOP_TEXT] if loops else [],
        "clock": state["time"],
        "uses_vlans": net.uses_vlans(),
        "vlans": [vlans[n] for n in sorted(vlans)],
        "members": {d: {n: net.vlan_of(d, n) for n in net.l3(d)} for d in net.devices if not net.is_switch(d)},
        "l3": {d: {n: {"ip": i["ip"], "prefix": i["prefix"], "kind": i["kind"], "vlan": i["vlan"],
                       "problem": net.l3_problem(d, n)} for n, i in net.l3(d).items()}
               for d in net.devices if net.l3(d)},
        "routers": [d for d in net.devices if net.routes_ip(d)],
        "stp": _spanning_tree(net, state),
        "domains": net.domains(),
        "diagnostics": diagnostics.check(net),
        "runtime": state,
    }


def bpdus(document):
    """The BPDU exchange that produced the current tree, as playable events."""
    net = Network(document)
    events = []
    for n, item in enumerate(net.stp["bpdus"], start=1):
        events.append({
            "n": n, "request": item["round"], "device": item["from"], "peer": item["to"], "egress": item["port"],
            "ingress": item["ingress"], "action": "bpdu", "learn": None, "protocol": "BPDU", "vlan": None,
            "text": f"Round {item['round']}: {net.name(item['from'])} {item['port']} tells "
                    f"{net.name(item['to'])}: root {item['root']}, cost {item['cost']}.",
            "src_mac": "", "dst_mac": "01:80:c2:00:00:00", "src_ip": "", "dst_ip": "", "ttl": None,
            "before": None,
            "pdu": {"src_mac": net.interfaces[(item["from"], item["port"])]["mac"],
                    "dst_mac": "01:80:c2:00:00:00", "ethertype": "802.3 length + LLC", "tag": None,
                    "bpdu": {k: item[k] for k in ("root", "cost", "bridge", "port_id")}},
        })
    return events


def _host_message(sim, ok):
    """What the sending host itself would see. Everything else is diagnosis."""
    if ok:
        return "Reply received."
    error = sim.error or {}
    kind = error.get("type")
    if kind == "no-route":
        return "Transmit failed: no route from this host."
    if kind == "unresolved":
        return "Destination host unreachable."
    if kind == "unreachable":
        what = "host" if error["code"] == "host" else "net"
        return f"Reply from {error['from']}: destination {what} unreachable."
    if kind == "time-exceeded":
        return f"Reply from {error['from']}: TTL expired in transit."
    return "Request timed out."


def ping(document, state, source, destination, count=1, iface=None):
    """Run echo requests. Returns results, events and the updated learned state."""
    net = Network(document)
    if source not in net.devices:
        raise TopologyError("Choose a source device that exists.")
    if net.kind(source).bridges and not net.kind(source).routes:
        raise TopologyError("A switch has no IP address in this simulator, so it cannot send a ping.")
    destination = address(destination, "Destination")
    if not destination:
        raise TopologyError("Enter the destination IPv4 address.")
    if not isinstance(count, int) or not 1 <= count <= MAX_COUNT:
        raise TopologyError(f"Send between 1 and {MAX_COUNT} requests.")
    iface = iface or None
    if iface and iface not in net.l3(source):
        raise TopologyError(f"{net.name(source)} has no interface {iface}.")

    state = runtime.reconcile(state, net)
    runtime.expire(state)
    before = tables(net, state)
    sim = Simulation(net, state)
    sim.source = source
    results, warning = [], ""
    if net.layer2_loop_links():
        warning = LOOP_TEXT
    else:
        for number in range(1, count + 1):
            sim.request, sim.failure, sim.error, sim.answered = number, None, None, False
            sim.last_hop = None
            state["time"] += 1
            net.set_phases(runtime.phases(state, net))
            try:
                if not net.devices[source]["power"]:
                    sim.fail(source, "power_off", f"{net.name(source)} is powered off.",
                             ipv4.packet("", destination, "echo-request", number))
                else:
                    ipv4.originate(sim, source, ipv4.packet("", destination, "echo-request", number), iface)
                    sim.run()
            except LimitReached:
                warning = "The simulation reached its event limit and was stopped."
                results.append({"seq": number, "ok": False, "code": "limit", "leg": "request",
                                "explanation": warning, "host_message": "Request timed out."})
                break
            failure = sim.failure or {}
            explanation = ""
            if not sim.answered:
                explanation = failure.get("text") or arp.explain_loss(sim)
                if failure.get("leg") == "reply":
                    explanation = f"The request arrived, but the return path failed. {explanation}"
            results.append({"seq": number, "ok": sim.answered,
                            "code": "" if sim.answered else failure.get("code", "no_reply"),
                            "leg": "" if sim.answered else failure.get("leg", "request"),
                            "explanation": explanation, "host_message": _host_message(sim, sim.answered)})
    received = sum(r["ok"] for r in results)
    return {
        "results": results, "events": sim.events, "warning": warning,
        "sent": len(results), "received": received, "success": bool(results) and received == len(results),
        "before": before, "after": tables(net, state),
    }, state
