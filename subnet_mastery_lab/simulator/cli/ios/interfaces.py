"""Interfaces: choosing them, their description, state and address, and how they are doing.

Every interface is one entry in the topology document, so configuring it changes that
entry, and a show command describes it as the engine sees it at this moment. The first
part of this module is shared with the switching, EtherChannel and spanning tree commands.
"""

import ipaddress
import re

from ...services import topology
from ...services.devices import DEVICE_TYPES
from ...services.network import DISABLED, DISCONNECTED, UP
from .. import args, names, outcomes
from ..executor import Refused
from . import CONFIG, IF, INTERFACE_MODES, INVALID, RANGE, SHOW, SUBIF, SWITCHES, cisco_mac, column, ios

PORTS, ADDRESSES = ("cli05",), ("cli06",)       # learning modules
PORT_LAB, ADDRESS_LAB = "cli-interfaces", "cli-addresses"
GROUP = "Interfaces"
DEFAULTS = {"mode": "access", "vlan": 1, "native": 1, "allowed": "all", "cost": None}

# (status, line protocol, word in show interfaces status), as IOS says it.
CONNECTED = ("up", "up", "connected")
SHUT = ("administratively down", "down", "disabled")
DOWN = ("down", "down", "notconnect")
NO_PROTOCOL = ("up", "down", "")
SUSPENDED = ("up", "down", "suspended")
ERROR = ("down", "down", "err-disabled")


# --- interfaces as the document has them -----------------------------------------------

def entries(device):
    """{name: settings} of every interface, in the order show commands list them."""
    out = {f"Vlan{item['vlan']}": item for item in device.get("svis", [])}
    for port in device["interfaces"]:
        out[port["name"]] = port
        out.update({f"{item['parent']}.{item['number']}": item for item in device.get("subinterfaces", [])
                    if item["parent"] == port["name"]})
    out.update({f"Po{item['id']}": item for item in device.get("port_channels", [])})
    return out


def entry(ctx, name):
    """The settings of one interface, or None if the device does not have it (yet)."""
    return entries(ctx.device).get(name)


def existing(ctx, name):
    """The interface a show command names, refused when it was never created."""
    if entry(ctx, name) is None:
        raise Refused(INVALID, reason=f"{names.long(name)} has not been created on {ctx.device['name']}.")
    return name


def is_channel(name):
    return re.match(r"Po\d", name) is not None


def spread(device, name):
    """The settings that a command for an interface changes: its own, and those of a port-channel's members."""
    found = [entries(device)[name]]
    if is_channel(name):
        found += [port for port in device["interfaces"] if port.get("channel", {}).get("group") == found[0]["id"]]
    return found


def switching(ctx, name):
    """Whether an interface forwards frames: a port-channel, or a switch port that is not routed."""
    return ctx.kind.bridges and (is_channel(name) or name.startswith("Port") and not entry(ctx, name).get("routed"))


def refuse(ctx, name, text, reason, outcome=outcomes.REFUSED):
    """Decline a command because of one interface. A range then stays as it was on all of its ports."""
    lines = [text]
    if len(ctx.session.targets) > 1:
        lines.append(f"% Range command terminated because it failed on {names.long(name)}")
        reason += " No port of the range was changed."
    raise Refused(*lines, reason=reason, outcome=outcome)


# --- words for explanations ---------------------------------------------------------------

def spoken(found):
    """Interfaces in a sentence: Fa0/1 to Fa0/4 and Fa0/10."""
    runs = []
    for text in [names.short(name) for name in found]:
        stem, number = re.match(r"^(.*?)(\d+)$", text).groups()
        if runs and runs[-1][0] == stem and runs[-1][2] + 1 == int(number):
            runs[-1][2] += 1
        else:
            runs.append([stem, int(number), int(number)])
    words = []
    for stem, first, last in runs:
        words += [f"{stem}{first} to {stem}{last}"] if last - first > 1 else [f"{stem}{n}" for n in range(first, last + 1)]
    return listed(words)


def listed(words):
    words = list(words)
    return " and ".join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)


def be(found):
    return "is" if len(found) == 1 else "are"


def far_end(ctx, name):
    """(device, port) at the other end of the cable, or None."""
    here = [ctx.session.device, name]
    for link in ctx.document["links"]:
        if here in (link["a"], link["b"]):
            there = link["b"] if link["a"] == here else link["a"]
            return next(d for d in ctx.document["devices"] if d["id"] == there[0]), there[1]
    return None


def opposite(ctx, name):
    """The other end of the cable in words: PC3, or SW2 Fa0/24. "" without a cable."""
    found = far_end(ctx, name)
    if not found:
        return ""
    device, port = found
    return device["name"] if DEVICE_TYPES[device["type"]].is_host else f"{device['name']} {names.short(port)}"


def connected_here(ctx, ports):
    """A sentence about what the chosen ports are cabled to."""
    found = [text for text in (opposite(ctx, name) for name in ports) if text]
    if not found:
        return ""
    more = f" and {len(found) - 4} more" if len(found) > 4 else ""
    return f"{listed(found) if not more else ', '.join(found[:4])}{more} {be(found)} connected here."


def named(text):
    """Engine sentences name ports as the editor does; a terminal says Fa0/1."""
    return re.sub(r"\bPort\d+\b", lambda found: names.short(found[0]), text)


def trouble(ctx, name):
    """Why an interface is not up, as the end of a sentence. "" when it is up."""
    net, device = ctx.net, ctx.session.device
    state = condition(net, device, name)
    if state is CONNECTED:
        return ""
    if state is SHUT:
        return "it is shut down (no shutdown enables it)"
    if name.startswith("Vlan"):
        return named(net.l3_problem(device, name))
    parent, dot, _ = name.partition(".")
    if dot and net.state(device, parent) == UP:
        return "it has no VLAN yet (encapsulation dot1Q)"
    if net.state(device, parent) == DISCONNECTED:
        return "no cable is connected"
    return f"the other end, {opposite(ctx, parent)}, is shut down or switched off"


# --- interfaces as the engine sees them -----------------------------------------------------

def condition(net, device, name):
    """(status, line protocol, word) of an interface.

    "Administratively down" means that somebody shut it. "Down" means that nothing answers at
    the other end. "Up, line protocol down" means that it is there, but carries no traffic.
    """
    parent = name.partition(".")[0]
    if name.startswith("Vlan"):
        item = net.l3(device)[name]
        if not item["enabled"]:
            return SHUT
        if net.vlan_problem(device, item["vlan"]):
            return DOWN
        return CONNECTED if net.l3_up(device, name) else NO_PROTOCOL
    if net.state(device, parent) != UP:
        return SHUT if net.state(device, parent) == DISABLED else DOWN
    if parent != name:      # a subinterface shares the fate of its port
        if not net.l3(device)[name]["enabled"]:
            return SHUT
        return CONNECTED if net.l3_up(device, name) else NO_PROTOCOL
    return CONNECTED


def address_of(item):
    return f"{item['ip']}/{item['prefix']}" if item.get("ip") else ""


# --- choosing an interface ------------------------------------------------------------------

def _create(ctx, name):
    device, (kind, number) = ctx.device, names.SPLIT.match(name).groups()
    if kind == "Vlan":
        device.setdefault("svis", []).append({"vlan": int(number), "ip": "", "prefix": None, "enabled": True})
    elif kind == "Po":
        device.setdefault("port_channels", []).append({"id": int(number), "enabled": True, **DEFAULTS})
    else:
        parent, _, number = name.partition(".")
        device["subinterfaces"].append({"parent": parent, "number": int(number), "vlan": None, "native": False,
                                        "ip": "", "prefix": None, "enabled": True})
    ctx.change(links=True)


def _remove(ctx, name):
    device = ctx.device
    found = entry(ctx, name)
    if any(found is port for port in device["interfaces"]):
        raise Refused("% Removal of physical interfaces is not permitted.",
                      reason=f"{names.short(name)} is a real port. To stop using it, shut it down; to undo its "
                             "settings, use their no forms.")
    if found is None:
        ctx.note(f"{names.long(name)} does not exist, so nothing was removed.")
        return
    if is_channel(name):
        members = spread(device, name)[1:]
        for port in members:
            del port["channel"]
            port["enabled"] = False
        if members:
            ctx.note(f"As on real switches, the former members ({spoken(p['name'] for p in members)}) are now shut "
                     "down, so that they cannot form a loop. Enable them with no shutdown.")
    for pool in ("svis", "port_channels", "subinterfaces"):
        if pool in device:
            device[pool] = [item for item in device[pool] if item is not found]
    ctx.change(links=True)


def _role(item):
    if item.get("routed"):
        return "a routed port"
    return "a trunk" if item["mode"] == "trunk" else f"an access port in VLAN {item['vlan']}"


def _chosen(ctx, a):
    name, short = a["interface"], names.short(a["interface"])
    item = entry(ctx, name)
    if a.negated or item is None:
        return []
    fresh = "is new" if a.get("created") else "is a logical interface"
    if name.startswith("Vlan"):
        number = item["vlan"]
        out = [f"{names.long(name)} {fresh}: the switch's own interface in VLAN {number}, for its address."]
        why = trouble(ctx, name)
        return out + ([f"It is not up: {why}."] if why else [])
    if is_channel(name):
        members = [port["name"] for port in spread(ctx.device, name)[1:]]
        return [f"{names.long(name)} {fresh} that bundles ports into one link.",
                f"Settings made here also go to its members, {spoken(members)}." if members else
                f"It has no ports yet: they join with channel-group {item['id']} mode active."]
    if "." in name:
        parent = names.short(item["parent"])
        return [f"{short} {fresh} on {parent}, for the traffic of one VLAN.",
                "" if item["vlan"] else "Give it a VLAN with encapsulation dot1Q before its address."]
    there = opposite(ctx, name)
    role = f" It is {_role(item)}." if ctx.kind.bridges else f" Its address is {address_of(item) or 'not set'}."
    return [f"{short} is cabled to {there}." if there else f"{short} has no cable.", role.strip()]


@ios("interface", "interface <interface>", no="interface <interface>", modes=(CONFIG,), group=GROUP,
     args={"interface": args.interface("Interface to configure")},
     words={"interface": "Select an interface to configure"},
     summary="Choose an interface to configure",
     details="The prompt changes to (config-if)# and what follows applies to this interface only. Physical ports are "
             "always there. VLAN interfaces, port-channels and subinterfaces are created the first time you name "
             "them, and no interface removes them.",
     objective="Reach the interface you want to change, and create logical ones",
     examples=[("interface fastethernet 0/3", "Configure switch port 3"), ("int fa0/3", "The same, abbreviated"),
               ("interface vlan 10", "Create the switch's own interface in VLAN 10"),
               ("interface gigabitethernet 0/0.10", "Create a subinterface on a router"),
               ("no interface vlan 10", "Remove a VLAN interface and its address")],
     mistakes=[("Configuring the interface you were in before", "The prompt does not name the interface: enter "
                                                                 "interface and its name again if you are not sure"),
               ("Expecting interface vlan 10 to create VLAN 10", "It creates an interface in that VLAN. The VLAN "
                                                                  "itself is created with vlan 10")],
     verify=["show ip interface brief", "show running-config"], topics=PORTS, lab=PORT_LAB, explain=_chosen)
def interface(ctx, a):
    name = a["interface"]
    if a.negated:
        _remove(ctx, name)
        return
    if entry(ctx, name) is None:
        _create(ctx, name)
        a.args["created"] = True
    ctx.session.enter(SUBIF if "." in name else IF, name)


def _ranged(ctx, a):
    found = a["interfaces"]
    return [f"What you enter now applies to {len(found)} interface{'s' if len(found) > 1 else ''}: {spoken(found)}.",
            connected_here(ctx, found)]


@ios("interface.range", "interface range <interfaces>", modes=(CONFIG,), group=GROUP,
     args={"interfaces": args.interface_range()},
     words={"interface": "Select an interface to configure", "range": "interface range command"},
     summary="Choose several interfaces at once",
     details="Each command is applied to every interface of the range. Separate ranges with a comma. In this "
             "simulator a command that fails on one port changes none of them; a real switch stops at that port and "
             "keeps what it did before.",
     objective="Configure many ports the same way without repeating yourself",
     examples=[("interface range fa0/1 - 12", "Ports 1 to 12"),
               ("interface range fa0/1 - 4 , fa0/10", "Ports 1 to 4, and port 10")],
     mistakes=[("Including an uplink in a range of user ports", "Check the range before changing modes or VLANs"),
               ("Writing fa0/1 - fa0/24 with the slot missing", "fa0/1 - 24 is enough: the end is a port number")],
     verify=["show running-config"], topics=PORTS, lab=PORT_LAB, explain=_ranged)
def interface_range(ctx, a):
    missing = next((name for name in a["interfaces"] if entry(ctx, name) is None), None)
    if missing:
        raise Refused(INVALID, reason=f"{names.long(missing)} does not exist yet, and a range does not create "
                                      f"interfaces. Create it with interface {names.long(missing).lower()} first.")
    ctx.session.enter(RANGE, *a["interfaces"])


# --- settings every interface has -----------------------------------------------------------

def _described(ctx, a):
    targets = ctx.session.targets
    return [f"{spoken(targets)} {be(targets)} now described as “{a['text']}”. It is only a note for people."
            if not a.negated else f"{spoken(targets)} {be(targets)} without a description."]


@ios("description", "description <text>", no="description [<text>]", modes=INTERFACE_MODES, group=GROUP,
     args={"text": args.line(f"Up to {topology.MAX_DESCRIPTION} characters describing this interface",
                             topology.MAX_DESCRIPTION, name="text")},
     words={"description": "Interface specific description"},
     summary="Write a note on an interface",
     details="The text appears in the configuration and in show commands. It changes nothing about how the port works.",
     objective="Leave a network that the next person can read",
     examples=[("description Uplink to SW2 Fa0/24", "Says what is at the other end"),
               ("no description", "Removes the note")],
     mistakes=[("Describing the port and not what is connected to it", "Say what is at the other end, and why")],
     verify=["show interfaces description"], topics=PORTS, lab=PORT_LAB, explain=_described)
def description(ctx, a):
    for name in ctx.session.targets:
        item = entry(ctx, name)
        item.pop("description", None)
        if not a.negated:
            item["description"] = a["text"]
    ctx.change()


def _switched(ctx, a):
    targets = ctx.session.targets
    if not a.negated:
        ends = connected_here(ctx, targets)
        return [f"{spoken(targets)} {be(targets)} shut down.", ends and f"{ends[:-5]}and {be(targets)} now cut off."]
    up = [name for name in targets if not trouble(ctx, name)]
    return [f"{spoken(up)} {be(up)} up." if up else "",
            *[f"{names.short(name)} is enabled but still down: {trouble(ctx, name)}." for name in targets
              if name not in up][:3]]


@ios("shutdown", "shutdown", no="shutdown", modes=INTERFACE_MODES, group=GROUP,
     words={"shutdown": "Shutdown the selected interface"},
     summary="Turn an interface off, or on again with no shutdown",
     details="A port that is shut down has no link, so the device at the other end sees the cable go dead. Real router "
             "ports are shut down when new and need no shutdown; in this simulator every port starts enabled. "
             "Shutting down a port-channel shuts down its members too.",
     objective="Take a port in and out of service, and recognise one that was shut down",
     examples=[("shutdown", "The interface becomes administratively down"),
               ("no shutdown", "It comes up if the other end is up as well")],
     mistakes=[("Forgetting no shutdown on a new router port", "administratively down in show ip interface brief "
                                                               "means exactly this"),
               ("Expecting no shutdown to repair a missing cable", "The port is then down, not administratively down")],
     verify=["show ip interface brief", "show interfaces"], topics=PORTS, lab=PORT_LAB, explain=_switched)
def shutdown(ctx, a):
    targets = ctx.session.targets
    if a.negated and ctx.kind.routes and not ctx.kind.bridges and all(entry(ctx, n)["enabled"] for n in targets):
        ctx.note("It was enabled already. On a real router a port is shut down until you enter no shutdown; in this "
                 "simulator ports start enabled.")
    for name in targets:
        for item in spread(ctx.device, name):
            item["enabled"] = a.negated
    ctx.change(links=True)


def _addressed(ctx, a):
    name = ctx.session.targets[0]
    short, was = names.short(name), a.get("was")
    if a.negated:
        return [f"{spoken(ctx.session.targets)} no longer {'has' if len(ctx.session.targets) == 1 else 'have'} an address."]
    network = ipaddress.IPv4Interface(f"{a['address']}/{a['mask']}").network
    out = [f"{short} now has {a['address']}/{a['mask']}{f' instead of {was}' if was else ''}, in the network {network}."]
    if ctx.kind.routes:
        out.append(f"Hosts in {network} use {a['address']} as their default gateway." if ctx.kind.is_host is False
                   and network.prefixlen < 30 else "")
    else:
        out.append("It is the address for managing this switch. It does not route between VLANs.")
    why = trouble(ctx, name)
    return out + ([f"The address does not answer yet: {why}."] if why else [])


@ios("ip.address", "ip address <address> <mask>", no="ip address [<address> <mask>]", modes=INTERFACE_MODES, group=GROUP,
     args={"address": args.address("IP address", usable=False), "mask": args.mask("IP subnet mask")},
     words={"ip": "Interface Internet Protocol config commands", "address": "Set the IP address of an interface"},
     summary="Give an interface an IPv4 address",
     details="Router ports, subinterfaces, VLAN interfaces and routed ports can have one. The mask is written in "
             "dotted form. Every interface of a device needs a network of its own, and a new address replaces the old "
             "one. A subinterface needs its VLAN (encapsulation dot1Q) first.",
     objective="Give a router or a switch an address in the right network",
     examples=[("ip address 192.168.10.1 255.255.255.0", "192.168.10.1/24"),
               ("no ip address", "Removes the address")],
     mistakes=[("Writing the mask as /24", "IOS wants 255.255.255.0 here"),
               ("Using the network or broadcast address", "Bad mask in the answer means that: choose a host address"),
               ("Two interfaces in the same network", "The device answers that they overlap; each needs its own")],
     verify=["show ip interface brief", "show running-config"], topics=ADDRESSES, lab=ADDRESS_LAB, explain=_addressed)
def ip_address(ctx, a):
    for name in ctx.session.targets:
        item = entry(ctx, name)
        if switching(ctx, name):
            if a.negated:
                continue
            refuse(ctx, name, "% IP addresses may not be configured on L2 links.",
                   f"{names.short(name)} switches frames and has no address. Use a VLAN interface (interface vlan 10)"
                   + (", or make it a routed port with no switchport." if ctx.kind.routes else "."))
        if a.negated:
            if a.get("address") and (a["address"], a["mask"]) != (item["ip"], item["prefix"]):
                refuse(ctx, name, "Invalid address", f"{names.short(name)} has {address_of(item) or 'no address'}, not "
                                                     f"{a['address']}/{a['mask']}.")
            item["ip"], item["prefix"] = "", None
        else:
            _check_address(ctx, name, item, a["address"], a["mask"])
            a.args["was"] = address_of(item)
            item["ip"], item["prefix"] = a["address"], a["mask"]
            if a["mask"] == 31:
                ctx.print("% Warning: use /31 mask on non point-to-point interface cautiously")
    ctx.change(links=True)


def _check_address(ctx, name, item, address, prefix):
    """What IOS refuses, in its words, before the document is asked."""
    ip, network = ipaddress.IPv4Address(address), ipaddress.IPv4Network(f"{address}/{prefix}", strict=False)
    if ip.is_multicast or ip.is_loopback or ip.is_reserved or int(ip) >> 24 == 0:
        refuse(ctx, name, f"Not a valid host address - {address}", f"{address} is not in the range that interfaces can "
                                                                   "have.", outcomes.VALUE)
    if prefix == 0 or prefix <= 30 and ip in (network.network_address, network.broadcast_address):
        which = "the network address" if ip == network.network_address else "the broadcast address"
        refuse(ctx, name, f"Bad mask /{prefix} for address {address}",
               f"{address} is {which} of {network}, so no interface can have it." if prefix else
               "A mask of 0.0.0.0 leaves no network to be in.", outcomes.VALUE)
    if "." in name and item["vlan"] is None:
        refuse(ctx, name, "% Configuring IP routing on a LAN subinterface is only allowed if that\nsubinterface is already "
                          "configured as part of an IEEE 802.10, IEEE 802.1Q,\nor ISL vLAN.",
               f"Say which VLAN {names.short(name)} belongs to first: encapsulation dot1Q and the VLAN.")
    for other, config in entries(ctx.device).items():
        if other != name and config.get("ip") and network.overlaps(
                ipaddress.IPv4Network(f"{config['ip']}/{config['prefix']}", strict=False)):
            refuse(ctx, name, f"% {network.network_address} overlaps with {names.long(other)}",
                   f"{names.short(other)} already has {address_of(config)}. Each interface needs a network of its own.")


# --- looking at interfaces ------------------------------------------------------------------

PORT = args.interface("Interface to show")
WORDS = {
    "show": "Show running system information", "interfaces": "Interface status and configuration",
    "status": "Show interface line status", "description": "Show interface description", "ip": "IP information",
    "interface": "IP interface status and configuration", "brief": "Brief summary of IP status and configuration",
}
HARDWARE = {"Port": "Fast Ethernet", "Gi": "Gigabit Ethernet", "Vlan": "EtherSVI", "Po": "EtherChannel"}


def _report(ctx, name):
    """The lines of show interfaces for one interface, without the counters that are not simulated."""
    net, device, item = ctx.net, ctx.session.device, entry(ctx, name)
    state, protocol, word = condition(net, device, name)
    kind = names.SPLIT.match(name)[1]
    frames = kind in ("Port", "Po")
    out = [f"{names.long(name)} is {state}, line protocol is {protocol}{f' ({word})' if frames else ''}"]
    mac = item.get("mac") or net.l3(device)[name]["mac"]
    out.append(f"  Hardware is {HARDWARE[kind]}, address is {cisco_mac(mac)} (bia {cisco_mac(mac)})")
    if item.get("description"):
        out.append(f"  Description: {item['description']}")
    if item.get("ip"):
        out.append(f"  Internet address is {address_of(item)}")
    if frames:
        out.append(f"  BW {SPEED * 1000} Kbit/sec")
    if "." not in name:
        out.append("  Encapsulation ARPA")
    elif item["vlan"]:
        out.append(f"  Encapsulation 802.1Q Virtual LAN, Vlan ID  {item['vlan']}.")
    if frames:
        out.append(f"  Full-duplex, {SPEED}Mb/s" if state == "up" else "  Auto-duplex, Auto-speed")
    return out


SPEED = 100     # Mb/s of a switch port in this simulator


def _state_explained(ctx, a):
    name = a.get("interface")
    if not name:
        down = [n for n in entries(ctx.device) if condition(ctx.net, ctx.session.device, n) is SHUT]
        return [f"{spoken(down)} {be(down)} administratively down: somebody entered shutdown." if down else ""]
    why, state = trouble(ctx, name), condition(ctx.net, ctx.session.device, name)
    if not why:
        return [f"{names.short(name)} is up, and so is its line protocol: it can carry traffic."]
    meaning = {SHUT: "Administratively down", DOWN: "Down"}.get(state, "Up with its line protocol down")
    return [f"{meaning} means here that {why}."]


@ios("show.interfaces", "show interfaces [<interface>]", modes=SHOW, group=GROUP, kind="show", checks=True,
     args={"interface": PORT}, words=WORDS, summary="Show interfaces in detail",
     details="The first line says whether the interface is up. Administratively down: shutdown was entered. Down: no "
             "cable, or the other end is down. Up, line protocol down: the interface is there but cannot carry traffic. "
             "Traffic and error counters are not simulated, so they are left out.",
     objective="Tell a port that was shut down from one with no cable",
     examples=[("show interfaces", "Every interface"), ("show interfaces fa0/3", "One port"),
               ("show interfaces vlan 10", "A VLAN interface")],
     mistakes=[("Reading “up” and stopping there", "Both the interface and its line protocol must be up")],
     topics=PORTS, lab=PORT_LAB, explain=_state_explained)
def show_interfaces(ctx, a):
    chosen = [existing(ctx, a["interface"])] if a.get("interface") else list(entries(ctx.device))
    for name in chosen:
        ctx.print(*_report(ctx, name))


def _physical(ctx, a):
    """The ports show interfaces status is about: one, or every port and port-channel."""
    if a.get("interface"):
        name = existing(ctx, a["interface"])
        if name.startswith("Vlan"):
            raise Refused(INVALID, reason="A VLAN interface has no cable and no speed. Use show ip interface brief.")
        return [name]
    return [name for name in entries(ctx.device) if not name.startswith("Vlan")]


@ios("show.interfaces.status", "show interfaces [<interface>] status", modes=SHOW, devices=SWITCHES, group=GROUP,
     kind="show", checks=True, args={"interface": PORT}, words=WORDS,
     summary="Show the state, VLAN and speed of every port, one per line",
     details="connected: the link works. notconnect: no cable, or nothing answers. disabled: shut down. The Vlan column "
             "holds the access VLAN, trunk or routed. a-full and a-100 mean that duplex and speed were negotiated.",
     objective="See the whole switch at a glance",
     examples=[("show interfaces status", "All ports"), ("show interfaces fa0/1 status", "One port"),
               ("show interfaces status | include connected", "Only the lines with the word connected")],
     mistakes=[("Taking notconnect for a configuration error", "Look at the cable and at the other end first")],
     topics=PORTS, lab=PORT_LAB)
def show_status(ctx, a):
    ctx.print("", "Port      Name               Status       Vlan       Duplex  Speed Type")
    for name in _physical(ctx, a):
        item = entry(ctx, name)
        state, _, word = condition(ctx.net, ctx.session.device, name)
        place = "routed" if item.get("routed") else "trunk" if item["mode"] == "trunk" else item["vlan"]
        duplex, speed = ("a-full", f"a-{SPEED}") if state == "up" else ("auto", "auto")
        medium = "" if is_channel(name) else "10/100BaseTX"
        ctx.print(f"{names.short(name):<9} {item.get('description', '')[:18]:<18} {word:<12} {place:<10} "
                  f"{duplex:>6} {speed:>6} {medium}".rstrip())


@ios("show.interfaces.description", "show interfaces [<interface>] description", modes=SHOW, group=GROUP, kind="show",
     checks=True, args={"interface": PORT}, words=WORDS, summary="List the interfaces with their descriptions",
     details="One line per interface: its state, its line protocol and the note written with description.",
     objective="Find out what a port is for",
     examples=[("show interfaces description", "Every interface with its note")],
     topics=PORTS, lab=PORT_LAB)
def show_descriptions(ctx, a):
    chosen = [existing(ctx, a["interface"])] if a.get("interface") else list(entries(ctx.device))
    rows = [("Interface", "Status", "Protocol", "Description")]
    for name in chosen:
        state, protocol, _ = condition(ctx.net, ctx.session.device, name)
        rows.append((names.short(name), state.replace("administratively", "admin"), protocol,
                     entry(ctx, name).get("description", "")))
    ctx.print(*column(rows, (30, 14, 8, 0)))


def _addresses(ctx, a):
    found = {name: item for name, item in entries(ctx.device).items() if item.get("ip")}
    if not found:
        return ["No interface has an address yet, so nothing can reach this device over IP."]
    down = [(name, trouble(ctx, name)) for name in found]
    problems = [f"{names.short(name)} has {address_of(found[name])} but does not answer: {why}." for name, why in down if why]
    return problems[:3] or [f"Every interface with an address is up: {spoken(found)}."]


@ios("show.ip.interface.brief", "show ip interface brief", modes=SHOW, group=GROUP, kind="show", checks=True, words=WORDS,
     summary="List every interface with its address and state",
     details="Status is the interface itself: up, down, or administratively down if it was shut down. Protocol says "
             "whether it can carry traffic. Ports that only switch frames are unassigned, and that is normal.",
     objective="Check addresses and find a dead interface in one look",
     examples=[("show ip interface brief", "All interfaces"), ("sh ip int br", "The same, abbreviated"),
               ("show ip interface brief | exclude unassigned", "Only those with an address")],
     mistakes=[("Missing that a VLAN interface is down", "Its VLAN must exist, and a port carrying it must be up")],
     topics=PORTS + ADDRESSES, lab=ADDRESS_LAB, explain=_addresses)
def show_ip_brief(ctx, a):
    rows = [("Interface", "IP-Address", "OK?", "Method", "Status", "Protocol")]
    for name, item in entries(ctx.device).items():
        state, protocol, _ = condition(ctx.net, ctx.session.device, name)
        rows.append((names.long(name), item.get("ip") or "unassigned", "YES", "manual" if item.get("ip") else "unset",
                     state, protocol))
    ctx.print(*column(rows, (22, 15, 3, 6, 21, 8)))


@ios("show.ip.interface", "show ip interface [<interface>]", modes=SHOW, group=GROUP, kind="show", checks=True,
     args={"interface": PORT}, words=WORDS, summary="Show the IP settings of interfaces",
     details="The state of the interface and its address with the prefix length, which the brief form does not show.",
     objective="Check the mask of an address", examples=[("show ip interface vlan 10", "One interface"),
                                                         ("show ip interface", "All of them")],
     topics=ADDRESSES, lab=ADDRESS_LAB)
def show_ip_interface(ctx, a):
    chosen = [existing(ctx, a["interface"])] if a.get("interface") else list(entries(ctx.device))
    for name in chosen:
        state, protocol, _ = condition(ctx.net, ctx.session.device, name)
        address = address_of(entry(ctx, name))
        ctx.print(f"{names.long(name)} is {state}, line protocol is {protocol}",
                  f"  Internet address is {address}" if address else "  Internet protocol processing disabled")
