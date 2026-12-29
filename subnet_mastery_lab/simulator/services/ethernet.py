"""Layer 2 switching: classify into a VLAN, learn, then forward, filter or flood."""

BROADCAST = "ff:ff:ff:ff:ff:ff"


def frame(src, dst, kind, body):
    return {"src": src, "dst": dst, "type": kind, "body": body, "tag": None, "vlan": None}


def table_key(vlan, mac):
    return f"{vlan}/{mac}"


def _learn(sim, switch, number, port, data):
    table = sim.state["mac"].setdefault(switch, {})
    key = table_key(number, data["src"])
    known = table.get(key)
    table[key] = {"mac": data["src"], "vlan": number, "port": port, "at": sim.state["time"]}
    if not known or known["port"] != port:
        verb = "learns" if not known else "moves"
        where = f" in VLAN {number}" if sim.vlan_aware else ""
        sim.emit(switch, "learn", f"{sim.net.name(switch)} {verb} {data['src']} on {port}{where}.",
                 frame=data, ingress=port,
                 learn={"table": "mac", "device": switch, "key": data["src"], "port": port, "vlan": number})


def receive(sim, switch, ingress, data):
    net, name = sim.net, sim.net.name(switch)
    phase = net.phase(switch, ingress)
    if phase in ("blocking", "listening"):
        sim.emit(switch, "drop", f"{name} {ingress} is {phase} (spanning tree), so the frame is discarded.",
                 frame=data, ingress=ingress)
        return
    number, why = net.classify(switch, ingress, data["tag"])
    if number is None:
        sim.emit(switch, "drop", f"{name} discards the frame: {why}.", frame=data, ingress=ingress)
        return
    arrived = dict(data, vlan=number)
    if sim.vlan_aware:
        how = (f"its 802.1Q tag" if data["tag"] is not None
               else "the access port" if net.interfaces[(switch, ingress)]["mode"] == "access"
               else "the trunk's native VLAN")
        sim.emit(switch, "vlan", f"{name} places the frame in VLAN {number}, taken from {how}.",
                 frame=arrived, ingress=ingress)
    _learn(sim, switch, number, ingress, arrived)
    if phase == "learning":
        sim.emit(switch, "drop", f"{name} {ingress} is learning (spanning tree): it notes the address but does "
                                 "not forward yet.", frame=arrived, ingress=ingress)
        return
    _switch(sim, switch, number, ingress, arrived)


def from_svi(sim, switch, number, data, text, action="send", before=None):
    """A frame the multilayer switch itself creates inside a VLAN."""
    data = dict(data, vlan=number)
    sim.emit(switch, action, text, frame=data, before=before, vlan=number)
    _switch(sim, switch, number, "", data)


def _svi(sim, switch, number):
    name = f"Vlan{number}"
    return name if name in sim.net.l3(switch) and sim.net.l3_up(switch, name) else None


def _switch(sim, switch, number, ingress, data):
    """Forward a classified frame. ``ingress`` is "" for the switch's own SVI."""
    net, name = sim.net, sim.net.name(switch)
    svi = _svi(sim, switch, number) if ingress else None
    if svi and data["dst"] == net.l3(switch)[svi]["mac"]:
        sim.deliver_to(switch, svi, data)
        return
    ports, excluded = [], []
    for item in net.devices[switch]["interfaces"]:
        port = item["name"]
        if port == ingress or not net.switchport(switch, port) or not net.up(switch, port):
            continue
        ok, result = net.egress(switch, port, number)
        if not ok:
            excluded.append(f"{port} ({result.split(' belongs to ')[-1] if 'belongs' in result else 'not allowed'})")
        elif not net.forwarding(switch, port):
            excluded.append(f"{port} ({net.phase(switch, port)})")
        else:
            ports.append((port, result))

    entry = sim.state["mac"].get(switch, {}).get(table_key(number, data["dst"]))
    if data["dst"] != BROADCAST and entry:
        if entry["port"] == ingress:
            sim.emit(switch, "filter", f"{name} filters the frame: the destination is on the port it "
                                       "arrived on.", frame=data, ingress=ingress)
            return
        chosen = [p for p in ports if p[0] == entry["port"]]
        if chosen:
            _send(sim, switch, number, ingress, data, *chosen[0],
                  f"{name} knows the destination is on {entry['port']} and forwards only there.", "forward")
            return
    why = "a broadcast" if data["dst"] == BROADCAST else "an unknown unicast destination"
    if excluded and sim.vlan_aware:
        sim.emit(switch, "filter", f"{name} keeps the VLAN {number} frame off {', '.join(excluded[:6])}"
                                   f"{' and others' if len(excluded) > 6 else ''}.", frame=data, ingress=ingress)
    if not ports and not svi:
        sim.emit(switch, "drop", f"{name} has no other working port for {why}"
                                 f"{f' in VLAN {number}' if sim.vlan_aware else ''}.", frame=data, ingress=ingress)
    back = f" (never back out of {ingress})" if ingress else ""
    for port, tag in ports:
        _send(sim, switch, number, ingress, data, port, tag, f"{name} floods {why} out of {port}{back}.", "flood")
    if svi and data["dst"] == BROADCAST:
        sim.deliver_to(switch, svi, data)


def _send(sim, switch, number, ingress, data, port, tag, text, action):
    out = dict(data, tag=tag)
    # An SVI's frame has no wire form yet, so only a change from a received frame is shown.
    if ingress and tag != data["tag"] or not ingress and tag is not None:
        name = sim.net.name(switch)
        if tag is None:
            sim.emit(switch, "untag", f"{name} removes the VLAN {number} tag before sending out of {port}.",
                     frame=out, before=data, egress=port, vlan=number)
        else:
            sim.emit(switch, "tag", f"{name} inserts an 802.1Q tag for VLAN {number} before sending out of "
                                    f"{port}.", frame=out, before=dict(data, tag=None), egress=port, vlan=number)
    sim.transmit(switch, port, out, text, action)
