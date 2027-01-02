"""Spanning Tree settings: on or off, bridge priority and port cost."""

from .. import args, outcomes
from ..executor import Refused
from . import CONFIG, INTERFACE_MODES, SWITCHES, ios
from .interfaces import entry

STEP = 4096
ONE_TREE = "This simulator runs one Spanning Tree for all VLANs, so the setting applies to every VLAN."
WORDS = {"spanning-tree": "Spanning Tree Subsystem", "vlan": "VLAN Switch Spanning Tree",
         "priority": "Set the bridge priority for the spanning tree", "root": "Configure switch as root",
         "primary": "Configure this switch as primary root for this spanning tree",
         "secondary": "Configure switch as secondary root", "cost": "Change an interface's spanning tree path cost"}


@ios("spanning.vlan",
     ["spanning-tree vlan <vlans>", "spanning-tree vlan <vlans> priority <priority>",
      "spanning-tree vlan <vlans> root {primary|secondary}"],
     no=["spanning-tree vlan <vlans>", "spanning-tree vlan <vlans> priority"], modes=(CONFIG,), devices=SWITCHES,
     group="Switching", words=WORDS,
     args={"vlans": args.vlan_list("VLAN range, such as 1,3-5"),
           "priority": args.number(0, 61440, "Bridge priority in increments of 4096", "priority")},
     summary="Turn Spanning Tree on or off and set the bridge priority",
     details="The lowest priority wins the root election. root primary sets 24576 and root secondary 28672. " + ONE_TREE,
     objective="Choose the root bridge",
     examples=[("spanning-tree vlan 1-4094 priority 4096", "Make this switch the likely root"),
               ("spanning-tree vlan 1 root primary", "The same idea with a preset value")],
     mistakes=[("A priority that is not a multiple of 4096", "Use 0, 4096, 8192 and so on")],
     verify=["show spanning-tree"], topics=("cli16",), lab="cli-stp")
def spanning_vlan(ctx, a):
    settings = ctx.device["stp"]
    priority = a.has("priority")
    if a.negated:
        if priority:
            settings["priority"] = 32768
        else:
            settings["enabled"] = False
    elif priority:
        if a["priority"] % STEP:
            raise Refused("% Bridge Priority must be in increments of 4096.", outcome=outcomes.VALUE)
        settings["priority"] = a["priority"]
    elif a.has("root"):
        settings["priority"] = 24576 if a.has("primary") else 28672
    else:
        settings["enabled"] = True
    ctx.note(ONE_TREE)
    ctx.change(links=True)


@ios("spanning.cost", "spanning-tree cost <cost>", no="spanning-tree cost", modes=INTERFACE_MODES, devices=SWITCHES,
     group="Switching", words=WORDS, args={"cost": args.number(1, 200_000_000, "Path cost", "cost")},
     summary="Set the Spanning Tree cost of a port", details="A higher cost makes the port a less attractive path.",
     objective="Steer which link is blocked", examples=[("spanning-tree cost 100", "Make this path expensive")],
     verify=["show spanning-tree"], topics=("cli16",), lab="cli-stp")
def spanning_cost(ctx, a):
    for name in ctx.session.targets:
        entry(ctx, name)["cost"] = None if a.negated else a["cost"]
    ctx.change(links=True)
