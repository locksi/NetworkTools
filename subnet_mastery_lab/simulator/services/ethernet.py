"""Layer 2 switching: learn the source, then forward, filter or flood."""

BROADCAST = "ff:ff:ff:ff:ff:ff"


def frame(src, dst, kind, body):
    return {"src": src, "dst": dst, "type": kind, "body": body}


def receive(sim, switch, ingress, data):
    net, name = sim.net, sim.net.name(switch)
    table = sim.state["mac"].setdefault(switch, {})
    known = table.get(data["src"])
    table[data["src"]] = {"port": ingress, "at": sim.state["time"]}
    if not known or known["port"] != ingress:
        verb = "learns" if not known else "moves"
        sim.emit(switch, "learn", f"{name} {verb} {data['src']} on {ingress}.", frame=data, ingress=ingress,
                 learn={"table": "mac", "device": switch, "key": data["src"], "port": ingress})

    others = [i["name"] for i in net.devices[switch]["interfaces"]
              if i["name"] != ingress and net.up(switch, i["name"])]
    entry = table.get(data["dst"])
    if data["dst"] != BROADCAST and entry and net.up(switch, entry["port"]):
        if entry["port"] == ingress:
            sim.emit(switch, "filter", f"{name} filters the frame: the destination is on the port it "
                                       "arrived on.", frame=data, ingress=ingress)
        else:
            sim.transmit(switch, entry["port"], data,
                         f"{name} knows the destination is on {entry['port']} and forwards only there.",
                         "forward")
        return
    why = "a broadcast" if data["dst"] == BROADCAST else "an unknown unicast destination"
    if not others:
        sim.emit(switch, "drop", f"{name} has no other working port for {why}.", frame=data, ingress=ingress)
    for port in others:
        sim.transmit(switch, port, data, f"{name} floods {why} out of {port} (never back out of {ingress}).",
                     "flood")
