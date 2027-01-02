"""The simulated backend: the interface any future emulation backend must also offer.

``analyse(document, state)`` describes the network; ``ping(...)`` runs traffic
through it. Nothing here touches real interfaces or sends real packets.
"""

from . import arp, channels, diagnostics, ipv4, runtime, stp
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


TOLD = ("err-disabled", "suspended", "standalone", "bundled", "down")     # most telling member state first


def _membership(net, cable):
    """(port-channel, member state) of a cable, taking the more telling of its two ends."""
    found = []
    for device, port in cable:
        group = net.interfaces[(device, port)].get("channel")
        channel = net.channels.get((device, channels.name_of(group["group"]))) if group else None
        if channel:
            member = next(m for m in channel["members"] if m["port"] == port)
            found.append((TOLD.index(member["state"]), channel["name"]))
    return (found[0][1], TOLD[min(found)[0]]) if found else ("", "")


def _link(net, index, link, loops):
    cable = (tuple(link["a"]), tuple(link["b"]))
    a, b = ((device, net.logical(device, port)) for device, port in cable)
    status = "up" if net.up(*a) else "down"
    channel, member = _membership(net, cable)
    held = [port for port, end in zip(cable, (a, b)) if net.up(*end) and net.phase(*end) != "forwarding"]
    entry = {"status": status, "note": status, "kind": "", "vlans": [], "label": "", "native": None,
             "allowed": "", "blocked": [list(end) for end in held], "channel": channel, "member": member}
    if index in loops:
        entry.update(status="warning", note="layer 2 loop")
    elif status == "up" and held:
        phase = net.phase(held[0][0], net.logical(*held[0]))
        entry.update(status="blocked" if phase == "blocking" else "converging", note=f"{phase} (spanning tree)")
    elif member in ("suspended", "err-disabled"):
        entry["note"] = f"{member} (EtherChannel)"
    ends = [end for end in (a, b) if net.switchport(*end)]
    if not ends:
        return entry
    trunks = [end for end in ends if net.settings(*end)["mode"] == "trunk"]
    item = net.settings(*(trunks or ends)[0])
    if trunks:
        carried = [v["id"] for v in net.devices[trunks[0][0]]["vlans"] if net.egress(*trunks[0], v["id"])[0]]
        entry.update(kind="trunk", vlans=carried, native=item["native"], allowed=item["allowed"],
                     label=f"trunk · native {item['native']} · allowed {item['allowed']}")
        natives = [net.settings(*end)["native"] for end in ends]
        if len(ends) == 2 and len(trunks) == 1:
            entry.update(kind="mismatch", label="mode mismatch: trunk to access")
        elif len(trunks) == 2 and natives[0] != natives[1]:
            entry.update(label=f"trunk · native mismatch {natives[0]}/{natives[1]}")
    else:
        entry.update(kind="access", vlans=[item["vlan"]], label=f"access VLAN {item['vlan']}")
    return entry


def _by_device(items):
    """{device: {name: value}} from {(device, name): value}."""
    out = {}
    for (device, name), value in items:
        out.setdefault(device, {})[name] = value
    return out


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
                       | {name: net.state(d, name) for device, name in net.channels if device == d}
                       for d in net.devices},
        "channels": _by_device(net.channels.items()),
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


def _control(net, n, round_number, sender, receiver, action, protocol, text, destination, pdu):
    """One frame of control traffic as an event. On a port-channel it takes the first bundled cable."""
    (device, name), egress = sender, net.ports(*sender)[0]
    ingress = net.peers[(device, egress)][1] if net.peer(*sender) == receiver else net.ports(*receiver)[0]
    return {
        "n": n, "request": round_number, "device": device, "peer": receiver[0], "egress": egress,
        "ingress": ingress, "action": action, "learn": None, "protocol": protocol, "vlan": None, "text": text,
        "src_mac": "", "dst_mac": destination, "src_ip": "", "dst_ip": "", "ttl": None, "before": None,
        "pdu": {"src_mac": net.interfaces[(device, egress)]["mac"], "dst_mac": destination, **pdu},
        "channel": name if name != egress else "",
    }


def bpdus(document):
    """The BPDU exchange that produced the current tree, as playable events."""
    net = Network(document)
    events = []
    for n, item in enumerate(net.stp["bpdus"], start=1):
        sender, receiver = (item["from"], item["port"]), (item["to"], item["ingress"])
        text = (f"Round {item['round']}: {net.name(item['from'])} {item['port']} tells "
                f"{net.name(item['to'])}: root {item['root']}, cost {item['cost']}.")
        events.append(_control(net, n, item["round"], sender, receiver, "bpdu", "BPDU", text, "01:80:c2:00:00:00", {
            "ethertype": "802.3 length + LLC", "tag": None,
            "bpdu": {k: item[k] for k in ("root", "cost", "bridge", "port_id")}}))
    return events


def _remark(n, round_number, device, port, action, protocol, text, **extra):
    """Something worth saying that is not a frame."""
    return {"n": n, "request": round_number, "device": device, "peer": None, "egress": port, "ingress": "",
            "action": action, "learn": None, "protocol": protocol, "vlan": None, "text": text, "src_mac": "",
            "dst_mac": "", "src_ip": "", "dst_ip": "", "ttl": None, "before": None, "pdu": None, "channel": "",
            **extra}


def _lacp_text(net, sender, receiver, pdu):
    state, who = pdu["actor"]["state"], f"{net.name(sender[0])} {sender[1]}"
    if "distributing" in state:
        return f"{who} sees that {net.name(receiver[0])} is ready too, and starts to send and receive on this cable."
    if "synchronization" in state:
        return f"{who} has heard {net.name(receiver[0])} {receiver[1]} and answers that this cable can join the channel."
    if "defaulted" in state:
        return f"{who} is active and speaks first: system {pdu['actor']['system']}, key {pdu['actor']['key']}."
    return f"{who} has heard {net.name(receiver[0])} {receiver[1]}, but this cable cannot join the channel."


def lacpdus(document):
    """The LACP exchange on every cable and what each port concludes, as playable events."""
    net = Network(document)
    events, rounds = [], channels.exchange(net)[0]
    for number, sent in enumerate(rounds, start=1):
        for sender, pdu in sent:
            receiver = net.peers[sender]
            event = _control(net, len(events) + 1, number, sender, receiver, "lacpdu", "LACP",
                             _lacp_text(net, sender, receiver, pdu), "01:80:c2:00:00:02",
                             {"ethertype": "0x8809", "tag": None, "lacp": pdu})
            events.append(event)
    last, members, told = len(rounds) + 1, _by_device(net.channels.items()), set()
    for device, found in members.items():
        for name, channel in found.items():
            for member in channel["members"]:
                port, far = member["port"], net.peers.get((device, member["port"]))
                if "both ends are passive" in member["why"] and (device, port) not in told:
                    told |= {(device, port), far}
                    events.append(_remark(
                        len(events) + 1, last, device, port, "silent", "LACP",
                        f"{net.name(device)} {port} and {net.name(far[0])} {far[1]} are both passive. Each waits for "
                        "the other to speak first, so no LACPDU is ever sent."))
    for device, found in members.items():
        for name, channel in found.items():
            for member in channel["members"]:
                how = " Mode on does not negotiate: no LACPDU is sent." if member["mode"] == "on" else ""
                result = (f"is bundled in {name}." if member["state"] == channels.BUNDLED
                          else f"is {member['state']} in {name}: {member['why']}.")
                events.append(_remark(len(events) + 1, last, device, member["port"], "lacp-state", "LACP",
                                      f"{net.name(device)} {member['port']} {result}{how}", state=member["state"],
                                      channel=name))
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


def ping(document, state, source, destination, count=1, iface=None, ttl=ipv4.TTL):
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
                    ipv4.originate(sim, source, ipv4.packet("", destination, "echo-request", number, ttl), iface)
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
