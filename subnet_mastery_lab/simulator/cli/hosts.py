"""Commands of the Windows-style and Linux-style computers: addresses, neighbours, routes and ping."""

import ipaddress

from . import args, names, registry, traffic
from .executor import Refused
from .linux import sh
from .windows import win

GROUP = "Host tools"
TOPICS = ("cli06", "cli07")


def _eth(ctx):
    return ctx.device["interfaces"][0]


def _cidr(text):
    try:
        found = ipaddress.IPv4Interface(text)
    except ValueError:
        raise Refused(f"Error: any valid prefix is expected rather than \"{text}\".") from None
    if "/" not in text:
        raise Refused("Give the prefix length too, for example 192.168.10.5/24.")
    return str(found.ip), found.network.prefixlen


def _neighbours(ctx):
    return sorted(ctx.state.get("arp", {}).get(ctx.device["id"], {}).items())


def _help(ctx, profile):
    for command in registry.reference(profile):
        if ctx.device["type"] in command.devices:
            ctx.print(f"  {command.usage[0]:<42}{command.summary}")


# --- both ----------------------------------------------------------------------------

@win("help", "help", group=GROUP, kind="session", summary="List the commands of this prompt", topics=("cli03",))
def win_help(ctx, a):
    _help(ctx, "windows")


@sh("help", "help", group=GROUP, kind="session", summary="List the commands of this shell", topics=("cli03",))
def linux_help(ctx, a):
    _help(ctx, "linux")


def _sent(ctx, address, count):
    result = traffic.ping(ctx, address, count)
    return result, [(r, traffic.verdict(r)[0]) for r in result["results"]]


@win("ping", ["ping <address>", "ping <address> -n <count>", "ping -n <count> <address>"], group=GROUP, kind="exec",
     checks=True, args={"address": args.destination(), "count": args.number(1, traffic.MAX_REPEAT, "Echo requests", "count")},
     summary="Test whether an address answers", examples=[("ping 192.168.10.1", "Four requests")],
     topics=("cli15",), lab="cli-ping", explain=traffic.explain_ping)
def win_ping(ctx, a):
    result, outcomes = _sent(ctx, a["address"], a.get("count", 4))
    ctx.print("", f"Pinging {a['address']} with 32 bytes of data:")
    for r, kind in outcomes:
        ctx.print(f"Reply from {a['address']}: bytes=32 TTL={traffic.reply_ttl(ctx, result, r['seq'])}"
                  if kind == traffic.REPLY else r["host_message"])
    if outcomes:
        lost = result["sent"] - result["received"]
        ctx.print("", f"Ping statistics for {a['address']}:",
                  f"    Packets: Sent = {result['sent']}, Received = {result['received']}, Lost = {lost} "
                  f"({100 * lost // result['sent']}% loss),")


@sh("ping", ["ping <address>", "ping -c <count> <address>"], group=GROUP, kind="exec", checks=True,
    args={"address": args.destination(), "count": args.number(1, traffic.MAX_REPEAT, "Echo requests", "count")},
    summary="Test whether an address answers", examples=[("ping -c 2 192.168.10.1", "Two requests")],
    topics=("cli15",), lab="cli-ping", explain=traffic.explain_ping)
def linux_ping(ctx, a):
    result, outcomes = _sent(ctx, a["address"], a.get("count", 4))
    ctx.print(f"PING {a['address']} ({a['address']}) 56(84) bytes of data.")
    for r, kind in outcomes:
        ctx.print(f"64 bytes from {a['address']}: icmp_seq={r['seq']} ttl={traffic.reply_ttl(ctx, result, r['seq'])}"
                  if kind == traffic.REPLY else f"icmp_seq={r['seq']} {r['host_message']}")
    if outcomes:
        lost = result["sent"] - result["received"]
        ctx.print("", f"--- {a['address']} ping statistics ---",
                  f"{result['sent']} packets transmitted, {result['received']} received, "
                  f"{100 * lost // result['sent']}% packet loss")


# --- Windows -------------------------------------------------------------------------

@win("ipconfig", ["ipconfig", "ipconfig /all"], group=GROUP, kind="show", checks=True,
     summary="Show the address, mask and gateway of this computer",
     examples=[("ipconfig /all", "Also the MAC address")], topics=TOPICS, lab="cli-host")
def ipconfig(ctx, a):
    item = _eth(ctx)
    ctx.print("", "Windows IP Configuration", "", "Ethernet adapter Ethernet0:", "")
    if a.has("/all"):
        ctx.print(f"   Physical Address. . . . . . . . . : {item['mac'].upper().replace(':', '-')}")
    mask = str(ipaddress.IPv4Network(f"0.0.0.0/{item['prefix']}").netmask) if item["ip"] else ""
    ctx.print(f"   IPv4 Address. . . . . . . . . . . : {item['ip']}",
              f"   Subnet Mask . . . . . . . . . . . : {mask}",
              f"   Default Gateway . . . . . . . . . : {ctx.device.get('gateway', '')}")


@win("arp.a", "arp -a", group=GROUP, kind="show", checks=True, summary="Show the ARP cache",
     examples=[("arp -a", "Addresses resolved so far")], topics=("cli14",), lab="cli-tables")
def arp_a(ctx, a):
    rows = _neighbours(ctx)
    if not rows:
        ctx.print("No ARP Entries Found.")
        return
    ctx.print("", f"Interface: {_eth(ctx)['ip']}", "  Internet Address      Physical Address      Type",
              *[f"  {ip:<22}{e['mac'].replace(':', '-'):<22}dynamic" for ip, e in rows])


def _forget(ctx):
    ctx.state = {**ctx.state, "arp": {k: v for k, v in ctx.state.get("arp", {}).items() if k != ctx.device["id"]}}


@win("arp.d", "arp -d *", group=GROUP, kind="exec", summary="Empty the ARP cache",
     examples=[("arp -d *", "Resolve again on next use")], topics=("cli14",), lab="cli-tables")
def arp_d(ctx, a):
    _forget(ctx)


@win("route.print", "route print", group=GROUP, kind="show", checks=True, summary="Show the routing table",
     examples=[("route print", "Where packets are sent")], topics=TOPICS, lab="cli-host")
def route_print(ctx, a):
    ctx.print("Network Destination        Netmask          Gateway          Interface")
    for route in ctx.net.routes(ctx.device["id"]):
        if route["active"]:
            network = ipaddress.IPv4Network(route["prefix"])
            ctx.print(f"{str(network.network_address):<27}{str(network.netmask):<17}{route['next_hop'] or 'On-link':<17}"
                      f"{_eth(ctx)['ip']}")


# --- Linux ---------------------------------------------------------------------------

@sh("ip.addr", ["ip addr [show]", "ip a", "ip address [show]"], group=GROUP, kind="show", checks=True,
    summary="Show the interfaces and their addresses", examples=[("ip addr", "All interfaces")],
    topics=TOPICS, lab="cli-host")
def ip_addr(ctx, a):
    for n, item in enumerate(ctx.device["interfaces"], 2):
        up = ctx.net.up(ctx.device["id"], item["name"])
        state = "UP" if up else "DOWN"
        ctx.print(f"{n}: {names.linux(item['name'])}: <{'BROADCAST,UP' if item['enabled'] else 'BROADCAST'}> mtu 1500 state {state}",
                  f"    link/ether {item['mac']} brd ff:ff:ff:ff:ff:ff")
        if item["ip"]:
            ctx.print(f"    inet {item['ip']}/{item['prefix']} scope global {names.linux(item['name'])}")


@sh("ip.link", ["ip link", "ip link show"], group=GROUP, kind="show", checks=True, summary="Show the interfaces",
    examples=[("ip link", "Up or down")], topics=("cli05",), lab="cli-host")
def ip_link(ctx, a):
    for n, item in enumerate(ctx.device["interfaces"], 2):
        state = "UP" if ctx.net.up(ctx.device["id"], item["name"]) else "DOWN"
        ctx.print(f"{n}: {names.linux(item['name'])}: state {state}", f"    link/ether {item['mac']}")


def _named(ctx, text):
    found = next((i for i in ctx.device["interfaces"] if names.linux(i["name"]) == text), None)
    if found is None:
        raise Refused(f'Cannot find device "{text}"')
    return found


DEVICE = args.word("IFACE", "Interface, such as eth0", name="iface")


@sh("ip.link.set", "ip link set <iface> {up|down}", group=GROUP, args={"iface": DEVICE},
    summary="Turn an interface on or off", examples=[("ip link set eth0 up", "Enable eth0")], topics=("cli05",),
    lab="cli-host")
def ip_link_set(ctx, a):
    _named(ctx, a["iface"])["enabled"] = a.has("up")
    ctx.change(links=True)


@sh("ip.addr.change", "ip addr {add|del} <cidr> dev <iface>", group=GROUP,
    args={"cidr": args.word("ADDRESS/LENGTH", "Address with prefix length", name="cidr"), "iface": DEVICE},
    summary="Give an interface an address, or remove it",
    examples=[("ip addr add 192.168.10.5/24 dev eth0", "Set the address")], topics=("cli06",), lab="cli-host")
def ip_addr_change(ctx, a):
    item = _named(ctx, a["iface"])
    ip, prefix = _cidr(a["cidr"])
    if a.has("del"):
        if (item["ip"], item["prefix"]) != (ip, prefix):
            raise Refused("RTNETLINK answers: Cannot assign requested address")
        item["ip"], item["prefix"] = "", None
    else:
        if item["ip"]:
            raise Refused("RTNETLINK answers: File exists", reason="The interface already has an address. Delete it "
                                                                   "first; this simulator keeps one per interface.")
        item["ip"], item["prefix"] = ip, prefix
    ctx.change(links=True)


@sh("ip.route", ["ip route [show]"], group=GROUP, kind="show", checks=True, summary="Show the routing table",
    examples=[("ip route", "Where packets are sent")], topics=TOPICS, lab="cli-host")
def ip_route(ctx, a):
    for route in ctx.net.routes(ctx.device["id"]):
        if route["active"]:
            via = f"via {route['next_hop']} " if route["next_hop"] else ""
            prefix = "default" if route["prefix"] == "0.0.0.0/0" else route["prefix"]
            ctx.print(f"{prefix} {via}dev {names.linux(route['iface'] or _eth(ctx)['name'])}")


@sh("ip.route.default", "ip route {add|del} default via <gateway>", group=GROUP,
    args={"gateway": args.address("Gateway address", "gateway")}, summary="Set or remove the default gateway",
    examples=[("ip route add default via 192.168.10.1", "Set the gateway")], topics=("cli07",), lab="cli-host")
def ip_route_default(ctx, a):
    current = ctx.device.get("gateway", "")
    if a.has("del"):
        if current != a["gateway"]:
            raise Refused("RTNETLINK answers: No such process")
        ctx.device["gateway"] = ""
    else:
        if current:
            raise Refused("RTNETLINK answers: File exists", reason="Delete the present default route first.")
        ctx.device["gateway"] = a["gateway"]
    ctx.change()


@sh("ip.neigh", ["ip neigh", "ip neigh show"], group=GROUP, kind="show", checks=True, summary="Show the ARP cache",
    examples=[("ip neigh", "Addresses resolved so far")], topics=("cli14",), lab="cli-tables")
def ip_neigh(ctx, a):
    for ip, e in _neighbours(ctx):
        ctx.print(f"{ip} dev {names.linux(e['port'])} lladdr {e['mac']} REACHABLE")
