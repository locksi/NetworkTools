"""The eight guided labs.

Each builder returns, for one seed, the starting network, what must be true at
the end and one reference solution. Grading checks behaviour and requirements,
never equality with the reference; the reference exists to prove solvability.
"""

import copy
import random
from dataclasses import dataclass

from . import topology


@dataclass(frozen=True)
class Lab:
    slug: str
    title: str
    summary: str
    objectives: tuple      # learning objectives
    topics: tuple          # learning topics scheduled for review
    build: object


def _device(device_id, kind, name, x, y, **extra):
    return {"id": device_id, "type": kind, "name": name, "x": x, "y": y, **extra}


def _host(device_id, name, x, y, ip="", prefix=None, gateway="", kind="pc"):
    return _device(device_id, kind, name, x, y, gateway=gateway,
                   interfaces=[{"name": "Eth0", "ip": ip, "prefix": prefix if ip else None}])


def _router(device_id, name, x, y, *ports, routes=()):
    interfaces = [{"name": f"Gi0/{n}", "ip": ip, "prefix": prefix if ip else None}
                  for n, (ip, prefix) in enumerate(ports)]
    return _device(device_id, "router", name, x, y, interfaces=interfaces,
                   routes=[{"prefix": p, "next_hop": h} for p, h in routes])


def _switch(device_id, name, x, y):
    return _device(device_id, "switch", name, x, y)


def _cable(a, pa, b, pb):
    return {"a": [a, pa], "b": [b, pb]}


def _solve(start, cables=(), ips=None, gateways=None, routes=None, prefixes=None):
    """A reference solution: the start with the stated changes applied."""
    done = copy.deepcopy(start)
    by_id = {d["id"]: d for d in done["devices"]}
    done["links"] += list(cables)
    for (device_id, port), (ip, prefix) in (ips or {}).items():
        item = next(i for i in by_id[device_id]["interfaces"] if i["name"] == port)
        item["ip"], item["prefix"] = ip, prefix
    for device_id, gateway in (gateways or {}).items():
        by_id[device_id]["gateway"] = gateway
    for device_id, entries in (routes or {}).items():
        by_id[device_id]["routes"] = [{"prefix": p, "next_hop": h} for p, h in entries]
    return topology.normalise(done)


# Objective builders. Text is what the learner is asked to achieve, never how.
def cabled(a, b, text):
    return {"type": "cabled", "a": a, "b": b, "text": text}


def on_switch(device, switch, text):
    return cabled(device, switch, text)


def addressed(device, network, text):
    return {"type": "address", "device": device, "network": network, "text": text}


def kept(device, port, ip, prefix, text):
    return {"type": "kept", "device": device, "port": port, "ip": ip, "prefix": prefix, "text": text}


def reaches(a, b, text):
    return {"type": "ping", "a": a, "b": b, "text": text}


def isolated(a, b, text):
    return {"type": "isolated", "a": a, "b": b, "text": text}


def ran(a, b, text):
    return {"type": "ran", "a": a, "b": b, "text": text}


def no_router(text):
    return {"type": "no_router", "text": text}


def question(key, text, choices, answer):
    return {"type": "question", "id": key, "text": text, "choices": choices, "answer": answer}


def _nets(rng, count):
    """Distinct 192.168.x.0/24 networks as (prefix text, "192.168.x.")."""
    return [(f"192.168.{n}.0/24", f"192.168.{n}.") for n in rng.sample(range(1, 250), count)]


def _hosts(rng, count, low=10, high=240):
    return rng.sample(range(low, high), count)


def direct(seed):
    rng = random.Random(seed)
    (net, base), = _nets(rng, 1)
    a, b = _hosts(rng, 2)
    start = {"devices": [_host("pc1", "PC1", 0, 0), _host("pc2", "PC2", 360, 0, kind="laptop")], "links": []}
    return {
        "start": topology.normalise(start),
        "solution": _solve(start, [_cable("pc1", "Eth0", "pc2", "Eth0")],
                           {("pc1", "Eth0"): (f"{base}{a}", 24), ("pc2", "Eth0"): (f"{base}{b}", 24)}),
        "brief": f"Two computers need to talk, using the network {net}. Nothing is set up yet.",
        "steps": ["Connect the two computers with one cable.", f"Give each an address in {net}.",
                  "Ping one from the other and read the events."],
        "hints": ["Both computers need an address, not just the sender.",
                  "Two hosts on one network use the same mask and need no gateway.",
                  f"Try {base}{a} and {base}{b}, mask 255.255.255.0."],
        "objectives": [
            cabled("pc1", "pc2", "PC1 and PC2 are cabled together"),
            addressed("pc1", net, f"PC1 has a usable address in {net} with the matching mask"),
            addressed("pc2", net, f"PC2 has a usable address in {net} with the matching mask"),
            reaches("pc1", "pc2", "PC1 can ping PC2"),
            question("gw", "Why is no default gateway needed here?",
                     [("local", "Both addresses are on the same network"),
                      ("cable", "A direct cable never uses IP addresses"),
                      ("laptop", "Laptops do not use gateways")], "local"),
        ],
        "explanation": [
            "PC1 compares the destination with its own mask and finds it on the local network.",
            "So it broadcasts an ARP request, learns PC2's MAC address, and sends the echo request straight "
            "to it. PC2 does the same calculation for the reply.",
        ],
    }


def switching(seed):
    rng = random.Random(seed)
    (net, base), = _nets(rng, 1)
    a, b, c = _hosts(rng, 3)
    start = {"devices": [_switch("sw1", "SW1", 200, 0), _host("pc1", "PC1", 0, 160, f"{base}{a}", 24),
                         _host("pc2", "PC2", 200, 200, f"{base}{b}", 24), _host("pc3", "PC3", 400, 160)],
             "links": [_cable("pc1", "Eth0", "sw1", "Port1")]}
    return {
        "start": topology.normalise(start),
        "solution": _solve(start, [_cable("pc2", "Eth0", "sw1", "Port2"), _cable("pc3", "Eth0", "sw1", "Port3")],
                           {("pc3", "Eth0"): (f"{base}{c}", 24)}),
        "brief": f"Three computers share the network {net} through one switch. The job is half done.",
        "steps": ["Cable every computer to SW1.", "Address PC3.", "Look at SW1's MAC table: it is empty.",
                  "Ping PC2 from PC1, then look at the table again and step through the events."],
        "hints": ["Check which computers have no cable.", f"PC3 needs an address in {net}.",
                  "A switch learns from the source address of each frame it receives."],
        "objectives": [
            on_switch("pc1", "sw1", "PC1 is cabled to SW1"), on_switch("pc2", "sw1", "PC2 is cabled to SW1"),
            on_switch("pc3", "sw1", "PC3 is cabled to SW1"),
            addressed("pc3", net, f"PC3 has a usable address in {net}"),
            reaches("pc1", "pc2", "PC1 can ping PC2"), reaches("pc1", "pc3", "PC1 can ping PC3"),
            ran("pc1", "pc2", "You ran a ping from PC1 to PC2 and it succeeded"),
            question("learn", "What does a switch use to fill its MAC address table?",
                     [("source", "The source MAC of frames arriving on each port"),
                      ("dest", "The destination MAC of frames it sends"),
                      ("ip", "The IP addresses inside packets")], "source"),
            question("flood", "A unicast frame arrives for a MAC the switch has not learned. What happens?",
                     [("drop", "It is dropped"), ("flood", "It is sent out of every other working port"),
                      ("back", "It is returned to the sender")], "flood"),
        ],
        "explanation": [
            "The table starts empty. PC1's ARP broadcast teaches SW1 where PC1 is, and is flooded to the "
            "other ports.",
            "PC2's reply teaches SW1 where PC2 is. From then on frames between them go out of one port only.",
        ],
    }


def arp_lab(seed):
    rng = random.Random(seed)
    (net, base), = _nets(rng, 1)
    a, b, s = _hosts(rng, 3)
    start = {"devices": [_switch("sw1", "SW1", 200, 0), _host("pc1", "PC1", 0, 160, f"{base}{a}", 24),
                         _host("pc2", "PC2", 200, 200, f"{base}{b}", 24),
                         _host("srv", "Server1", 400, 160, f"{base}{s}", 24, kind="server")],
             "links": [_cable("pc1", "Eth0", "sw1", "Port1"), _cable("pc2", "Eth0", "sw1", "Port2"),
                       _cable("srv", "Eth0", "sw1", "Port3")]}
    return {
        "start": topology.normalise(start),
        "solution": topology.normalise(start),
        "brief": f"Everything on {net} is already working. Your task is to watch how PC1 finds Server1.",
        "steps": [f"Ping Server1 ({base}{s}) from PC1 and step through the events.",
                  "Open PC1's ARP table.", "Ping again and compare the number of events.",
                  "Clear the ARP caches with Reset, and repeat."],
        "hints": ["Watch the destination MAC of the very first frame.",
                  "Only one device replies to an ARP request.", "Compare the first and second ping."],
        "objectives": [
            ran("pc1", "srv", "You ran a successful ping from PC1 to Server1"),
            reaches("pc1", "srv", "PC1 can still ping Server1"),
            question("dst", "Which destination MAC does an ARP request use?",
                     [("bcast", "ff:ff:ff:ff:ff:ff (broadcast)"), ("server", "Server1's MAC"),
                      ("switch", "The switch's MAC")], "bcast"),
            question("who", "Who sends the ARP reply?",
                     [("owner", "The device that owns the requested IP address"), ("switch", "The switch"),
                      ("all", "Every device that hears the request")], "owner"),
            question("again", "On the second ping, why is there no ARP request?",
                     [("cache", "PC1 still has the answer in its ARP cache"),
                      ("switch", "The switch answers from its MAC table"),
                      ("icmp", "ICMP never needs ARP")], "cache"),
        ],
        "explanation": [
            "PC1 knows the destination IP but not the MAC address, so it asks everyone on the LAN.",
            "PC2 hears the question and ignores it. Server1 owns the address, so it replies directly to PC1.",
            "Both keep what they learned, which is why the second exchange is shorter.",
        ],
    }


def subnets(seed):
    rng = random.Random(seed)
    (net_a, base_a), (net_b, base_b) = _nets(rng, 2)
    a, b = _hosts(rng, 2)
    start = {"devices": [_switch("sw1", "SW1", 200, 0), _host("pc1", "PC1", 0, 160),
                         _host("pc2", "PC2", 400, 160)],
             "links": [_cable("pc1", "Eth0", "sw1", "Port1"), _cable("pc2", "Eth0", "sw1", "Port2")]}
    return {
        "start": topology.normalise(start),
        "solution": _solve(start, ips={("pc1", "Eth0"): (f"{base_a}{a}", 24),
                                       ("pc2", "Eth0"): (f"{base_b}{b}", 24)}),
        "brief": f"Put PC1 in {net_a} and PC2 in {net_b}, on the same switch with no router. "
                 "Then find out why they cannot talk.",
        "steps": ["Address both computers.", "Ping PC2 from PC1.",
                  "Read the failure explanation and the events."],
        "hints": ["How many frames left PC1?", "What does PC1 do with a destination outside its subnet?",
                  "It needs a next hop, and there is nothing that could be one."],
        "objectives": [
            addressed("pc1", net_a, f"PC1 has an address in {net_a}"),
            addressed("pc2", net_b, f"PC2 has an address in {net_b}"),
            no_router("No router has been added"),
            isolated("pc1", "pc2", "PC1 cannot reach PC2"),
            question("why", "Why does the ping fail?",
                     [("gateway", "PC2 is outside PC1's subnet and PC1 has no next hop to send to"),
                      ("switch", "A switch cannot carry two IP networks' frames"),
                      ("arp", "PC2 refused PC1's ARP request")], "gateway"),
            question("sent", "What did PC1 put on the wire when you pinged?",
                     [("nothing", "Nothing at all"), ("arp", "An ARP request for PC2"),
                      ("icmp", "An echo request to PC2")], "nothing"),
        ],
        "explanation": [
            "The cable path is fine, but PC1 decides by its mask that PC2 is remote.",
            "A remote destination is handed to a default gateway. There is none, so nothing is sent.",
        ],
    }


def _routed(rng):
    """PC1 - SW1 - R1 - SW2 - PC2, fully configured and working."""
    (net_a, base_a), (net_b, base_b) = _nets(rng, 2)
    a, b = _hosts(rng, 2)
    start = {"devices": [
        _host("pc1", "PC1", 0, 150, f"{base_a}{a}", 24, f"{base_a}1"), _switch("sw1", "SW1", 120, 40),
        _router("r1", "R1", 280, 0, (f"{base_a}1", 24), (f"{base_b}1", 24)),
        _switch("sw2", "SW2", 440, 40), _host("pc2", "PC2", 560, 150, f"{base_b}{b}", 24, f"{base_b}1")],
        "links": [_cable("pc1", "Eth0", "sw1", "Port1"), _cable("sw1", "Port2", "r1", "Gi0/0"),
                  _cable("r1", "Gi0/1", "sw2", "Port1"), _cable("sw2", "Port2", "pc2", "Eth0")]}
    return start, (net_a, base_a, a), (net_b, base_b, b)


def routing(seed):
    rng = random.Random(seed)
    working, (net_a, base_a, a), (net_b, base_b, b) = _routed(rng)
    start = copy.deepcopy(working)
    del start["links"][2]
    for device in start["devices"]:
        if device["type"] == "router":
            for item in device["interfaces"]:
                item["ip"], item["prefix"] = "", None
        elif device["type"] == "pc":
            device["gateway"] = ""
    return {
        "start": topology.normalise(start),
        "solution": topology.normalise(working),
        "brief": f"Join {net_a} (left) and {net_b} (right) through R1.",
        "steps": ["Finish the cabling.", "Give R1 an address in each network.",
                  "Give each computer its default gateway.", "Ping in both directions."],
        "hints": ["Follow the path from PC1 to PC2 and look for a missing cable.",
                  "Each router interface needs an address in the network it connects to.",
                  "A computer's gateway is the router's address on its own side."],
        "objectives": [
            cabled("r1", "sw2", "R1 is cabled to SW2"),
            addressed("r1", net_a, f"R1 has an address in {net_a}"),
            addressed("r1", net_b, f"R1 has an address in {net_b}"),
            addressed("pc1", net_a, f"PC1 is addressed in {net_a}"),
            addressed("pc2", net_b, f"PC2 is addressed in {net_b}"),
            reaches("pc1", "pc2", "PC1 can ping PC2"), reaches("pc2", "pc1", "PC2 can ping PC1"),
        ],
        "explanation": [
            "Each computer sends remote traffic to its gateway: the router's interface on the same subnet.",
            "R1 has both networks directly connected, so it needs no static routes. It changes the MAC "
            "addresses and lowers the TTL; the IP addresses stay the same end to end.",
        ],
    }


def gateway(seed):
    rng = random.Random(seed)
    working, (net_a, base_a, a), (net_b, base_b, b) = _routed(rng)
    working["devices"].append(_host("pc3", "PC3", 0, 260, f"{base_a}{(a % 200) + 11 if a < 200 else 9}", 24,
                                    f"{base_a}1"))
    working["links"].append(_cable("pc3", "Eth0", "sw1", "Port3"))
    wrong = rng.choice((f"{base_a}{250 + rng.randrange(4)}", f"{base_b}1", f"{base_a}{2 + rng.randrange(6)}"))
    start = copy.deepcopy(working)
    start["devices"][0]["gateway"] = wrong
    return {
        "start": topology.normalise(start),
        "solution": topology.normalise(working),
        "brief": "A user reports that PC1 can reach PC3 next to it, but nothing in the other network. "
                 "PC3 works fine.",
        "steps": ["Reproduce the fault with two pings.", "Compare PC1's settings with PC3's.",
                  "Fix PC1 and verify."],
        "hints": ["Local traffic works, so cabling and PC1's address are probably fine.",
                  "Which setting is only used for remote destinations?",
                  "PC1's gateway must be R1's address on PC1's network."],
        "objectives": [
            kept("r1", "Gi0/0", f"{base_a}1", 24, "R1 keeps its configuration"),
            kept("r1", "Gi0/1", f"{base_b}1", 24, "R1's other interface is unchanged"),
            addressed("pc1", net_a, f"PC1 is addressed in {net_a}"),
            addressed("pc2", net_b, f"PC2 is addressed in {net_b}"),
            reaches("pc1", "pc3", "PC1 can ping PC3"), reaches("pc1", "pc2", "PC1 can ping PC2"),
            question("scope", "Which traffic is affected by a wrong default gateway?",
                     [("remote", "Only traffic to other networks"), ("all", "All traffic"),
                      ("local", "Only traffic on the local network")], "remote"),
        ],
        "explanation": [
            f"PC1's gateway was {wrong}, which is not R1's address on PC1's network.",
            "Local destinations never use the gateway, which is why PC3 was still reachable.",
        ],
    }


def mask(seed):
    rng = random.Random(seed)
    (net, base), = _nets(rng, 1)
    low, other = _hosts(rng, 2, 10, 120)
    high = rng.randrange(140, 250)
    broken = rng.choice(("pc2", "pc1"))
    # The host with the narrow mask sits in the other half from its peer.
    first, second = (high, low) if broken == "pc1" else (low, high)
    working = {"devices": [_switch("sw1", "SW1", 200, 0), _host("pc1", "PC1", 0, 160, f"{base}{first}", 24),
                           _host("pc2", "PC2", 400, 160, f"{base}{second}", 24),
                           _host("pc3", "PC3", 200, 220, f"{base}{other if other != low else low + 1}", 24)],
               "links": [_cable("pc1", "Eth0", "sw1", "Port1"), _cable("pc2", "Eth0", "sw1", "Port2"),
                         _cable("pc3", "Eth0", "sw1", "Port3")]}
    start = copy.deepcopy(working)
    next(d for d in start["devices"] if d["id"] == broken)["interfaces"][0]["prefix"] = 25
    return {
        "start": topology.normalise(start),
        "solution": topology.normalise(working),
        "brief": f"All three computers should be on {net} (mask 255.255.255.0). Pings between PC1 and PC2 "
                 "fail, yet the cabling is fine.",
        "steps": ["Ping PC2 from PC1 and note how far the request gets.", "Ping PC1 from PC2 and compare.",
                  "Find the incorrect setting and fix it."],
        "hints": ["Does the request arrive? Read the explanation carefully.",
                  "Each computer judges “local or remote” with its own mask.",
                  "Compare the masks of all three computers."],
        "objectives": [
            addressed("pc1", net, f"PC1 is configured for {net}"),
            addressed("pc2", net, f"PC2 is configured for {net}"),
            addressed("pc3", net, f"PC3 is configured for {net}"),
            reaches("pc1", "pc2", "PC1 can ping PC2"), reaches("pc2", "pc1", "PC2 can ping PC1"),
            reaches("pc3", "pc2", "PC3 can ping PC2"),
        ],
        "explanation": [
            f"{'PC1' if broken == 'pc1' else 'PC2'} had a /25 mask, so it believed the other half of the /24 "
            "was a remote network and, with no gateway, would not send there.",
            "Depending on which side starts, the request either never leaves or arrives and gets no reply.",
        ],
    }


def static_routing(seed):
    rng = random.Random(seed)
    (net_a, base_a), (net_b, base_b) = _nets(rng, 2)
    a, b = _hosts(rng, 2)
    link = f"10.{rng.randrange(256)}.{rng.randrange(256)}."
    start = {"devices": [
        _host("pc1", "PC1", 0, 150, f"{base_a}{a}", 24, f"{base_a}1"),
        _router("r1", "R1", 180, 0, (f"{base_a}1", 24), (f"{link}1", 30)),
        _router("r2", "R2", 420, 0, (f"{link}2", 30), (f"{base_b}1", 24)),
        _host("pc2", "PC2", 600, 150, f"{base_b}{b}", 24, f"{base_b}1")],
        "links": [_cable("pc1", "Eth0", "r1", "Gi0/0"), _cable("r1", "Gi0/1", "r2", "Gi0/0"),
                  _cable("r2", "Gi0/1", "pc2", "Eth0")]}
    forward = (net_b, f"{link}2")
    back = (net_a, f"{link}1")
    solution = _solve(start, routes={"r1": [forward], "r2": [back]})
    half = rng.choice((True, False))
    if half:
        start["devices"][1]["routes"] = [{"prefix": forward[0], "next_hop": forward[1]}]
    return {
        "start": topology.normalise(start),
        "solution": solution,
        "brief": f"{net_a} hangs off R1 and {net_b} off R2. The routers are linked by {link}0/30. "
                 + ("Someone started the routing, but pings still fail." if half else
                    "No routes have been configured."),
        "steps": ["Ping PC2 from PC1 and read where it stops.",
                  "Check each router's routing table.", "Add the routes needed in both directions."],
        "hints": ["A router only knows its connected networks until you tell it more.",
                  "The reply needs a route too.",
                  "The next hop is the other router's address on the link between them."],
        "objectives": [
            kept("r1", "Gi0/0", f"{base_a}1", 24, "Router addresses are unchanged (R1 LAN)"),
            kept("r2", "Gi0/1", f"{base_b}1", 24, "Router addresses are unchanged (R2 LAN)"),
            addressed("pc1", net_a, f"PC1 is addressed in {net_a}"),
            addressed("pc2", net_b, f"PC2 is addressed in {net_b}"),
            reaches("pc1", "pc2", "PC1 can ping PC2"), reaches("pc2", "pc1", "PC2 can ping PC1"),
        ],
        "explanation": [
            f"R1 needs a route to {net_b} via {link}2, and R2 a route back to {net_a} via {link}1.",
            "A default route on either router would also work, because there is only one way out.",
        ],
    }


LABS = {lab.slug: lab for lab in (
    Lab("direct", "Direct host communication", "Connect two computers and make them talk.",
        ("Address hosts on one network", "Know when no gateway is needed"), ("boundaries",), direct),
    Lab("switching", "Basic switching", "Connect computers to a switch and watch it learn.",
        ("Cable a LAN", "Explain MAC learning and flooding"), ("boundaries",), switching),
    Lab("arp", "ARP discovery", "Follow how a computer finds another's MAC address.",
        ("Explain ARP requests, replies and caching",), ("trouble",), arp_lab),
    Lab("subnets", "Different subnets", "Find out why two cabled computers cannot talk.",
        ("Decide local or remote from the mask",), ("boundaries", "network"), subnets),
    Lab("routing", "Basic routing", "Join two networks with a router.",
        ("Address router interfaces", "Set default gateways"), ("network", "trouble"), routing),
    Lab("gateway", "Incorrect default gateway", "Local traffic works, remote traffic does not.",
        ("Isolate a gateway fault",), ("trouble",), gateway),
    Lab("mask", "Incorrect subnet mask", "Diagnose a one-sided failure.",
        ("Recognise asymmetric failures from a wrong mask",), ("mask", "trouble"), mask),
    Lab("static", "Static routing", "Route between networks through two routers.",
        ("Write forward and return routes",), ("network", "trouble"), static_routing),
)}
