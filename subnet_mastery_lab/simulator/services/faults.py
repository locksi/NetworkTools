"""Troubleshooting scenarios: a working network with faults injected.

Every scenario starts from a network that meets all of its requirements. A fault
is kept only if, on its own, it makes at least one requirement fail, so each one
matters and undoing them all is always a solution.
"""

import copy
import random

from . import grading, topology
from .scenes import access, document, host, router, sub, svi, switch, trunk
from .switch_labs import (member, reaches, root_is, root_port, routing_on, stp_on, subif, svi_up, trunked)

LEVELS = {"beginner": ("Beginner", 1, 1), "intermediate": ("Intermediate", 2, 3), "advanced": ("Advanced", 4, 6)}
USERS = ("a", "b", "c", "d")


def _dev(doc, device_id):
    return next(d for d in doc["devices"] if d["id"] == device_id)


def _port(doc, device_id, name):
    return next(i for i in _dev(doc, device_id)["interfaces"] if i["name"] == name)


def _pc(device_id, x, y, vlan, last):
    return host(device_id, x, y, f"192.168.{vlan}.{last}/24", f"192.168.{vlan}.1")


# --- working networks -----------------------------------------------------------

def campus(va, vb, vc):
    """A multilayer core with two access switches in a redundant triangle."""
    uplinks = {"Port23": trunk(), "Port24": trunk(), "Port1": access(va), "Port2": access(vb)}
    doc = document(
        [switch("core", 450, 80, (va, vb, vc), {"Port23": trunk(), "Port24": trunk(), "Port1": access(vc)},
                kind="l3switch", priority=4096, ip_routing=True,
                svis=[svi(n, f"192.168.{n}.1/24") for n in (va, vb, vc)]),
         switch("sw1", 250, 260, (va, vb, vc), uplinks, priority=8192),
         switch("sw2", 650, 260, (va, vb, vc), uplinks),
         _pc("a", 90, 420, va, 11), _pc("b", 320, 440, vb, 12), _pc("c", 580, 440, va, 13),
         _pc("d", 810, 420, vb, 14), host("srv", 720, 80, f"192.168.{vc}.20/24", f"192.168.{vc}.1", "server",
                                          "Server")],
        ("core:Port23", "sw1:Port23"), ("core:Port24", "sw2:Port23"), ("sw1:Port24", "sw2:Port24"),
        ("a", "sw1:Port1"), ("b", "sw1:Port2"), ("c", "sw2:Port1"), ("d", "sw2:Port2"), ("srv", "core:Port1"))
    goals = [reaches("a", "c", "A can reach C"), reaches("b", "d", "B can reach D"),
             *[reaches(u, "srv", f"{u.upper()} can reach the server") for u in USERS],
             reaches("a", "d", "A can reach D across VLANs"),
             root_is("core", "The core switch is the root bridge"), stp_on("Spanning Tree is enabled"),
             routing_on("core", "The core routes between VLANs"),
             *[svi_up("core", n, f"Vlan{n} is up") for n in (va, vb, vc)],
             root_port("sw1", "core", "SW1 reaches the root over its direct uplink"),
             root_port("sw2", "core", "SW2 reaches the root over its direct uplink"),
             trunked("core", "sw1", "Core–SW1 carries all VLANs, native VLAN 1", (va, vb, vc), native=1),
             trunked("core", "sw2", "Core–SW2 carries all VLANs, native VLAN 1", (va, vb, vc), native=1),
             trunked("sw1", "sw2", "SW1–SW2 carries the user VLANs, native VLAN 1", (va, vb), native=1),
             *[member(u, {"a": va, "b": vb, "c": va, "d": vb}[u], f"{u.upper()} is in its department VLAN")
               for u in USERS]]
    addressing = [f"VLAN {n}: 192.168.{n}.0/24, gateway 192.168.{n}.1" for n in (va, vb, vc)]
    addressing += [f"Departments: A, C in VLAN {va}; B, D in VLAN {vb}; server in VLAN {vc}.",
                   "Design: the core is the root; each access switch uses its direct uplink; native VLAN 1."]
    return doc, goals, addressing


def branch(va, vb):
    """Two access switches and a router-on-a-stick."""
    hosts = {"Port1": access(va), "Port2": access(vb)}
    doc = document(
        [switch("sw1", 280, 220, (va, vb), {**hosts, "Port23": trunk(), "Port24": trunk()}),
         switch("sw2", 620, 220, (va, vb), {**hosts, "Port24": trunk()}),
         router("r1", 280, 50, [sub("Gi0/0", va, f"192.168.{va}.1/24"), sub("Gi0/0", vb, f"192.168.{vb}.1/24")]),
         _pc("a", 120, 420, va, 11), _pc("b", 350, 440, vb, 12), _pc("c", 540, 440, va, 13),
         _pc("d", 770, 420, vb, 14)],
        ("r1:Gi0/0", "sw1:Port23"), ("sw1:Port24", "sw2:Port24"), ("a", "sw1:Port1"), ("b", "sw1:Port2"),
        ("c", "sw2:Port1"), ("d", "sw2:Port2"))
    goals = [reaches("a", "c", "A can reach C"), reaches("b", "d", "B can reach D"),
             reaches("a", "b", "A can reach B across VLANs"), reaches("c", "d", "C can reach D across VLANs"),
             reaches("d", "a", "D can reach A"), subif("r1", va, f"R1 routes VLAN {va}"),
             subif("r1", vb, f"R1 routes VLAN {vb}"),
             trunked("sw1", "sw2", "SW1–SW2 carries both VLANs, native VLAN 1", (va, vb), native=1),
             trunked("sw1", "r1", "SW1–R1 is a trunk for both VLANs", (va, vb)),
             *[member(u, {"a": va, "b": vb, "c": va, "d": vb}[u], f"{u.upper()} is in its department VLAN")
               for u in USERS]]
    addressing = [f"VLAN {n}: 192.168.{n}.0/24, gateway 192.168.{n}.1 (R1)" for n in (va, vb)]
    addressing.append(f"Departments: A, C in VLAN {va}; B, D in VLAN {vb}; native VLAN 1.")
    return doc, goals, addressing


# --- faults -----------------------------------------------------------------------
# Each returns (what was wrong, [area hint, device hint], resource it touched).

def _user(rng, doc, kind):
    user = rng.choice(USERS)
    link = next(l for l in doc["links"] if l["a"][0] == user or l["b"][0] == user)
    switch_id, port = link["b"] if link["a"][0] == user else link["a"]
    return user, switch_id, port


def access_vlan(doc, rng, info):
    user, sw, port = _user(rng, doc, info)
    item = _port(doc, sw, port)
    item["vlan"] = next(v for v in info["vlans"] if v != item["vlan"])
    return (f"{sw.upper()} {port} was in the wrong access VLAN.",
            ["A host is in the wrong broadcast domain.", f"Check the access ports on {sw.upper()}."], f"{sw}/{port}")


def missing_vlan(doc, rng, info):
    sw, number = rng.choice(("sw1", "sw2")), rng.choice(info["vlans"][:2])
    device = _dev(doc, sw)
    device["vlans"] = [v for v in device["vlans"] if v["id"] != number]
    return (f"VLAN {number} had been deleted from {sw.upper()}.",
            ["A switch does not know about one of the VLANs.", f"Compare the VLAN list of {sw.upper()}."],
            f"{sw}/vlan")


def native_mismatch(doc, rng, info):
    sw = rng.choice(("sw1", "sw2"))
    number = info["vlans"][0]
    _port(doc, sw, "Port24")["native"] = number
    return (f"{sw.upper()} Port24 used native VLAN {number}; the other end used 1.",
            ["Untagged traffic changes VLAN somewhere.", "Compare both ends of the SW1–SW2 trunk."], f"{sw}/Port24")


def not_allowed(doc, rng, info):
    sw = rng.choice(("sw1", "sw2"))
    port = rng.choice([p for p in ("Port23", "Port24") if _port(doc, sw, p)["mode"] == "trunk"])
    keep = rng.sample(info["vlans"][:2], 1)
    _port(doc, sw, port)["allowed"] = ",".join(map(str, keep))
    return (f"{sw.upper()} {port} only allowed VLAN {keep[0]}.",
            ["A trunk filters a VLAN.", f"Check the allowed lists on {sw.upper()}."], f"{sw}/{port}")


def trunk_mode(doc, rng, info):
    sw = rng.choice(("sw1", "sw2"))
    port = rng.choice([p for p in ("Port23", "Port24") if _port(doc, sw, p)["mode"] == "trunk"])
    _port(doc, sw, port).update(mode="access", vlan=1)
    return (f"{sw.upper()} {port} was an access port instead of a trunk.",
            ["One end of an inter-switch or uplink cable is not tagging.", f"Check port modes on {sw.upper()}."],
            f"{sw}/{port}")


def subnet_mask(doc, rng, info):
    user = rng.choice(USERS)
    _port(doc, user, "Eth0")["prefix"] = 29
    return (f"{user.upper()} had a /29 mask instead of /24.",
            ["One host misjudges what is local.", f"Check the IP settings of {user.upper()}."], f"{user}/ip")


def wrong_gateway(doc, rng, info):
    user = rng.choice(USERS)
    device = _dev(doc, user)
    device["gateway"] = device["gateway"].rsplit(".", 1)[0] + ".254"
    return (f"{user.upper()} had the wrong default gateway.",
            ["Local traffic works for one host but not remote traffic.", f"Check {user.upper()}'s gateway."],
            f"{user}/gw")


def missing_subinterface(doc, rng, info):
    router_ = _dev(doc, "r1")
    gone = router_["subinterfaces"].pop(rng.randrange(len(router_["subinterfaces"])))
    return (f"R1 had no subinterface for VLAN {gone['vlan']}.",
            ["One VLAN has no gateway.", "Look at R1's subinterfaces."], "r1/sub")


def encapsulation(doc, rng, info):
    item = rng.choice(_dev(doc, "r1")["subinterfaces"])
    right = item["vlan"]
    item["vlan"] = right + 1
    return (f"R1 subinterface .{item['number']} used encapsulation VLAN {right + 1} instead of {right}.",
            ["The router is not listening to one VLAN's tag.", "Check the 802.1Q VLAN of each subinterface."],
            "r1/sub")


def routing_disabled(doc, rng, info):
    _dev(doc, "core")["ip_routing"] = False
    return ("IP routing was disabled on the core.",
            ["VLANs work internally but not with each other.", "Look at the core's Routing tab."], "core/routing")


def svi_down(doc, rng, info):
    item = rng.choice(_dev(doc, "core")["svis"])
    item["enabled"] = False
    return (f"Vlan{item['vlan']} on the core was shut down.",
            ["One VLAN has lost its gateway.", "Check the status of the core's VLAN interfaces."], "core/svi")


def unexpected_root(doc, rng, info):
    sw = rng.choice(("sw1", "sw2"))
    _dev(doc, sw)["stp"]["priority"] = 0
    return (f"{sw.upper()} had priority 0 and had taken over as root bridge.",
            ["Traffic is taking an unplanned path.", "Find the root bridge."], "stp/priority")


def port_cost(doc, rng, info):
    sw = rng.choice(("sw1", "sw2"))
    _port(doc, sw, "Port23")["cost"] = 200
    return (f"{sw.upper()} Port23 had an STP cost of 200, pushing traffic the long way round.",
            ["One switch ignores its direct uplink.", f"Check STP costs on {sw.upper()}."], f"{sw}/Port23")


def disconnected(doc, rng, info):
    user, sw, port = _user(rng, doc, info)
    _port(doc, sw, port)["enabled"] = False
    return (f"{sw.upper()} {port} was administratively shut down.",
            ["A host has no link.", f"Check interface states on {sw.upper()}."], f"{sw}/{port}")


BOTH = ("access_vlan", "missing_vlan", "native_mismatch", "not_allowed", "trunk_mode", "subnet_mask",
        "wrong_gateway", "disconnected")
FAULTS = {f.__name__: f for f in (
    access_vlan, missing_vlan, native_mismatch, not_allowed, trunk_mode, subnet_mask, wrong_gateway,
    missing_subinterface, encapsulation, routing_disabled, svi_down, unexpected_root, port_cost, disconnected)}
SUITS = {"branch": (*BOTH, "missing_subinterface", "encapsulation"),
         "campus": (*BOTH, "routing_disabled", "svi_down", "unexpected_root", "port_cost")}
# The modules a fault exercises, for review scheduling.
TOPICS = {"access_vlan": "net07", "missing_vlan": "net06", "native_mismatch": "net10", "not_allowed": "net11",
          "trunk_mode": "net08", "subnet_mask": "net12", "wrong_gateway": "net12", "missing_subinterface": "net13",
          "encapsulation": "net13", "routing_disabled": "net14", "svi_down": "net14", "unexpected_root": "net16",
          "port_cost": "net16", "disconnected": "net01"}


def breaks(doc, goals):
    return not grading.grade(topology.normalise(doc), goals)["passed"]


def generate(level, seed, must_include=None):
    """A solvable scenario for a level; ``must_include`` forces one fault type."""
    title, low, high = LEVELS[level]
    rng = random.Random(f"{level}/{seed}")
    templates = [t for t, suits in SUITS.items() if must_include in (None, *suits)]
    name = rng.choice(templates)
    numbers = sorted(rng.sample((10, 20, 30, 40, 50, 60), 3))
    working, goals, addressing = campus(*numbers) if name == "campus" else branch(*numbers[:2])
    info = {"vlans": numbers if name == "campus" else numbers[:2]}
    wanted = rng.randint(low, high)
    codes = list(SUITS[name])
    rng.shuffle(codes)
    if must_include:
        codes.remove(must_include)
        codes.insert(0, must_include)
    broken, used, chosen = copy.deepcopy(working), set(), []
    for code in codes * 3:
        if len(chosen) >= wanted:
            break
        if any(f["code"] == code for f in chosen):
            continue
        state = rng.getstate()
        alone = copy.deepcopy(working)
        what, hints, resource = FAULTS[code](alone, rng, info)
        if resource in used or not breaks(alone, goals):
            continue
        rng.setstate(state)          # repeat exactly the same choice on the combined network
        FAULTS[code](broken, rng, info)
        used.add(resource)
        chosen.append({"code": code, "what": what, "hints": hints, "topic": TOPICS[code]})
    if len(chosen) < low:
        raise ValueError(f"Could not build a {level} scenario from seed {seed}.")
    return {
        "level": level, "template": name, "title": f"{title} fault finding",
        "start": topology.normalise(broken), "solution": working, "objectives": goals, "faults": chosen,
        "addressing": addressing,
        "brief": (f"Users report problems on the {'campus' if name == 'campus' else 'branch'} network. "
                  f"There {'is 1 fault' if len(chosen) == 1 else f'are {len(chosen)} faults'} to find and fix. "
                  "The requirements describe how the network should behave."),
        "hints": [f["hints"][0] for f in chosen] + [f["hints"][1] for f in chosen],
    }
