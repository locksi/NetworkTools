"""The simulated backend: the interface any future emulation backend must also offer.

``analyse(document, state)`` describes the network; ``ping(...)`` runs traffic
through it. Nothing here touches real interfaces or sends real packets.
"""

from . import arp, ipv4, runtime
from .engine import LimitReached, Simulation
from .network import STATE_TEXT, Network
from .topology import TopologyError, address

MAX_COUNT = 5
LOOP_TEXT = ("These switches are cabled in a loop. Spanning Tree Protocol is not simulated, so a broadcast "
             "would circulate for ever. Remove one of the highlighted cables.")


def tables(net, state):
    out = {}
    for device_id in net.devices:
        kind = net.kind(device_id)
        entry = {}
        if kind.bridges:
            entry["mac"] = [{"mac": mac, "port": e["port"]}
                            for mac, e in sorted(state["mac"].get(device_id, {}).items(),
                                                 key=lambda kv: kv[1]["port"])]
        else:
            entry["arp"] = [{"ip": ip, "mac": e["mac"], "port": e["port"]}
                            for ip, e in sorted(state["arp"].get(device_id, {}).items())]
            entry["routes"] = net.routes(device_id)
        out[device_id] = entry
    return out


def analyse(document, state=None):
    net = Network(document)
    state = runtime.reconcile(state, net)
    loops = net.layer2_loop_links()
    links = []
    for index, link in enumerate(document["links"]):
        a, b = link["a"], link["b"]
        status = "up" if net.up(*a) else "down"
        links.append({"status": "warning" if index in loops else status,
                      "note": "layer 2 loop" if index in loops else status})
    return {
        "links": links,
        "interfaces": {d: {i["name"]: net.state(d, i["name"]) for i in net.devices[d]["interfaces"]}
                       for d in net.devices},
        "state_text": STATE_TEXT,
        "tables": tables(net, state),
        "warnings": [LOOP_TEXT] if loops else [],
        "clock": state["time"],
    }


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
    if net.kind(source).bridges:
        raise TopologyError("A switch has no IP address in this simulator, so it cannot send a ping.")
    destination = address(destination, "Destination")
    if not destination:
        raise TopologyError("Enter the destination IPv4 address.")
    if not isinstance(count, int) or not 1 <= count <= MAX_COUNT:
        raise TopologyError(f"Send between 1 and {MAX_COUNT} requests.")
    iface = iface or None
    if iface and (source, iface) not in net.interfaces:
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
