"""What devices have learned: MAC tables, ARP caches and Spanning Tree."""

from ...services import stp
from .. import args, names
from . import PRIV, SHOW, SWITCHES, cisco_mac, column, ios

SHOW_WORD = "Show running system information"
TABLE = {"show": SHOW_WORD, "mac": "MAC configuration", "address-table": "MAC forwarding table"}


def _macs(ctx, a):
    entries = ctx.state.get("mac", {}).get(ctx.session.device, {}).values()
    only = a.get("vlan")
    rows = sorted((e.get("vlan", 1), stp.port_number(e["port"]), e["mac"], e["port"]) for e in entries
                  if only is None or e.get("vlan", 1) == only)
    return [[f" {vlan}", cisco_mac(mac), "DYNAMIC", names.short(port)] for vlan, _, mac, port in rows]


@ios("show.mac", ["show mac address-table [dynamic]", "show mac address-table vlan <vlan>"], modes=SHOW,
     devices=SWITCHES, group="Switching", kind="show", checks=True, args={"vlan": args.vlan_id("A VLAN ID")},
     words={**TABLE, "dynamic": "dynamic entry type", "vlan": "VLAN keyword"},
     summary="Show which MAC address was learned on which port",
     details="A switch learns the source address of every frame. An empty table means no traffic has crossed yet.",
     objective="See where a host really is", examples=[("show mac address-table", "Everything learned")],
     topics=("cli14",), lab="cli-tables")
def show_mac(ctx, a):
    rows = _macs(ctx, a)
    ctx.print("          Mac Address Table", "-------------------------------------------", "",
              "Vlan    Mac Address       Type        Ports", "----    -----------       --------    -----",
              *column(rows, (7, 17, 11, 8)), f"Total Mac Addresses for this criterion: {len(rows)}")


@ios("clear.mac", "clear mac address-table dynamic", modes=(PRIV,), devices=SWITCHES, group="Switching", kind="exec",
     words={"clear": "Reset functions", "mac": "MAC forwarding table", "address-table": "MAC forwarding table",
            "dynamic": "Clear dynamic entries"},
     summary="Forget every learned MAC address", examples=[("clear mac address-table dynamic", "Start learning again")],
     verify=["show mac address-table"], topics=("cli14",), lab="cli-tables")
def clear_mac(ctx, a):
    ctx.state = {**ctx.state, "mac": {k: v for k, v in ctx.state.get("mac", {}).items() if k != ctx.session.device}}


@ios("show.arp", ["show arp", "show ip arp"], modes=SHOW, group="Diagnostics", kind="show", checks=True,
     words={"show": SHOW_WORD, "arp": "ARP table", "ip": "IP information"},
     summary="Show the IP to MAC addresses this device has resolved",
     details="The device's own addresses are listed with a dash. The age column is in simulated minutes.",
     objective="Check that a neighbour answered ARP", examples=[("show ip arp", "The ARP table")],
     topics=("cli14",), lab="cli-tables")
def show_arp(ctx, a):
    device = ctx.session.device
    rows = [["Internet", i["ip"], "-", cisco_mac(i["mac"]), "ARPA", names.short(name)]
            for name, i in ctx.net.l3(device).items() if i["ip"] and ctx.net.l3_up(device, name)]
    now = ctx.state.get("time", 0)
    for ip, e in sorted(ctx.state.get("arp", {}).get(device, {}).items()):
        rows.append(["Internet", ip, str((now - e.get("at", now)) // 60), cisco_mac(e["mac"]), "ARPA",
                     names.short(e["port"])])
    ctx.print(*column([["Protocol", "Address", "Age (min)", "Hardware Addr", "Type", "Interface"], *rows],
                      (8, 16, 9, 15, 5, 12)))


@ios("clear.arp", "clear arp-cache", modes=(PRIV,), group="Diagnostics", kind="exec",
     words={"clear": "Reset functions", "arp-cache": "Clear the entire ARP cache"},
     summary="Forget every resolved address", examples=[("clear arp-cache", "Resolve again on next use")],
     verify=["show arp"], topics=("cli14",), lab="cli-tables")
def clear_arp(ctx, a):
    ctx.state = {**ctx.state, "arp": {k: v for k, v in ctx.state.get("arp", {}).items() if k != ctx.session.device}}


ROLE_WORDS = {stp.ROOT: ("Root", "FWD"), stp.DESIGNATED: ("Desg", "FWD"), stp.BLOCKED: ("Altn", "BLK"),
              stp.EDGE: ("Desg", "FWD")}


@ios("show.spanning", "show spanning-tree", modes=SHOW, devices=SWITCHES, group="Switching", kind="show", checks=True,
     words={"show": SHOW_WORD, "spanning-tree": "Spanning tree topology"},
     summary="Show the root bridge and the role of each port",
     details="This simulator runs one classic Spanning Tree for all VLANs. Root leads towards the root bridge, Desg "
             "serves its segment, Altn is blocked to break a loop.",
     objective="Find the root and the blocked port", examples=[("show spanning-tree", "Root and port roles")],
     topics=("cli16",), lab="cli-stp")
def show_spanning_tree(ctx, a):
    net, device = ctx.net, ctx.session.device
    info = net.stp["bridges"].get(device)
    if not info:
        ctx.print("No spanning tree instance exists.")
        return
    own = cisco_mac(info["mac"])
    ctx.print("VLAN0001", "  Spanning tree enabled protocol ieee", f"  Root ID    {info['root']}")
    if info["is_root"]:
        ctx.print("             This bridge is the root")
    else:
        ctx.print(f"             Cost        {info['cost']}", f"             Port        {names.short(info['root_port'])}")
    ctx.print("", f"  Bridge ID  Priority    {info['priority']}", f"             Address     {own}", "")
    rows = []
    for name in net.live(device):
        role, state = ROLE_WORDS[net.stp["roles"][(device, name)]]
        if state == "FWD" and not net.forwarding(device, name):
            state = "LRN" if net.phase(device, name) == "learning" else "LIS"
        rows.append([names.short(name), role, state, str(net.stp["costs"].get((device, name), stp.port_cost(net, device, name)))])
    ctx.print(*column([["Interface", "Role", "Sts", "Cost"], *rows], (19, 4, 3, 9)))
