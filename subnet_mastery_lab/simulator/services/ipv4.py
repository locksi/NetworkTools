"""IPv4 forwarding and the ICMP messages this simulator supports."""

import ipaddress

from . import arp, ethernet

TTL = 64


def packet(src, dst, icmp_type, seq, ttl=TTL, code=""):
    return {"src": src, "dst": dst, "ttl": ttl, "icmp": {"type": icmp_type, "seq": seq, "code": code}}


def label(data):
    icmp = data["icmp"]
    return {"echo-request": "ICMP echo request", "echo-reply": "ICMP echo reply",
            "unreachable": f"ICMP destination unreachable ({icmp['code']})",
            "time-exceeded": "ICMP time exceeded"}[icmp["type"]]


def put_on_wire(sim, device, port, next_mac, next_hop, data):
    mine = sim.net.l3(device)[port]["mac"]
    sim.last_hop = (device, port, next_hop)
    via = "" if next_hop == data["dst"] else f" by way of {next_hop}"
    data = dict(data)
    previous = data.pop("_previous", None)     # the frame a router received, for comparison
    sim.send_frame(device, port, ethernet.frame(mine, next_mac, "ipv4", data),
                   f"{sim.net.name(device)} sends the {label(data)} for {data['dst']}{via} out of {port}.",
                   before=previous)


def _no_route(sim, device, destination):
    """Why a host or router has nowhere to send a packet."""
    net, item = sim.net, sim.net.devices[device]
    name = item["name"]
    if not item["power"]:
        return "power_off", f"{name} is powered off."
    if net.kind(device).routes:
        return "no_route", f"{name} has no route to {destination}."
    configured = [i for i in item["interfaces"] if i.get("ip")]
    if not configured:
        return "no_ip", f"{name} has no IPv4 address configured."
    if not list(net.connected(device)):
        from .network import STATE_TEXT
        states = ", ".join(f"{i['name']} is {STATE_TEXT[net.state(device, i['name'])]}" for i in configured)
        return "interface_down", f"{name} has no working interface: {states}."
    if not item.get("gateway"):
        return "no_gateway", (f"{destination} is not on {name}'s local network and {name} has no default "
                              "gateway.")
    return "gateway_not_local", (f"{name}'s default gateway {item['gateway']} is not on its local network, "
                                 "so it cannot be used.")


def originate(sim, device, data, only_iface=None):
    """A host or router sends a packet of its own."""
    net, name = sim.net, sim.net.name(device)
    destination = data["dst"]
    if destination in net.addresses(device):
        data["src"] = data["src"] or destination  # a device pinging itself
        deliver(sim, device, data)
        return
    route = net.lookup(device, destination, only_iface)
    if not route:
        code, text = _no_route(sim, device, destination)
        sim.emit(device, "drop", f"{name} cannot send: {text}")
        sim.fail(device, code, text, data)
        if device == sim.source and data["icmp"]["type"] == "echo-request":
            sim.error = {"type": "no-route", "from": ""}
        return
    port = route["iface"]
    if not data["src"]:
        data["src"] = net.l3(device)[port]["ip"]
    if route["source"] == "connected":
        network = ipaddress.IPv4Network(route["prefix"])
        if network.prefixlen <= 30 and destination in (str(network.network_address),
                                                       str(network.broadcast_address)):
            text = f"{destination} is the network or broadcast address of {network}; that ping is not supported."
            sim.emit(device, "drop", text)
            sim.fail(device, "broadcast", text, data)
            return
        sim.emit(device, "route", f"{name} determines that {destination} is on its local network "
                                  f"{route['prefix']}, so the next hop is the destination itself.")
        arp.send(sim, device, port, destination, data)
    else:
        what = "its default gateway" if net.kind(device).is_host else "the next hop"
        lead = ("determines that the destination is outside its local subnet" if net.kind(device).is_host
                else f"selects {route['source']} route {route['prefix']}")
        sim.emit(device, "route", f"{name} {lead}, so it uses {what} {route['next_hop']} on {port}.")
        arp.send(sim, device, port, route["next_hop"], data)


def send_error(sim, device, offending, icmp_type, code=""):
    """Tell the sender a packet was dropped. Errors never cause further errors."""
    if offending["icmp"]["type"] not in ("echo-request", "echo-reply"):
        return
    message = packet("", offending["src"], icmp_type, offending["icmp"]["seq"], code=code)
    originate(sim, device, message)


def deliver(sim, device, data):
    name, kind = sim.net.name(device), data["icmp"]["type"]
    if kind == "echo-request":
        sim.emit(device, "receive", f"{name} receives the ICMP echo request and generates an echo reply.")
        originate(sim, device, packet(data["dst"], data["src"], "echo-reply", data["icmp"]["seq"]))
    elif kind == "echo-reply":
        sim.emit(device, "receive", f"{name} receives the ICMP echo reply from {data['src']}.")
        if device == sim.source and data["icmp"]["seq"] == sim.request:
            sim.answered = True
    else:
        sim.emit(device, "receive", f"{name} receives {label(data)} from {data['src']}.")
        if device == sim.source:
            sim.error = {"type": kind, "from": data["src"], "code": data["icmp"]["code"]}


def receive(sim, device, ingress, frame):
    net, name = sim.net, sim.net.name(device)
    data = dict(frame["body"])
    data.pop("_previous", None)
    if data["dst"] in net.addresses(device):
        deliver(sim, device, data)
        return
    if not net.routes_ip(device):
        why = ("IP routing is disabled, so it does not forward between networks" if net.kind(device).routes
               else "a host does not forward")
        sim.emit(device, "drop", f"{name} is not the destination and {why}.", frame=frame, ingress=ingress)
        sim.fail(device, "routing_disabled" if net.kind(device).routes else "not_forwarder",
                 f"{name} received a packet for {data['dst']}, which is not its address; {why}.", data)
        return
    if frame["dst"] == ethernet.BROADCAST:
        return
    data["ttl"] -= 1
    if data["ttl"] <= 0:
        sim.emit(device, "drop", f"{name} decrements the TTL to 0 and discards the packet.",
                 frame=frame, ingress=ingress)
        sim.fail(device, "ttl_expired", f"The TTL ran out at {name}. This usually means routers are "
                                        "pointing at each other in a loop.", data)
        send_error(sim, device, data, "time-exceeded")
        return
    route = net.lookup(device, data["dst"])
    if not route:
        sim.emit(device, "drop", f"{name} has no route to {data['dst']} and discards the packet.",
                 frame=frame, ingress=ingress)
        sim.fail(device, "no_route", f"{name} has no route to {data['dst']}.", data)
        send_error(sim, device, data, "unreachable", "network")
        return
    hop = route["next_hop"] or data["dst"]
    chosen = (f"selects the connected network {route['prefix']}" if route["source"] == "connected"
              else f"selects {route['source']} route {route['prefix']} via {hop} (longest match)")
    sim.emit(device, "route", f"{name} {chosen} and decrements the TTL to {data['ttl']}.",
             frame=ethernet.frame(frame["src"], frame["dst"], "ipv4", data), ingress=ingress,
             egress=route["iface"])
    arp.send(sim, device, route["iface"], hop, dict(data, _previous=frame))
