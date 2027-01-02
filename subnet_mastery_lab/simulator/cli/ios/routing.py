"""Static routes, the routing table, and tagged subinterfaces."""

import ipaddress

from .. import args, names, outcomes
from ..executor import Refused
from . import CONFIG, ROUTERS, ROUTING, SHOW, SUBIF, ios

GROUP = "Routing"
IP = {"ip": "Global IP configuration subcommands"}
SHOW_IP = {"show": "Show running system information", "ip": "IP information", "route": "IP routing table",
           "static": "Static routes", "connected": "Connected"}


def _full(name):
    return names.long(name)


# --- 802.1Q on subinterfaces ------------------------------------------------------------

def _subinterface(ctx):
    target = ctx.session.targets[0]
    return next(s for s in ctx.device["subinterfaces"] if f"{s['parent']}.{s['number']}" == target)


def _explain_encapsulation(ctx, match):
    name = ctx.session.targets[0]
    item = _subinterface(ctx)
    problem = ctx.net.l3_problem(ctx.device["id"], name)
    if item["vlan"] is None:
        return [f"{_full(name)} now belongs to no VLAN and stays down until it is given one."]
    tag = "without a tag, because it is the native VLAN" if item["native"] else f"tagged for VLAN {item['vlan']}"
    points = [f"{_full(name)} now sends and receives frames {tag}."]
    return points + ([f"It is down: {problem}."] if problem else
                     [] if item["ip"] else ["It still needs an IP address."])


@ios("encapsulation", "encapsulation dot1q <vlan> [native]", no="encapsulation dot1q [<vlan>] [native]", modes=(SUBIF,),
     devices=ROUTERS, group=GROUP, args={"vlan": args.vlan_id("IEEE 802.1Q VLAN ID")},
     words={"encapsulation": "Set encapsulation type for an interface", "dot1q": "IEEE 802.1Q Virtual LAN",
            "native": "Make this as native vlan"},
     summary="Connect a subinterface to one VLAN of a trunk",
     details="Each subinterface handles one VLAN. With native, its frames have no tag; the switch must use the same "
             "native VLAN. The subinterface number need not equal the VLAN, but it helps the reader.",
     objective="Route between VLANs with one router port",
     examples=[("encapsulation dot1Q 10", "This subinterface handles VLAN 10"),
               ("encapsulation dot1Q 99 native", "VLAN 99 is carried untagged")],
     mistakes=[("Entering it on GigabitEthernet0/0 itself", "Create a subinterface first: interface gi0/0.10"),
               ("A VLAN that differs from the one on the switch", "The router and the hosts then never hear each other"),
               ("An access port at the switch end", "The port to the router must be a trunk")],
     verify=["show ip interface brief", "show ip route connected"], topics=("cli16",), lab="cli-router-on-a-stick",
     explain=_explain_encapsulation)
def encapsulation(ctx, a):
    item = _subinterface(ctx)
    label = _full(ctx.session.targets[0])
    if a.negated:
        if a.get("vlan") not in (None, item["vlan"]):
            raise Refused(f"% VLAN {a['vlan']} is not configured on {label}",
                          reason=f"{label} uses VLAN {item['vlan'] or 'none'}, so there is nothing to remove.")
        item.update(vlan=None, native=False)
    else:
        _check_vlan(ctx, item, a["vlan"], a.has("native"))
        item.update(vlan=a["vlan"], native=a.has("native"))
    ctx.change(links=True)


def _check_vlan(ctx, item, vlan, native):
    for other in ctx.device["subinterfaces"]:
        if other is item or other["parent"] != item["parent"]:
            continue
        name = f"{_full(other['parent'])}.{other['number']}"
        if other["vlan"] == vlan:
            raise Refused("%Configuration of multiple subinterfaces of the same main",
                          f"interface with the same VID ({vlan}) is not permitted.",
                          f"This VID is already configured on {name}.",
                          reason=f"Frames tagged {vlan} can go to only one subinterface, and {name} already takes them.")
        if native and other["native"]:
            raise Refused(f"% The native VLAN is already configured on {name}.",
                          reason="A trunk has one native VLAN, so only one subinterface can be native.")


# --- turning routing on and off -----------------------------------------------------------

def _explain_routing(ctx, match):
    if match.negated:
        return [f"{ctx.device['name']} still answers on its own addresses, but passes nothing from one network to "
                "another and uses none of its static routes."]
    networks = ", ".join(str(n) for _, n in ctx.net.connected(ctx.device["id"]))
    return [f"{ctx.device['name']} now forwards packets between its networks{f': {networks}' if networks else ''}."]


@ios("ip.routing", "ip routing", no="ip routing", modes=(CONFIG,), devices=ROUTING, group=GROUP,
     words={**IP, "routing": "Enable IP routing"}, summary="Let the device forward packets between networks",
     details="On by default on a router and off on a layer 3 switch. Without it the device is only a host on each of "
             "its networks.",
     objective="Turn a layer 3 switch into a router for its VLANs",
     examples=[("ip routing", "VLAN interfaces can now reach each other's networks"),
               ("no ip routing", "Forwarding stops; the addresses still answer")],
     mistakes=[("Creating VLAN interfaces but forgetting ip routing", "Each gateway answers a ping, yet no VLAN "
                                                                      "reaches another")],
     verify=["show ip route"], topics=("cli17",), lab="cli-multilayer", explain=_explain_routing)
def ip_routing(ctx, a):
    ctx.device["ip_routing"] = not a.negated
    ctx.change()


# --- static routes ------------------------------------------------------------------------

NETWORK = args.address("Destination prefix", "network", usable=False)
MASK = args.mask("Destination prefix mask")
HOP = args.address("Forwarding router's address", "next_hop")
ROUTE_ARGS = {"network": NETWORK, "mask": MASK, "next_hop": HOP}
ROUTE_WORDS = {**IP, "route": "Establish static routes"}


def _prefix(a):
    """The destination as the document writes it. A route names a network, never one of its hosts."""
    given, length = ipaddress.IPv4Address(a["network"]), a["mask"]
    network = ipaddress.IPv4Network(f"{given}/{length}", strict=False)
    if network.network_address != given:
        raise Refused("%Inconsistent address and mask", outcome=outcomes.VALUE,
                      reason=f"{given} is an address inside the network {network}. A route names the network itself: "
                             f"{network.network_address} {network.netmask}." if length else
                      "The mask 0.0.0.0 belongs only to the default route, 0.0.0.0 0.0.0.0.")
    if length and (given.is_multicast or given.is_loopback or given.is_reserved):
        raise Refused("%Invalid destination prefix", outcome=outcomes.VALUE,
                      reason=f"{network} is not a range that packets are routed to.")
    return str(network)


def _explain_route(ctx, match):
    prefix = str(ipaddress.IPv4Network((match["network"], match["mask"])))
    if match.negated:
        left = [r for r in ctx.net.routes(ctx.device["id"]) if r["prefix"] == prefix and r["active"]]
        return [f"{prefix} is still reached by another route, {_way(left[0])}." if left else
                f"Packets for {prefix} now use a less specific route, or are dropped if there is none."]
    route = next(r for r in ctx.net.routes(ctx.device["id"])
                 if r["prefix"] == prefix and r["next_hop"] == match["next_hop"])
    what = "Packets that match no other route" if prefix == "0.0.0.0/0" else f"Packets for {prefix}"
    if not route["active"]:
        return [f"The route is kept but not used now: {route['why']}."]
    return [f"{what} now go {_way(route)}.", "Replies need a route back at the other end as well."]


def _way(route):
    out = f"out of {_full(route['iface'])}"
    return f"to {route['next_hop']}, {out}" if route["next_hop"] else f"straight {out}"


@ios("ip.route", "ip route <network> <mask> <next_hop>", no="ip route <network> <mask> [<next_hop>]", modes=(CONFIG,),
     devices=ROUTING, group=GROUP, args=ROUTE_ARGS, words=ROUTE_WORDS,
     summary="Tell the device which neighbour leads to a network",
     details="The next hop is the neighbour's address on a network this device is connected to. 0.0.0.0 0.0.0.0 is the "
             "default route, used when nothing more specific matches. The longest matching mask always wins. The "
             "simulator does not look a next hop up in other routes.",
     objective="Reach networks that are not connected to this device",
     examples=[("ip route 10.2.0.0 255.255.255.0 10.9.0.2", "10.2.0.0/24 is behind 10.9.0.2"),
               ("ip route 0.0.0.0 0.0.0.0 10.9.0.2", "Everything else goes to 10.9.0.2"),
               ("no ip route 10.2.0.0 255.255.255.0 10.9.0.2", "Removes that route")],
     mistakes=[("%Inconsistent address and mask", "A host address was given: use the network address, 10.2.0.0 and not "
                                                  "10.2.0.10"),
               ("Writing /24 or a wildcard mask such as 0.0.0.255", "Use the subnet mask, 255.255.255.0"),
               ("Using an address of this device as the next hop", "Use the neighbour's address on the shared network"),
               ("Adding the route at one end only", "Replies need a route back")],
     verify=["show ip route", "ping 10.2.0.10"], topics=("cli15",), lab="cli-static-routes", explain=_explain_route)
def ip_route(ctx, a):
    prefix, hop, routes = _prefix(a), a.get("next_hop"), ctx.device["routes"]
    if a.negated:
        kept = [r for r in routes if r["prefix"] != prefix or hop not in (None, r["next_hop"])]
        if len(kept) == len(routes):
            raise Refused("%No matching route to delete",
                          reason="No configured route has this network, mask and next hop. show running-config lists them.")
        ctx.device["routes"] = kept
    else:
        if any(hop == i["ip"] for i in ctx.net.l3(ctx.device["id"]).values()):
            raise Refused("%Invalid next hop address (it's this router)", outcome=outcomes.VALUE,
                          reason=f"{hop} is an address of {ctx.device['name']} itself. Give the address of the neighbour.")
        routes.append({"prefix": prefix, "next_hop": hop})
    ctx.change()


NO_EXIT = ("The simulator holds static routes by next hop address only. Give the neighbour's address, which is also the "
           "better choice on Ethernet.")
NO_DISTANCE = "Administrative distance, and so a floating backup route, is not simulated. Leave the number out."


@ios("ip.route.exit", ["ip route <network> <mask> <exit> [<next_hop>]", "ip route <network> <mask> <next_hop> <distance>"],
     modes=(CONFIG,), devices=ROUTING, group=GROUP, hidden=True, words=ROUTE_WORDS,
     args={**ROUTE_ARGS, "exit": args.quiet(args.interface("Outgoing interface", "exit")),
           "distance": args.quiet(args.number(1, 255, "Distance metric for this route", "distance"))},
     summary="Forms of ip route that are not simulated")
def ip_route_other(ctx, a):
    what = "an outgoing interface" if a.get("exit") else "a distance"
    raise Refused(f"% A route with {what} is not available in this simulator.",
                  reason=NO_EXIT if a.get("exit") else NO_DISTANCE, outcome=outcomes.UNMODELLED)


def _explain_gateway(ctx, match):
    gateway = ctx.device.get("gateway")
    if not gateway:
        return [f"{ctx.device['name']} can now be managed only from its own network."]
    return [f"{ctx.device['name']} sends its own replies for other networks to {gateway}. Traffic of the hosts on its "
            "ports is not affected."]


@ios("ip.default.gateway", "ip default-gateway <gateway>", no="ip default-gateway [<gateway>]", modes=(CONFIG,),
     devices=("switch",), group=GROUP, args={"gateway": args.address("IP address of default gateway", "gateway")},
     words={**IP, "default-gateway": "Specify default gateway (if not routing IP)"},
     summary="Give a layer 2 switch a way to other networks",
     details="Only for the switch's own management traffic. It works together with an address on a VLAN interface.",
     objective="Manage a switch from another network",
     examples=[("ip default-gateway 192.168.1.1", "The switch answers managers on other networks through 192.168.1.1")],
     mistakes=[("Expecting it to help the hosts", "Each host has its own default gateway"),
               ("Using it on a router", "A device that routes needs ip route 0.0.0.0 0.0.0.0 and a next hop")],
     verify=["show ip route", "show running-config | include gateway"], topics=("cli10",), lab="cli-management",
     explain=_explain_gateway)
def default_gateway(ctx, a):
    if a.negated:
        if a.get("gateway") not in (None, ctx.device.get("gateway")):
            raise Refused("% That is not the default gateway",
                          reason=f"The default gateway is {ctx.device.get('gateway') or 'not set'}.")
        ctx.device.pop("gateway", None)
    else:
        ctx.device["gateway"] = a["gateway"]
    ctx.change()


@ios("ip.default.gateway.routing", "ip default-gateway <gateway>", modes=(CONFIG,), devices=ROUTING, group=GROUP,
     args={"gateway": args.quiet(args.address("IP address of default gateway", "gateway"))}, words=IP, hidden=True,
     summary="Not used by a device that routes")
def default_gateway_routing(ctx, a):
    raise Refused("% ip default-gateway is for devices that do not route.", outcome=outcomes.DEVICE,
                  reason=f"This device needs a default route instead: ip route 0.0.0.0 0.0.0.0 {a['gateway']}.")


# --- the routing table --------------------------------------------------------------------

LEGEND = "Codes: L - local, C - connected, S - static, * - candidate default"


def _table(ctx):
    """{network: (code, [how])} of the routes in use, with the device's own addresses as IOS lists them."""
    net, device, table = ctx.net, ctx.device["id"], {}
    for route in net.routes(device):
        if not route["active"]:
            continue
        network = ipaddress.IPv4Network(route["prefix"])
        if route["source"] == "connected":
            table[network] = ("C", [f"is directly connected, {_full(route['iface'])}"])
        elif table.get(network, ("S",))[0] != "C":      # a connected network wins over a static route to it
            code = "S" if network.prefixlen else "S*"
            table.setdefault(network, (code, []))[1].append(f"[1/0] via {route['next_hop']}")
    for address, name in net.addresses(device).items():
        table.setdefault(ipaddress.IPv4Network(address), ("L", [f"is directly connected, {_full(name)}"]))
    return dict(sorted(table.items()))


def _major(network):
    """The classful network, by which IOS groups its table."""
    first = int(network.network_address) >> 24
    length = 8 if first < 128 else 16 if first < 192 else 24
    return network.supernet(new_prefix=length) if network.prefixlen > length else network, length


def _row(code, network, ways, width, mask=True):
    shown = str(network) if mask else str(network.network_address)
    lead = f"{code:<{width}}{shown} "
    return [lead + ways[0]] + [" " * len(lead) + way for way in ways[1:]]


def _listing(table, codes):
    groups, out = {}, []
    for network in table:
        groups.setdefault(_major(network)[0], []).append(network)
    for major, members in groups.items():
        shown = [n for n in members if table[n][0].rstrip("*") in codes]
        if not shown:
            continue
        if all(n == major for n in members):
            out += _row(table[major][0], major, table[major][1], 6)
            continue
        masks = {n.prefixlen for n in members}
        one = len(masks) == 1
        out.append(f"      {major.network_address}/{masks.pop()} is subnetted, {len(members)} subnets" if one else
                   f"      {major} is variably subnetted, {len(members)} subnets, {len(masks)} masks")
        for network in shown:
            out += _row(table[network][0], network, table[network][1], 9, mask=not one)
    return out


def _gateway_lines(ctx, table):
    default = table.get(ipaddress.IPv4Network("0.0.0.0/0"))
    last = f"is {default[1][0].split()[-1]} to network 0.0.0.0" if default else "is not set"
    return [LEGEND, "", f"Gateway of last resort {last}", ""]


def _host_style(ctx):
    """What a device prints that does not route: its gateway, and a cache the simulator has nothing to put in."""
    ctx.print(f"Default gateway is {ctx.device.get('gateway') or 'not set'}", "",
              "Host               Gateway           Last Use    Total Uses  Interface", "ICMP redirect cache is empty")


def _inactive(ctx):
    return [r for r in ctx.net.routes(ctx.device["id"]) if not r["active"]]


def _explain_table(ctx, match):
    if not ctx.net.routes_ip(ctx.device["id"]):
        return [f"{ctx.device['name']} does not route, so it has no routing table to show."]
    points = [f"{r['prefix']} via {r['next_hop']} is configured but not used: {r['why']}." for r in _inactive(ctx)[:3]]
    return points or ["Every configured route is in use. The longest matching prefix decides which one a packet takes."]


@ios("show.ip.route", "show ip route [{static|connected}]", modes=SHOW, group=GROUP, kind="show", checks=True,
     words=SHOW_IP, summary="Show the networks this device can reach, and how",
     details="C is a connected network and L this device's own address on it; both appear when an interface is up. S is "
             "a static route, S* the default route, and [1/0] its administrative distance and metric. A configured "
             "route that cannot be used is not listed.",
     objective="Find out where a device sends its packets",
     examples=[("show ip route", "The whole table"), ("show ip route static", "Only the static routes"),
               ("show ip route 10.2.0.10", "The route to one address")],
     mistakes=[("Expecting every configured route to be listed", "A route appears only while its next hop is on a "
                                                                 "connected network; compare with show running-config")],
     topics=("cli15", "cli21"), lab="cli-static-routes", explain=_explain_table)
def show_ip_route(ctx, a):
    if not ctx.net.routes_ip(ctx.device["id"]):
        _host_style(ctx)
    else:
        table = _table(ctx)
        ctx.print(*_gateway_lines(ctx, table),
                  *_listing(table, "S" if a.has("static") else "CL" if a.has("connected") else "CLS"))
        if any(len(ways) > 1 for _, ways in table.values()):
            ctx.note("Where a network has several next hops the simulator uses the first; a real router shares the "
                     "traffic between them.")
    waiting = len([r for r in _inactive(ctx) if r["source"] != "gateway"])
    if waiting:
        ctx.note(f"{waiting} configured route{'s are' if waiting > 1 else ' is'} not in use and therefore not listed. "
                 "show running-config shows everything configured.")


def _match(table, address):
    """The entry IOS reports for an address: the longest match, leaving the default route out."""
    found = [n for n in table if ipaddress.IPv4Address(address) in n and (n.prefixlen or address == "0.0.0.0")]
    return max(found, key=lambda n: n.prefixlen, default=None)


def _explain_lookup(ctx, match):
    device, address = ctx.device["id"], match["address"]
    if address == "0.0.0.0" or not ctx.net.routes_ip(device):
        return []
    if address in ctx.net.addresses(device):
        return [f"{address} is {ctx.device['name']}'s own address."]
    route = ctx.net.lookup(device, address)
    if route is None:
        return [f"No route covers {address}, so a packet for it would be dropped here."]
    others = [r["prefix"] for r in ctx.net.routes(device) if r["active"] and r["prefix"] != route["prefix"]
              and ipaddress.IPv4Address(address) in ipaddress.IPv4Network(r["prefix"])]
    return [f"A packet for {address} would go {_way(route)}, because {route['prefix']} "
            + (f"is a longer match than {' and '.join(others)}." if others else "is the only route that covers it.")]


@ios("show.ip.route.address", "show ip route <address>", modes=SHOW, devices=ROUTING, group=GROUP, kind="show",
     checks=True, words=SHOW_IP,
     args={"address": args.address("Network to display information about", "address", usable=False)},
     summary="Show the route to one address",
     details="The entry with the longest matching prefix is shown. As on IOS, the default route is left out: an address "
             "that only the default route covers is “not in table”. show ip route 0.0.0.0 shows the default route.",
     objective="Predict the next hop of a packet", examples=[("show ip route 10.2.0.10", "The route used for 10.2.0.10"),
                                                            ("show ip route 0.0.0.0", "The default route")],
     mistakes=[("Reading “not in table” as unreachable", "A default route may still carry the traffic")],
     topics=("cli15", "cli21"), lab="cli-static-routes", explain=_explain_lookup)
def show_ip_route_address(ctx, a):
    if not ctx.net.routes_ip(ctx.device["id"]):
        _host_style(ctx)
        return
    table = _table(ctx)
    network = _match(table, a["address"])
    if network is None:
        major = _major(ipaddress.IPv4Network(a["address"]))[0]
        known = a["address"] != "0.0.0.0" and any(n.prefixlen and n.subnet_of(major) for n in table)
        ctx.print(f"% {'Subnet' if known else 'Network'} not in table")
        if a["address"] != "0.0.0.0":
            ctx.note("This form does not consider the default route. show ip route 0.0.0.0 shows whether there is one.")
        return
    code, ways = table[network]
    kind = "static" if code[0] == "S" else "connected"
    length = _major(network)[1]
    extra = (", candidate default path" if code == "S*" else " (connected, via interface)" if code == "C" else
             " (connected)" if code == "L" else "")
    ctx.print(f"Routing entry for {network}{', supernet' if network.prefixlen < length else ''}",
              f'  Known via "{kind}", distance {1 if code[0] == "S" else 0}, metric 0{extra}',
              "  Routing Descriptor Blocks:")
    for n, way in enumerate(ways):
        where = way.split()[-1] if code[0] == "S" else f"directly connected, via {way.split()[-1]}"
        ctx.print(f"  {'*' if n == 0 else ' '} {where}", "      Route metric is 0, traffic share count is 1")
