"""VLANs, access and trunk ports, routed ports and EtherChannel membership."""

from ...services import topology, vlan
from .. import args, names, outcomes
from ..executor import Refused
from . import CONFIG, INTERFACE_MODES, MULTILAYER, SHOW, SWITCHES, VLAN, column, ios
from .interfaces import DEFAULTS, PORT, entry, is_channel, refuse, spoken, switching

GROUP = "Switching"
TOPICS = ("cli08", "cli09", "cli10")
PORT_WORDS = {"switchport": "Set switching mode characteristics"}


def _port_entries(ctx):
    """The settings of each chosen interface that a switchport command changes."""
    for name in ctx.session.targets:
        if not switching(ctx, name):
            refuse(ctx, name, "% Command rejected: this is not a switchport.",
                   f"{names.short(name)} routes packets. Switchport settings belong to switching ports.")
        yield name, entry(ctx, name)


def _apply(ctx, change):
    """Change a setting on every chosen port, and on the members of a chosen port-channel."""
    for name, item in _port_entries(ctx):
        change(item)
        if is_channel(name):
            for port in ctx.device["interfaces"]:
                if port.get("channel", {}).get("group") == item["id"]:
                    change(port)
    ctx.change(links=True)


def _vlan(ctx, number):
    return next((v for v in ctx.device.get("vlans", []) if v["id"] == number), None)


def _make_vlan(ctx, number):
    found = _vlan(ctx, number)
    if found is None:
        if len(ctx.device["vlans"]) >= vlan.MAX_VLANS:
            raise Refused(f"% This switch holds at most {vlan.MAX_VLANS} VLANs in the simulator.")
        found = {"id": number, "name": f"VLAN{number:04d}", "active": True, "color": ""}
        ctx.device["vlans"].append(found)
        ctx.device["vlans"].sort(key=lambda v: v["id"])
    return found


# --- VLANs --------------------------------------------------------------------------

def _vlan_made(ctx, a):
    if a.negated:
        return [f"The VLAN is gone. Access ports still set to it carry nothing until it is created again."]
    return [f"VLAN {a['vlan']} exists on this switch. Ports join it with switchport access vlan {a['vlan']}."]


@ios("vlan", "vlan <vlan>", no="vlan <vlan>", modes=(CONFIG, VLAN), devices=SWITCHES, group=GROUP,
     args={"vlan": args.vlan_id("VLAN ID")}, words={"vlan": "Vlan commands"},
     summary="Create a VLAN, or remove one with no vlan",
     details="VLAN 1 always exists and cannot be removed. The prompt changes to (config-vlan)# so the VLAN can be named.",
     objective="Create the separate layer 2 networks a design needs",
     examples=[("vlan 10", "Create VLAN 10"), ("no vlan 10", "Remove it")],
     mistakes=[("Putting a port in a VLAN that was never created on this switch",
                "IOS creates it then; check show vlan brief on every switch on the path")],
     verify=["show vlan brief"], topics=TOPICS, lab="cli-vlans", explain=_vlan_made)
def vlan_command(ctx, a):
    number = a["vlan"]
    if a.negated:
        if number == 1:
            raise Refused("% Default VLAN 1 may not be deleted.")
        ctx.device["vlans"] = [v for v in ctx.device["vlans"] if v["id"] != number]
        ctx.change(links=True)
        return
    created = _vlan(ctx, number) is None
    _make_vlan(ctx, number)
    if created:
        ctx.change(links=True)
    ctx.session.enter(VLAN, str(number))


@ios("vlan.name", "name <name>", no="name", modes=(VLAN,), devices=SWITCHES, group=GROUP,
     args={"name": args.word("WORD", "The ascii name for the VLAN", r"[\w.\-]{1,32}",
                             "Use up to 32 letters, digits, dots, hyphens or underscores, without spaces.")},
     words={"name": "Ascii name of the VLAN"},
     summary="Name the VLAN being configured",
     details="A name helps people; it changes nothing about how frames travel.",
     objective="Label VLANs so the configuration explains itself",
     examples=[("name SALES", "Call the VLAN SALES")], verify=["show vlan brief"], topics=TOPICS, lab="cli-vlans")
def vlan_name(ctx, a):
    number = int(ctx.session.targets[0])
    if number == 1:
        raise Refused("% Default VLAN 1 may not have its name changed.")
    found = _vlan(ctx, number)
    if found is None:
        raise Refused(f"% VLAN {number} no longer exists.")
    found["name"] = f"VLAN{number:04d}" if a.negated else a["name"]
    ctx.change()


# --- access and trunk ports -----------------------------------------------------------

def _moved(ctx, a):
    targets = ctx.session.targets
    number = 1 if a.negated else a["vlan"]
    return [f"{spoken(targets)} {'is' if len(targets) == 1 else 'are'} in VLAN {number}.",
            "It takes effect when the port is an access port."]


@ios("switchport.mode", "switchport mode {access|trunk}", no="switchport mode [{access|trunk}]", modes=INTERFACE_MODES,
     devices=SWITCHES, group=GROUP, words={**PORT_WORDS, "mode": "Set trunking mode of the interface",
                                           "access": "Set trunking mode to ACCESS unconditionally",
                                           "trunk": "Set trunking mode to TRUNK unconditionally"},
     summary="Make a port an access port or a trunk",
     details="An access port carries one VLAN without tags, for a host. A trunk carries several, tagging each frame "
             "with its VLAN except the native one. This simulator has no DTP: the mode is exactly what you set.",
     objective="Choose how a port carries VLANs",
     examples=[("switchport mode access", "For a host"), ("switchport mode trunk", "Between switches or to a router")],
     mistakes=[("Making only one end a trunk", "Tagged frames are discarded at the access end")],
     verify=["show interfaces trunk", "show interfaces switchport"], topics=TOPICS, lab="cli-trunks")
def switchport_mode(ctx, a):
    mode = "trunk" if not a.negated and a.has("trunk") else "access"
    _apply(ctx, lambda item: item.update(mode=mode))


@ios("switchport.access.vlan", "switchport access vlan <vlan>", no="switchport access vlan [<vlan>]",
     modes=INTERFACE_MODES, devices=SWITCHES, group=GROUP, args={"vlan": args.vlan_id("VLAN ID of the VLAN")},
     words={**PORT_WORDS, "access": "Set access mode characteristics of the interface", "vlan": "Set VLAN when in access mode"},
     summary="Put an access port in a VLAN",
     details="A VLAN that does not exist yet is created, as on a real switch.",
     objective="Assign hosts to VLANs",
     examples=[("switchport access vlan 10", "Put the port in VLAN 10"), ("no switchport access vlan", "Back to VLAN 1")],
     mistakes=[("Setting the VLAN on a port that stays a trunk", "Check switchport mode access")],
     verify=["show vlan brief"], topics=TOPICS, lab="cli-access", explain=_moved)
def access_vlan(ctx, a):
    number = 1 if a.negated else a["vlan"]
    if not a.negated and _vlan(ctx, number) is None:
        ctx.print(f"% Access VLAN does not exist. Creating vlan {number}")
        _make_vlan(ctx, number)
    _apply(ctx, lambda item: item.update(vlan=number))


@ios("switchport.trunk.native", "switchport trunk native vlan <vlan>", no="switchport trunk native vlan [<vlan>]",
     modes=INTERFACE_MODES, devices=SWITCHES, group=GROUP, args={"vlan": args.vlan_id("VLAN ID of the native VLAN")},
     words={**PORT_WORDS, "trunk": "Set trunking characteristics of the interface", "native": "Set trunking native characteristics",
            "vlan": "Set native VLAN when interface is in trunking mode"},
     summary="Choose the untagged VLAN of a trunk",
     details="Both ends of a trunk must agree, or traffic leaks from one VLAN into another.",
     objective="Keep native VLANs consistent",
     examples=[("switchport trunk native vlan 99", "Frames of VLAN 99 cross untagged")],
     mistakes=[("Different native VLANs at the two ends", "show interfaces trunk on both switches")],
     verify=["show interfaces trunk"], topics=("cli10",), lab="cli-native")
def native_vlan(ctx, a):
    number = 1 if a.negated else a["vlan"]
    _apply(ctx, lambda item: item.update(native=number))


def _combined(current, verb, given):
    """The allowed list after add, remove or except."""
    everything = f"{vlan.MIN_ID}-{vlan.MAX_ID}"
    have = set(_numbers(everything if current == "all" else current))
    wanted = set(_numbers(given))
    result = {"add": have | wanted, "remove": have - wanted, "except": set(_numbers(everything)) - wanted,
              "only": wanted}[verb]
    if len(result) == vlan.MAX_ID:
        return "all"
    return vlan.parse_list(",".join(str(n) for n in sorted(result))) if result else "none"


def _numbers(spec):
    if spec == "none":
        return []
    out = []
    for part in spec.split(","):
        low, _, high = part.partition("-")
        out += range(int(low), int(high or low) + 1)
    return out


def _allowed(ctx, a):
    item = entry(ctx, ctx.session.targets[0])
    return [f"{spoken(ctx.session.targets)} now allows VLANs {item['allowed']}."]


@ios("switchport.trunk.allowed",
     ["switchport trunk allowed vlan <vlans>", "switchport trunk allowed vlan {add|remove|except} <vlans>",
      "switchport trunk allowed vlan {all|none}"], no="switchport trunk allowed vlan", modes=INTERFACE_MODES,
     devices=SWITCHES, group=GROUP, args={"vlans": args.vlan_list("VLAN IDs of the allowed VLANs")},
     words={**PORT_WORDS, "trunk": "Set trunking characteristics of the interface", "allowed": "Set allowed VLAN characteristics",
            "vlan": "Set allowed VLANs when interface is in trunking mode", "add": "add VLANs to the current list",
            "remove": "remove VLANs from the current list", "except": "all VLANs except the following",
            "all": "all VLANs", "none": "no VLANs"},
     summary="Choose which VLANs a trunk carries",
     details="Without add or remove, the list you give REPLACES the old one: forgetting add is the classic way to cut "
             "every other VLAN off.",
     objective="Restrict a trunk without breaking what already works",
     examples=[("switchport trunk allowed vlan 10,20", "Only 10 and 20"), ("switchport trunk allowed vlan add 30", "Also 30"),
               ("switchport trunk allowed vlan remove 20", "No longer 20"), ("no switchport trunk allowed vlan", "All again")],
     mistakes=[("Typing allowed vlan 30 to add VLAN 30", "That replaces the list. Use add")],
     verify=["show interfaces trunk"], topics=("cli10",), lab="cli-allowed", explain=_allowed)
def allowed_vlans(ctx, a):
    if a.negated or a.has("all"):
        _apply(ctx, lambda item: item.update(allowed="all"))
    elif a.has("none"):
        _apply(ctx, lambda item: item.update(allowed="none"))
    else:
        verb = next((w for w in ("add", "remove", "except") if a.has(w)), "only")
        _apply(ctx, lambda item: item.update(allowed=_combined(item["allowed"], verb, a["vlans"])))


# --- routed ports and EtherChannel -----------------------------------------------------

@ios("switchport", "switchport", no="switchport", modes=INTERFACE_MODES, devices=MULTILAYER, group=GROUP,
     words=PORT_WORDS,
     summary="Make a multilayer switch port switch, or route with no switchport",
     details="A routed port takes an IP address like a router interface and belongs to no VLAN.",
     objective="Decide whether a port switches or routes",
     examples=[("no switchport", "A routed port"), ("switchport", "A switching port again")],
     verify=["show ip interface brief"], topics=("cli12",), lab="cli-svis")
def switchport(ctx, a):
    for name in ctx.session.targets:
        item = entry(ctx, name)
        if not name.startswith("Port"):
            refuse(ctx, name, "% This command applies to physical switch ports.", f"{names.short(name)} cannot change.")
        if item.get("channel"):
            refuse(ctx, name, "% Command rejected: the port is in an EtherChannel.", "Remove it from the channel first.")
        item["routed"] = bool(a.negated)
        if not a.negated:
            item["ip"], item["prefix"] = "", None
    ctx.change(links=True)


@ios("channel.group", "channel-group <group> mode {on|active|passive}", no="channel-group [<group>]",
     modes=INTERFACE_MODES, devices=SWITCHES, group=GROUP,
     args={"group": args.number(1, topology.MAX_GROUP, "Channel group number", "group")},
     words={"channel-group": "Etherchannel/port bundling configuration", "mode": "Etherchannel Mode of the interface",
            "on": "Enable Etherchannel only", "active": "Enable LACP unconditionally",
            "passive": "Enable LACP only if a LACP device is detected"},
     summary="Bundle ports into one EtherChannel",
     details="on bundles without negotiation and needs on at the other end; active and passive use LACP, and at least "
             "one end must be active. Members need the same VLAN and trunk settings. Joining creates interface "
             "Port-channel with the port's settings.",
     objective="Add bandwidth and redundancy without Spanning Tree blocking a link",
     examples=[("channel-group 1 mode active", "Join group 1 with LACP"), ("no channel-group", "Leave")],
     mistakes=[("passive at both ends", "Neither starts: no channel forms"),
               ("on at one end and active at the other", "The static end is disabled to protect against loops")],
     verify=["show etherchannel summary", "show lacp neighbor"], topics=("cli18", "cli19"), lab="cli-lacp")
def channel_group(ctx, a):
    for name in ctx.session.targets:
        item = entry(ctx, name)
        if not name.startswith("Port") or item.get("routed"):
            refuse(ctx, name, "% Only switching ports can join a channel group.", "Use physical switch ports.")
        if a.negated:
            if a.get("group") and item.get("channel", {}).get("group") != a["group"]:
                refuse(ctx, name, "% The port is not in that channel group.", "Check show etherchannel summary.")
            item.pop("channel", None)
            continue
        mode = next(w for w in ("on", "active", "passive") if a.has(w))
        item["channel"] = {"group": a["group"], "mode": mode}
        logical = next((c for c in ctx.device.get("port_channels", []) if c["id"] == a["group"]), None)
        if logical is None:
            ctx.print(f"Creating a port-channel interface Port-channel {a['group']}")
            ctx.device.setdefault("port_channels", []).append(
                {"id": a["group"], "enabled": True, **{k: item.get(k, v) for k, v in DEFAULTS.items()}})
        else:
            item.update({k: logical[k] for k in ("mode", "vlan", "native", "allowed", "cost")})
    ctx.change(links=True)


# --- looking ------------------------------------------------------------------------------

def _vlan_rows(ctx, only=None):
    net, device = ctx.net, ctx.session.device
    rows = []
    for item in ctx.device["vlans"]:
        if only is not None and item["id"] != only:
            continue
        ports = [names.short(name) for name in net.switch_interfaces(device)
                 if net.settings(device, name)["mode"] == "access" and net.settings(device, name)["vlan"] == item["id"]]
        status = "active" if item["active"] else "act/lshut"
        lines = [ports[i:i + 4] for i in range(0, len(ports), 4)] or [[]]
        rows.append([str(item["id"]), item["name"], status, ", ".join(lines[0])])
        rows += [["", "", "", ", ".join(extra)] for extra in lines[1:]]
    return rows


@ios("show.vlan", ["show vlan [brief]", "show vlan id <vlan>"], modes=SHOW, devices=SWITCHES, group=GROUP, kind="show",
     checks=True, args={"vlan": args.vlan_id("A VLAN ID")},
     words={"show": "Show running system information", "vlan": "VTP VLAN status", "brief": "VTP all VLAN status in brief",
            "id": "VTP VLAN status by VLAN id"},
     summary="List VLANs and their access ports",
     details="Only access ports are listed: a trunk carries many VLANs and appears in show interfaces trunk.",
     objective="Check which ports are in which VLAN",
     examples=[("show vlan brief", "All VLANs"), ("show vlan id 10", "One VLAN")], topics=TOPICS, lab="cli-vlans")
def show_vlan(ctx, a):
    only = a.get("vlan")
    rows = _vlan_rows(ctx, only)
    if only and not rows:
        raise Refused(f"VLAN id {only} not found in current VLAN database", outcome=outcomes.VALUE)
    ctx.print("", "VLAN Name                             Status    Ports",
              "---- -------------------------------- --------- -------------------------------",
              *column(rows, (5, 33, 10, 31)))


@ios("show.interfaces.trunk", "show interfaces trunk", modes=SHOW, devices=SWITCHES, group=GROUP, kind="show",
     checks=True, words={"show": "Show running system information", "interfaces": "Interface status and configuration",
                         "trunk": "Show interface trunk information"},
     summary="List trunk ports and the VLANs they carry",
     details="Allowed is what the configuration permits; Forwarding is what is really passing after Spanning Tree.",
     objective="Check trunks, native VLANs and allowed lists",
     examples=[("show interfaces trunk", "All trunks that are up")], topics=("cli10",), lab="cli-trunks")
def show_trunk(ctx, a):
    net, device = ctx.net, ctx.session.device
    trunks = [n for n in net.live(device) if net.settings(device, n)["mode"] == "trunk"]
    if not trunks:
        return
    existing = [v["id"] for v in ctx.device["vlans"] if v["active"]]

    def carried(name):
        return [n for n in existing if vlan.allows(net.settings(device, name)["allowed"], n)]

    def spec(numbers):
        return vlan.parse_list(",".join(map(str, numbers))) if numbers else "none"

    ctx.print("", *column([["Port", "Mode", "Encapsulation", "Status", "Native vlan"],
                           *[[names.short(n), "on", "802.1q", "trunking", str(net.settings(device, n)["native"])]
                             for n in trunks]], (12, 13, 15, 14, 11)))
    allowed = [(names.short(n), "1-4094" if net.settings(device, n)["allowed"] == "all" else net.settings(device, n)["allowed"])
               for n in trunks]
    ctx.print("", *column([["Port", "Vlans allowed on trunk"], *map(list, allowed)], (12, 40)))
    ctx.print("", *column([["Port", "Vlans allowed and active in management domain"],
                           *[[names.short(n), spec(carried(n))] for n in trunks]], (12, 40)))
    ctx.print("", *column([["Port", "Vlans in spanning tree forwarding state and not pruned"],
                           *[[names.short(n), spec(carried(n) if net.forwarding(device, n) else [])] for n in trunks]],
                          (12, 40)))


@ios("show.interfaces.switchport", ["show interfaces [<interface>] switchport"], modes=SHOW, devices=SWITCHES,
     group=GROUP, kind="show", checks=True, args={"interface": PORT},
     words={"show": "Show running system information", "interfaces": "Interface status and configuration",
            "switchport": "Show interface switchport information"},
     summary="Show how a port is set up for switching",
     details="Administrative mode is what was configured.", objective="See access VLAN, native VLAN and allowed list",
     examples=[("show interfaces fa0/1 switchport", "One port")], topics=TOPICS, lab="cli-access")
def show_switchport(ctx, a):
    net, device = ctx.net, ctx.session.device
    chosen = [a["interface"]] if a.get("interface") else net.switch_interfaces(device)
    for name in chosen:
        if not switching(ctx, name) or entry(ctx, name) is None:
            raise Refused(f"% {names.short(name)} is not a switching interface here.", outcome=outcomes.VALUE)
        item = net.settings(device, name)
        mode = "trunk" if item["mode"] == "trunk" else "static access"
        ctx.print(f"Name: {names.short(name)}", "Switchport: Enabled", f"Administrative Mode: {mode}",
                  f"Operational Mode: {mode if net.up(device, name) else 'down'}",
                  f"Access Mode VLAN: {item['vlan']}", f"Trunking Native Mode VLAN: {item['native']}",
                  f"Trunking VLANs Enabled: {item['allowed'].upper() if item['allowed'] == 'all' else item['allowed']}", "")


STATE_FLAGS = {"bundled": "P", "standalone": "I", "suspended": "s", "err-disabled": "D", "down": "D"}


@ios("show.etherchannel.summary", "show etherchannel summary", modes=SHOW, devices=SWITCHES, group=GROUP, kind="show",
     checks=True, words={"show": "Show running system information", "etherchannel": "EtherChannel information",
                         "summary": "One-line summary per channel-group"},
     summary="Show every EtherChannel and its members",
     details="(SU) is a working layer 2 channel, (SD) one that is down. After each port: P bundled, I standalone, "
             "s suspended, D down or disabled.",
     objective="Check that a channel really formed",
     examples=[("show etherchannel summary", "All channel groups")], topics=("cli18", "cli19"), lab="cli-lacp")
def etherchannel_summary(ctx, a):
    net, device = ctx.net, ctx.session.device
    found = [(name, c) for (d, name), c in sorted(net.channels.items(), key=lambda i: i[1]["group"]) if d == device]
    ctx.print("Flags:  D - down        P - bundled in port-channel",
              "        I - stand-alone s - suspended",
              "        S - Layer2      U - in use      D - down", "",
              f"Number of channel-groups in use: {len(found)}", "",
              "Group  Port-channel  Protocol    Ports",
              "------+-------------+-----------+-----------------------------------------------")
    for name, channel in found:
        protocol = {"lacp": "LACP", "static": "-"}.get(channel["protocol"], "-")
        members = "  ".join(f"{names.short(m['port'])}({STATE_FLAGS.get(m['state'], '?')})" for m in channel["members"])
        flags = "SU" if channel["up"] else "SD"
        ctx.print(*column([[str(channel["group"]), f"{name}({flags})", protocol, members]], (7, 14, 12, 47)))
    reasons = [f"{names.short(m['port'])} is not bundled: {m['why']}" for _, c in found for m in c["members"] if m["why"]]
    for reason in reasons[:4]:
        ctx.note(reason)


@ios("show.lacp.neighbor", "show lacp neighbor", modes=SHOW, devices=SWITCHES, group=GROUP, kind="show", checks=True,
     words={"show": "Show running system information", "lacp": "Port channel info", "neighbor": "Neighbor info"},
     summary="Show the LACP partner heard on each port",
     details="A static (on) channel sends no LACP messages, so it has no neighbour.",
     objective="See whether the far end is really speaking LACP",
     examples=[("show lacp neighbor", "Partners per channel")], topics=("cli19",), lab="cli-lacp")
def lacp_neighbor(ctx, a):
    net, device = ctx.net, ctx.session.device
    rows = [["Channel", "Port", "Partner", "Partner port"]]
    for (d, name), channel in net.channels.items():
        if d != device:
            continue
        for member in channel["members"]:
            if member["partner"]:
                far, port = member["partner"][:2]
                rows.append([name, names.short(member["port"]), net.name(far), names.short(port)])
    if len(rows) == 1:
        ctx.note("No LACP partner has been heard on any port.")
        return
    ctx.print(*column(rows, (9, 9, 26, 14)))
