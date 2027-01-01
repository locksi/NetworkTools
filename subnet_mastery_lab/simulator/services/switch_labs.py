"""The twenty switching labs.

Each builder returns, for one seed, the starting network, the requirements and a
reference solution. Grading tests how the network behaves and what was asked to
be configured, so other valid solutions pass; the reference proves solvability.
"""

import copy
import random
from dataclasses import dataclass

from . import topology
from .labs import cabled, isolated, question, ran, reaches
from .scenes import access, document, host, router, sub, svi, switch, trunk

BEGINNER, INTERMEDIATE, ADVANCED = "Beginner", "Intermediate", "Advanced"


@dataclass(frozen=True)
class SwitchLab:
    slug: str
    title: str
    summary: str
    objectives: tuple
    topics: tuple
    build: object
    difficulty: str


# --- objectives -------------------------------------------------------------------

def vlan_exists(device, number, text):
    return {"type": "vlan", "device": device, "vlan": number, "text": text}


def member(device, number, text):
    """The switch port the host is cabled to is an access port in this VLAN."""
    return {"type": "member", "device": device, "vlan": number, "text": text}


def trunked(a, b, text, carries=(), excludes=(), native=None):
    return {"type": "trunk", "a": a, "b": b, "carries": list(carries), "excludes": list(excludes),
            "native": native, "text": text}


def subif(device, number, text):
    return {"type": "subif", "device": device, "vlan": number, "text": text}


def svi_up(device, number, text):
    return {"type": "svi", "device": device, "vlan": number, "text": text}


def routing_on(device, text):
    return {"type": "iprouting", "device": device, "text": text}


def stp_on(text):
    return {"type": "stp", "text": text}


def root_is(device, text, without=""):
    return {"type": "root", "device": device, "without": without, "text": text}


def root_port(device, toward, text):
    return {"type": "rootport", "a": device, "b": toward, "text": text}


def survives(a, b, links, text):
    """The ping still works with any one of these cables removed."""
    return {"type": "survives", "a": a, "b": b, "cut": [list(pair) for pair in links], "text": text}


def shut(device, text):
    """The switch port facing this host is shut down."""
    return {"type": "shut", "device": device, "text": text}


# --- editing raw documents -------------------------------------------------------

def _dev(doc, device_id):
    return next(d for d in doc["devices"] if d["id"] == device_id)


def _port(doc, device_id, name):
    return next(i for i in _dev(doc, device_id)["interfaces"] if i["name"] == name)


def _set(doc, device_id, name, **settings):
    _port(doc, device_id, name).update(settings)


def _vlans(doc, device_id, *numbers):
    device = _dev(doc, device_id)
    have = {v["id"] for v in device.get("vlans", [])}
    device["vlans"] = device.get("vlans", []) + [{"id": n} for n in numbers if n not in have]


def _pc(device_id, x, y, vlan, last, gateway=False):
    return host(device_id, x, y, f"192.168.{vlan}.{last}/24", f"192.168.{vlan}.1" if gateway else "")


def _result(start, solve, brief, steps, hints, objectives, explanation, addressing=()):
    """``start`` is a normalised document; ``solve`` edits a copy of it into a solution."""
    solution = copy.deepcopy(start)
    solve(solution)
    return {"start": start, "solution": topology.normalise(solution), "brief": brief, "steps": steps,
            "hints": hints, "objectives": objectives, "explanation": explanation,
            "addressing": list(addressing)}


def _vlan_pair(rng):
    return sorted(rng.sample((10, 20, 30, 40, 50, 60), 2))


def _cable(doc, a, pa, b, pb="Eth0"):
    doc["links"].append({"a": [a, pa], "b": [b, pb]})


# --- beginner -----------------------------------------------------------------------

def mac_learning(seed):
    rng = random.Random(seed)
    last = rng.sample(range(10, 200), 3)
    start = document(
        [switch("sw1", 400, 120)] + [host(n, x, 330, f"10.0.0.{a}/24")
                                     for n, x, a in zip("abc", (150, 400, 650), last)],
        ("a", "sw1:Port1"), ("b", "sw1:Port2"))
    return _result(
        start, lambda d: _cable(d, "sw1", "Port3", "c"),
        "Watch a switch build its MAC address table. Host C has not been plugged in yet.",
        ["Open SW1's MAC table: it is empty.", "Cable C to any free port.", "Ping B from A and step through it.",
         "Open the MAC table again and match each entry to a host."],
        ["A switch learns from the source address.", "Run the ping from A yourself to complete the lab."],
        [cabled("c", "sw1", "C is cabled to SW1"), reaches("a", "c", "A can ping C"),
         ran("a", "b", "You ran a successful ping from A to B"),
         question("src", "Which address did SW1 record for port 1?",
                  [("src", "A's source MAC"), ("dst", "B's destination MAC"), ("ip", "A's IP address")], "src"),
         question("first", "What did SW1 do with A's first (broadcast) ARP request?",
                  [("flood", "Flooded it to every other port"), ("one", "Sent it only to B"),
                   ("drop", "Dropped it")], "flood")],
        ["Learning uses source addresses; forwarding uses destination addresses."],
        [f"A 10.0.0.{last[0]}/24, B 10.0.0.{last[1]}/24, C 10.0.0.{last[2]}/24"])


def flooding(seed):
    rng = random.Random(seed)
    last = rng.sample(range(10, 200), 4)
    start = document(
        [switch("sw1", 400, 120)] + [host(n, x, 330, f"10.0.0.{a}/24")
                                     for n, x, a in zip("abcd", (100, 300, 500, 700), last)],
        *[(n, f"sw1:Port{i}") for i, n in enumerate("abcd", 1)])
    return _result(
        start, lambda d: _set(d, "sw1", "Port3", enabled=False),
        "See who receives a broadcast, then take host C out of service without unplugging it.",
        ["Ping B from A and find the flooded frames.", "Note which hosts receive the ARP request.",
         "Shut down the switch port facing C (Interfaces tab).", "Ping again and compare."],
        ["The port, not the PC, is what you shut down.", "Select the port, then set Administrative state."],
        [ran("a", "b", "You ran a successful ping from A to B"), shut("c", "The switch port facing C is shut down"),
         reaches("a", "d", "A can still ping D"), isolated("a", "c", "A cannot reach C"),
         question("who", "Before the change, who received A's ARP request?",
                  [("all", "B, C and D"), ("b", "Only B"), ("sw", "Only the switch")], "all"),
         question("unicast", "Once the table is filled, who receives A's echo request to B?",
                  [("b", "Only B"), ("all", "B, C and D"), ("a", "A again")], "b")],
        ["Broadcasts reach every working port in the VLAN; known unicasts go to one."])


def create_vlan(seed):
    rng = random.Random(seed)
    va, vb = _vlan_pair(rng)
    name = rng.choice(("Sales", "Finance", "Design", "Support"))
    start = document(
        [switch("sw1", 400, 120), _pc("a", 200, 330, va, 11), _pc("b", 600, 330, va, 12)],
        ("a", "sw1:Port1"), ("b", "sw1:Port2"))

    def solve(d):
        _dev(d, "sw1")["vlans"] += [{"id": va, "name": name}, {"id": vb, "name": "Guests"}]

    return _result(
        start, solve, f"Prepare SW1 for two new groups: VLAN {va} ({name}) and VLAN {vb} (Guests). No port moves yet.",
        ["Open SW1 and the VLANs tab.", f"Create VLAN {va} and VLAN {vb}.", "Check that A and B still communicate."],
        ["VLAN IDs run from 1 to 4094.", "Creating a VLAN does not move any port."],
        [vlan_exists("sw1", va, f"VLAN {va} exists and is active on SW1"),
         vlan_exists("sw1", vb, f"VLAN {vb} exists and is active on SW1"),
         reaches("a", "b", "A can still ping B"),
         question("ports", "Which VLAN are the ports of A and B in now?",
                  [("1", "VLAN 1"), ("a", f"VLAN {va}"), ("none", "No VLAN")], "1")],
        ["A VLAN exists independently of the ports assigned to it."])


def assign_ports(seed):
    rng = random.Random(seed)
    va, vb = _vlan_pair(rng)
    start = document(
        [switch("sw1", 400, 120, (va, vb)), _pc("a", 100, 330, va, 11), _pc("b", 300, 330, va, 12),
         _pc("c", 500, 330, vb, 13), _pc("d", 700, 330, vb, 14)],
        *[(n, f"sw1:Port{i}") for i, n in enumerate("abcd", 1)])

    def solve(d):
        for port, number in (("Port1", va), ("Port2", va), ("Port3", vb), ("Port4", vb)):
            _set(d, "sw1", port, vlan=number)

    return _result(
        start, solve, f"VLANs {va} and {vb} exist. Put A and B in VLAN {va}, and C and D in VLAN {vb}.",
        ["Open the Interfaces tab.", "Select two ports at once and apply the access VLAN.", "Verify with pings."],
        ["Use bulk configuration: tick two ports, set Mode access and the VLAN.",
         "Check which port each host is cabled to in the table."],
        [member(n, va, f"{n.upper()} is in VLAN {va}") for n in "ab"]
        + [member(n, vb, f"{n.upper()} is in VLAN {vb}") for n in "cd"]
        + [reaches("a", "b", "A can ping B"), reaches("c", "d", "C can ping D"),
           isolated("a", "c", "A cannot reach C")],
        ["An access port puts untagged traffic into one VLAN."])


def departments(seed):
    rng = random.Random(seed)
    va, vb = _vlan_pair(rng)
    start = document(
        [switch("sw1", 400, 120), _pc("a", 100, 330, va, 21), _pc("b", 300, 330, vb, 22),
         _pc("c", 500, 330, va, 23), _pc("d", 700, 330, vb, 24)],
        *[(n, f"sw1:Port{i}") for i, n in enumerate("abcd", 1)])

    def solve(d):
        _vlans(d, "sw1", va, vb)
        for port, number in (("Port1", va), ("Port2", vb), ("Port3", va), ("Port4", vb)):
            _set(d, "sw1", port, vlan=number)

    return _result(
        start, solve,
        f"Accounts (A, C) and Engineering (B, D) share SW1. Give Accounts VLAN {va} and Engineering VLAN {vb}.",
        ["Turn on the Broadcast domains overlay.", "Create both VLANs and assign the ports.",
         "Check that there are now two domains."],
        ["The IP addresses tell you who belongs together.", "Create the VLAN before using it."],
        [member("a", va, f"A is in VLAN {va}"), member("c", va, f"C is in VLAN {va}"),
         member("b", vb, f"B is in VLAN {vb}"), member("d", vb, f"D is in VLAN {vb}"),
         reaches("a", "c", "Accounts can communicate"), reaches("b", "d", "Engineering can communicate"),
         question("count", "How many broadcast domains are there now?",
                  [("2", "Two"), ("1", "One"), ("4", "Four")], "2")],
        ["Each VLAN is its own broadcast domain."],
        [f"Accounts 192.168.{va}.0/24", f"Engineering 192.168.{vb}.0/24"])


def several_vlans(seed):
    rng = random.Random(seed)
    numbers = sorted(rng.sample((10, 20, 30, 40, 50), 3))
    names = "abcdef"
    start = document(
        [switch("sw1", 400, 120, (numbers[0],), {"Port1": access(numbers[0]), "Port2": access(numbers[0])})]
        + [_pc(n, 70 + 130 * i, 340, numbers[i // 2], 30 + i) for i, n in enumerate(names)],
        *[(n, f"sw1:Port{i}") for i, n in enumerate(names, 1)])

    def solve(d):
        _vlans(d, "sw1", *numbers)
        for i in range(6):
            _set(d, "sw1", f"Port{i + 1}", vlan=numbers[i // 2])

    goals = [member(n, numbers[i // 2], f"{n.upper()} is in VLAN {numbers[i // 2]}") for i, n in enumerate(names)]
    goals += [reaches("a", "b", "A can ping B"), reaches("c", "d", "C can ping D"),
              reaches("e", "f", "E can ping F"), isolated("a", "c", "A cannot reach C"),
              isolated("c", "e", "C cannot reach E")]
    return _result(
        start, solve, f"Finish a three-VLAN switch: VLANs {', '.join(map(str, numbers))}. Only the first is done.",
        ["Create the missing VLANs.", "Assign the remaining ports in pairs.", "Verify isolation."],
        ["The third octet of each address matches its VLAN."], goals,
        ["Several VLANs share one switch without sharing traffic."],
        [f"VLAN {n}: 192.168.{n}.0/24" for n in numbers])


# --- intermediate ---------------------------------------------------------------------

def _two_switches(va, vb, sw1_ports=None, sw2_ports=None, cables=True, extra=()):
    ports = {"Port1": access(va), "Port2": access(vb)}
    devices = [switch("sw1", 250, 120, (va, vb, *extra), {**ports, **(sw1_ports or {})}),
               switch("sw2", 650, 120, (va, vb, *extra), {**ports, **(sw2_ports or {})}),
               _pc("a", 110, 340, va, 11), _pc("b", 330, 360, vb, 12),
               _pc("c", 570, 360, va, 13), _pc("d", 790, 340, vb, 14)]
    links = [("a", "sw1:Port1"), ("b", "sw1:Port2"), ("c", "sw2:Port1"), ("d", "sw2:Port2")]
    if cables:
        links.append(("sw1:Port24", "sw2:Port24"))
    return document(devices, *links)


def build_trunk(seed):
    va, vb = _vlan_pair(random.Random(seed))
    start = _two_switches(va, vb, cables=False)

    def solve(d):
        _set(d, "sw1", "Port24", mode="trunk")
        _set(d, "sw2", "Port24", mode="trunk")
        _cable(d, "sw1", "Port24", "sw2", "Port24")

    return _result(
        start, solve, f"Join SW1 and SW2 so that VLANs {va} and {vb} both work across them on one link.",
        ["Cable the switches together.", "Make both ends a trunk.", "Ping across in each VLAN."],
        ["One cable is enough.", "Both ends need trunk mode."],
        [trunked("sw1", "sw2", "SW1 and SW2 are joined by a trunk", carries=(va, vb)),
         reaches("a", "c", "A can ping C"), reaches("b", "d", "B can ping D"), isolated("a", "d", "A cannot reach D")],
        ["The trunk tags frames so that each stays in its VLAN."],
        [f"VLAN {va}: A, C", f"VLAN {vb}: B, D"])


def allowed_list(seed):
    rng = random.Random(seed)
    va, vb, vc = sorted(rng.sample((10, 20, 30, 40, 50), 3))
    start = document(
        [switch("sw1", 250, 120, (va, vb, vc), {"Port1": access(va), "Port2": access(vb), "Port3": access(vc),
                                               "Port24": trunk()}),
         switch("sw2", 650, 120, (va, vb, vc), {"Port1": access(va), "Port2": access(vb), "Port3": access(vc),
                                               "Port24": trunk()}),
         _pc("a", 80, 320, va, 11), _pc("b", 230, 360, vb, 12), _pc("e", 390, 330, vc, 15),
         _pc("c", 520, 330, va, 13), _pc("d", 670, 360, vb, 14), _pc("f", 820, 320, vc, 16)],
        ("a", "sw1:Port1"), ("b", "sw1:Port2"), ("e", "sw1:Port3"), ("c", "sw2:Port1"), ("d", "sw2:Port2"),
        ("f", "sw2:Port3"), ("sw1:Port24", "sw2:Port24"))

    def solve(d):
        for sw in ("sw1", "sw2"):
            _set(d, sw, "Port24", allowed=f"{va},{vb}")

    return _result(
        start, solve, f"Policy: the trunk may carry VLANs {va} and {vb} only. VLAN {vc} must not cross it.",
        ["Open the Trunks tab on each switch.", "Set the allowed list at both ends.", "Verify all three VLANs."],
        ["Write the list with commas.", "Both ends should agree."],
        [trunked("sw1", "sw2", f"The trunk carries {va} and {vb} but not {vc}, at both ends", carries=(va, vb), excludes=(vc,)),
         reaches("a", "c", "A can ping C"), reaches("b", "d", "B can ping D"), isolated("e", "f", "E cannot reach F")],
        ["An allowed list filters in both directions."], [f"VLANs {va}, {vb}, {vc}: 192.168.<VLAN>.0/24"])


def native_vlan(seed):
    va, vb = _vlan_pair(random.Random(seed))
    start = _two_switches(va, vb, {"Port24": trunk(native=va)}, {"Port24": trunk()}, extra=(99,))

    def solve(d):
        for sw in ("sw1", "sw2"):
            _set(d, sw, "Port24", native=99)

    return _result(
        start, solve, f"Traffic in VLAN {va} is failing and leaking. Then move the native VLAN to 99 on both ends.",
        ["Ping C from A and read where the frames go.", "Open Diagnostics on a switch.",
         "Set native VLAN 99 at both ends."],
        ["Compare the native VLAN on the two Port24 settings.", "VLAN 99 already exists."],
        [trunked("sw1", "sw2", "The trunk uses native VLAN 99 at both ends", carries=(va, vb), native=99),
         reaches("a", "c", "A can ping C"), reaches("b", "d", "B can ping D"),
         question("why", "What did the mismatch do?",
                  [("leak", "Moved untagged frames into another VLAN"), ("down", "Shut the trunk down"),
                   ("tag", "Added two tags")], "leak")],
        ["Untagged frames take the receiver's native VLAN, so both ends must agree."])


def tagging(seed):
    va, vb = _vlan_pair(random.Random(seed))
    start = _two_switches(va, vb, {"Port24": trunk()}, {"Port24": trunk()})

    def solve(d):
        for sw in ("sw1", "sw2"):
            _set(d, sw, "Port24", native=va)

    return _result(
        start, solve, f"Inspect 802.1Q tags on the trunk, then arrange for VLAN {va} to cross it untagged.",
        ["Ping C from A, then open a 'tag' event in the inspector.", f"Change the native VLAN to {va} on both ends.",
         "Ping A→C and B→D again and compare."],
        ["Only one VLAN per trunk can be untagged."],
        [ran("a", "c", "You ran a successful ping from A to C"),
         trunked("sw1", "sw2", f"VLAN {va} is the native VLAN at both ends", carries=(va, vb), native=va),
         reaches("b", "d", "B can ping D"),
         question("tpid", "Which value marks a frame as 802.1Q tagged?",
                  [("8100", "0x8100"), ("0800", "0x0800"), ("0806", "0x0806")], "8100"),
         question("where", "Where is the tag removed?",
                  [("egress", "When the frame leaves an access port"), ("host", "By the destination PC"),
                   ("never", "Never")], "egress")],
        ["Tags exist only on trunk links; the native VLAN has none."], [f"A, C: VLAN {va}; B, D: VLAN {vb}"])


def _stick_start(numbers, subs, router_port):
    ports = {f"Port{i}": access(v) for i, v in enumerate(numbers, 1)}
    ports["Port24"] = router_port
    xs = (150, 400, 650)
    return document(
        [switch("sw1", 400, 230, numbers, ports), router("r1", 400, 60, subs)]
        + [_pc(n, xs[i] if len(numbers) == 3 else (200, 600)[i], 400, v, 10, gateway=True)
           for i, (n, v) in enumerate(zip("abc", numbers))],
        ("r1:Gi0/0", "sw1:Port24"), *[(n, f"sw1:Port{i}") for i, n in enumerate("abc"[:len(numbers)], 1)])


def _gateways(numbers):
    return [f"VLAN {n}: 192.168.{n}.0/24, gateway 192.168.{n}.1" for n in numbers]


def on_a_stick(seed):
    numbers = _vlan_pair(random.Random(seed))
    start = _stick_start(numbers, [], access(1))

    def solve(d):
        _set(d, "sw1", "Port24", mode="trunk")
        _dev(d, "r1")["subinterfaces"] = [sub("Gi0/0", n, f"192.168.{n}.1/24") for n in numbers]

    va, vb = numbers
    return _result(
        start, solve, "Route between two VLANs using one router interface.",
        ["Make the switch port to R1 a trunk.", "On R1 add one subinterface per VLAN.", "Ping across VLANs."],
        ["The router port is configured with subinterfaces, not one address.",
         "Set the 802.1Q VLAN on each subinterface."],
        [trunked("sw1", "r1", "The link to R1 is a trunk carrying both VLANs", carries=numbers),
         subif("r1", va, f"R1 has a working subinterface for VLAN {va}"),
         subif("r1", vb, f"R1 has a working subinterface for VLAN {vb}"),
         reaches("a", "b", "A can ping B"), reaches("b", "a", "B can ping A")],
        ["Each subinterface is the gateway of its VLAN."], _gateways(numbers))


def three_routed(seed):
    numbers = sorted(random.Random(seed).sample((10, 20, 30, 40, 50), 3))
    start = _stick_start(numbers, [sub("Gi0/0", numbers[0], f"192.168.{numbers[0]}.1/24")],
                         trunk(allowed=f"{numbers[0]},{numbers[1]}"))

    def solve(d):
        _set(d, "sw1", "Port24", allowed="all")
        _dev(d, "r1")["subinterfaces"] = [sub("Gi0/0", n, f"192.168.{n}.1/24") for n in numbers]

    return _result(
        start, solve, "Extend router-on-a-stick to three VLANs. Only the first is routed.",
        ["Add the two missing subinterfaces.", "Check the trunk's allowed list.", "Test every pair."],
        ["One VLAN is not allowed on the trunk."],
        [trunked("sw1", "r1", "The trunk carries all three VLANs", carries=numbers)]
        + [subif("r1", n, f"R1 routes VLAN {n}") for n in numbers]
        + [reaches("a", "b", "A can ping B"), reaches("b", "c", "B can ping C"), reaches("c", "a", "C can ping A")],
        ["Every VLAN needs a subinterface and a place on the trunk."], _gateways(numbers))


def _l3_start(numbers, svis, routing, vlan_list):
    return document(
        [switch("dsw1", 400, 150, vlan_list, {f"Port{i}": access(v) for i, v in enumerate(numbers, 1)},
                kind="l3switch", ip_routing=routing, svis=svis)]
        + [_pc(n, x, 360, v, 10, gateway=True) for n, x, v in zip("abc", (150, 400, 650), numbers)],
        *[(n, f"dsw1:Port{i}") for i, n in enumerate("abc"[:len(numbers)], 1)])


def multilayer(seed):
    numbers = _vlan_pair(random.Random(seed))
    start = _l3_start(numbers, [], False, numbers)

    def solve(d):
        device = _dev(d, "dsw1")
        device["ip_routing"] = True
        device["svis"] = [svi(n, f"192.168.{n}.1/24") for n in numbers]

    va, vb = numbers
    return _result(
        start, solve, "Use a layer 3 switch as the router: no external router is needed.",
        ["Add a VLAN interface for each VLAN on the Routing tab.", "Enable IP routing.", "Ping across VLANs."],
        ["The SVI address is the hosts' gateway.", "Pings to the gateway can work while routing is off."],
        [routing_on("dsw1", "IP routing is enabled"), svi_up("dsw1", va, f"Vlan{va} is up with an address"),
         svi_up("dsw1", vb, f"Vlan{vb} is up with an address"), reaches("a", "b", "A can ping B"),
         reaches("b", "a", "B can ping A")],
        ["The switch routes between its own VLAN interfaces."], _gateways(numbers))


def svi_faults(seed):
    numbers = sorted(random.Random(seed).sample((10, 20, 30, 40, 50), 3))
    va, vb, vc = numbers
    svis = [svi(va, f"192.168.{va}.1/24"), svi(vb, f"192.168.{vb}.1/24", enabled=False),
            svi(vc, f"192.168.{vc}.1/24")]
    start = _l3_start(numbers, svis, True, (va, vb))

    def solve(d):
        _vlans(d, "dsw1", vc)
        _dev(d, "dsw1")["svis"][1]["enabled"] = True

    return _result(
        start, solve, "Two of the three VLAN interfaces are down. Find out why and bring them up.",
        ["Read each SVI's status on the Routing tab.", "Fix each cause.", "Verify all VLANs."],
        ["An SVI needs its VLAN to exist, an active port and to be enabled."],
        [svi_up("dsw1", n, f"Vlan{n} is up") for n in numbers]
        + [reaches("a", "b", "A can ping B"), reaches("a", "c", "A can ping C")],
        [f"Vlan{vb} was shut down, and VLAN {vc} had never been created."], _gateways(numbers))


def find_root(seed):
    rng = random.Random(seed)
    order = rng.sample((0, 1, 2), 3)
    priorities = [(4096, 8192, 12288)[order.index(n)] for n in range(3)]
    names = [f"SW{n + 1}" for n in range(3)]
    start = document(
        [switch(f"sw{n + 1}", x, y, priority=priorities[n])
         for n, (x, y) in enumerate(((400, 80), (220, 270), (580, 270)))]
        + [host("a", 100, 390, "10.0.0.1/24"), host("c", 700, 390, "10.0.0.3/24")],
        ("sw1:Port1", "sw2:Port1"), ("sw2:Port2", "sw3:Port2"), ("sw3:Port3", "sw1:Port3"),
        ("a", "sw2:Port10"), ("c", "sw3:Port10"))
    root = names[order[0]]
    blocker = names[order[2]]
    return _result(
        start, lambda d: None,
        "Three switches form a loop. Work out the root bridge and where Spanning Tree breaks the loop.",
        ["Open the Spanning Tree tab on each switch.", "Compare bridge IDs.", "Ping C from A."],
        ["The lowest bridge ID wins.", "Look for the port whose role is Blocked."],
        [stp_on("Spanning Tree stays enabled on every switch"), ran("a", "c", "You ran a successful ping from A to C"),
         question("root", "Which switch is the root bridge?", [(n, n) for n in names], root),
         question("block", "Which switch has the blocked port?", [(n, n) for n in names], blocker),
         question("why", "Why was that root chosen?",
                  [("prio", "It has the lowest bridge priority"), ("ports", "It has the most cables"),
                   ("name", "It has the first name")], "prio")],
        [f"{root} has priority 4096. {blocker} has the highest bridge ID, so it gives up a port."])


def _triangle(stp=True, priorities=(32768, 32768, 32768)):
    return document(
        [switch(f"sw{n + 1}", x, y, stp=stp, priority=priorities[n])
         for n, (x, y) in enumerate(((400, 80), (220, 270), (580, 270)))]
        + [host("a", 650, 80, "10.0.0.1/24"), host("b", 100, 390, "10.0.0.2/24"), host("c", 700, 390, "10.0.0.3/24")],
        ("sw1:Port1", "sw2:Port1"), ("sw2:Port2", "sw3:Port2"), ("sw3:Port3", "sw1:Port3"),
        ("a", "sw1:Port10"), ("b", "sw2:Port10"), ("c", "sw3:Port10"))


# --- advanced ------------------------------------------------------------------------

def change_root(seed):
    want = random.Random(seed).choice((2, 3))
    other = 5 - want
    start = _triangle(priorities=(4096, 32768, 32768))

    def solve(d):
        _dev(d, f"sw{want}")["stp"]["priority"] = 0
        _dev(d, f"sw{other}")["stp"]["priority"] = 4096
        _dev(d, "sw1")["stp"]["priority"] = 8192

    return _result(
        start, solve, f"SW{want} must be the root, and SW{other} must take over if SW{want} fails.",
        ["Set bridge priorities on the Spanning Tree tab.", "Check the root and the backup.",
         "Test connectivity."],
        ["Lower is better, in steps of 4096.", "The backup needs the second lowest priority."],
        [root_is(f"sw{want}", f"SW{want} is the root bridge"),
         root_is(f"sw{other}", f"SW{other} becomes root if SW{want} is off", without=f"sw{want}"),
         stp_on("Spanning Tree stays enabled"), reaches("a", "c", "A can ping C"), reaches("a", "b", "A can ping B")],
        ["Set both a primary and a secondary root so the outcome never depends on MAC addresses."])


def path_costs(seed):
    via = random.Random(seed).choice((2, 3))
    leaf = 5 - via
    start = _triangle(priorities=(4096, 32768, 32768))

    def solve(d):
        _set(d, f"sw{leaf}", "Port3" if leaf == 3 else "Port1", cost=100)

    return _result(
        start, solve,
        f"SW1 stays root. The direct SW1–SW{leaf} link is expensive: make SW{leaf} reach the root through SW{via}.",
        ["Find SW%d's current root port." % leaf, "Raise the STP cost of its direct port.",
         "Check the new roles."],
        ["Cost counts on the port that receives the BPDU.", "Two hops of 19 cost 38."],
        [root_is("sw1", "SW1 is still the root"), root_port(f"sw{leaf}", f"sw{via}", f"SW{leaf}'s root port faces SW{via}"),
         stp_on("Spanning Tree stays enabled"), reaches("a", "b", "A can ping B"), reaches("a", "c", "A can ping C")],
        ["A direct link loses when its cost exceeds the sum of the longer path."])


def failover(seed):
    last = random.Random(seed).sample(range(10, 200), 2)
    start = document(
        [switch("sw1", 250, 200, stp=False), switch("sw2", 600, 200, stp=False),
         host("a", 100, 350, f"10.0.0.{last[0]}/24"), host("b", 750, 350, f"10.0.0.{last[1]}/24")],
        ("a", "sw1:Port10"), ("b", "sw2:Port10"), ("sw1:Port1", "sw2:Port1"))

    def solve(d):
        for sw in ("sw1", "sw2"):
            _dev(d, sw)["stp"]["enabled"] = True
        _cable(d, "sw1", "Port2", "sw2", "Port2")

    return _result(
        start, solve, "A single cable joins two switches. Add a backup link that takes over if it fails.",
        ["Enable Spanning Tree on both switches first.", "Add the second cable.", "Find the blocked port.",
         "Remove the forwarding link, use Converge STP, and ping."],
        ["Without STP a second cable makes a loop.", "Undo restores a removed cable."],
        [stp_on("Spanning Tree is enabled on both switches"),
         survives("a", "b", [("sw1", "sw2")], "A still reaches B with either inter-switch cable removed"),
         reaches("a", "b", "A can ping B"),
         question("state", "What is the backup port doing while the main link is healthy?",
                  [("block", "Blocking"), ("forward", "Forwarding"), ("off", "Powered off")], "block"),
         question("time", "Roughly how long until the backup forwards after a direct failure?",
                  [("30", "30 seconds"), ("1", "Under a second"), ("300", "5 minutes")], "30")],
        ["The blocked link is a spare: it moves to forwarding after listening and learning."])


def troubleshoot(seed):
    rng = random.Random(seed)
    va, vb = _vlan_pair(rng)
    ports = {"Port24": trunk()}
    working = _two_switches(va, vb, ports, ports, extra=(99,))
    start = copy.deepcopy(working)
    _set(start, "sw1", "Port24", allowed=str(va))
    _set(start, "sw2", "Port2", vlan=1)
    _set(start, "sw2", "Port24", native=99)
    start = topology.normalise(start)
    return {
        "start": start, "solution": working,
        "brief": f"Since last night, users in VLAN {va} and VLAN {vb} cannot reach colleagues on the other switch.",
        "steps": ["Test each VLAN.", "Check the access ports, then both ends of the trunk.",
                  "Fix one thing at a time and retest."],
        "hints": ["There is more than one fault.", "Look at the allowed list, the native VLAN and each access VLAN.",
                  "Diagnostics is available in guided mode."],
        "objectives": [
            member("a", va, f"A is in VLAN {va}"), member("d", vb, f"D is in VLAN {vb}"),
            trunked("sw1", "sw2", "The trunk carries both VLANs", carries=(va, vb)),
            reaches("a", "c", "A can ping C"), reaches("b", "d", "B can ping D"), reaches("d", "b", "D can ping B"),
            isolated("a", "b", "The two VLANs stay separate")],
        "explanation": [f"SW1 allowed only VLAN {va}, D's port had fallen back to VLAN 1, and the native VLANs "
                        "did not match."],
        "addressing": [f"A, C: 192.168.{va}.0/24; B, D: 192.168.{vb}.0/24"],
    }


def enterprise(seed):
    numbers = sorted(random.Random(seed).sample((10, 20, 30, 40, 50), 3))
    va, vb, vc = numbers
    uplinks = {"Port23": trunk(), "Port24": trunk()}
    working = document(
        [switch("core", 450, 80, numbers, {"Port23": trunk(), "Port24": trunk(), "Port1": access(vc)},
                kind="l3switch", priority=4096, ip_routing=True,
                svis=[svi(n, f"192.168.{n}.1/24") for n in numbers]),
         switch("sw1", 250, 260, numbers, {"Port1": access(va), "Port2": access(vb), **uplinks}),
         switch("sw2", 650, 260, numbers, {"Port1": access(va), "Port2": access(vb), **uplinks}),
         _pc("a", 100, 420, va, 11, True), _pc("b", 320, 440, vb, 12, True), _pc("c", 580, 440, va, 13, True),
         _pc("d", 800, 420, vb, 14, True), host("srv", 700, 80, f"192.168.{vc}.20/24", f"192.168.{vc}.1", "server",
                                                "Server")],
        ("core:Port23", "sw1:Port23"), ("core:Port24", "sw2:Port23"), ("sw1:Port24", "sw2:Port24"),
        ("a", "sw1:Port1"), ("b", "sw1:Port2"), ("c", "sw2:Port1"), ("d", "sw2:Port2"), ("srv", "core:Port1"))
    start = copy.deepcopy(working)
    core = _dev(start, "core")
    core["ip_routing"] = False
    core["svis"] = core["svis"][:1]
    core["stp"]["priority"] = 32768
    _dev(start, "sw1")["stp"]["priority"] = 4096
    _set(start, "sw2", "Port23", mode="access")
    _set(start, "sw1", "Port2", vlan=1)
    start = topology.normalise(start)
    links = [("core", "sw1"), ("core", "sw2"), ("sw1", "sw2")]
    return {
        "start": start, "solution": working,
        "brief": "Complete a departmental network: a routing core, two access switches and a redundant triangle.",
        "steps": ["Make the core the root bridge.", "Check every uplink is a trunk.", "Create the missing SVIs and "
                  "enable routing.", "Check access ports.", "Test, then test again with a link removed."],
        "hints": ["Departments are identified by the third octet.", "The core should have the lowest priority.",
                  "One uplink is an access port and one user port is in the wrong VLAN."],
        "objectives": [
            root_is("core", "The core switch is the root bridge"), stp_on("Spanning Tree is enabled"),
            routing_on("core", "IP routing is enabled on the core"),
            *[svi_up("core", n, f"Vlan{n} is up") for n in numbers],
            trunked("core", "sw2", "The core–SW2 uplink is a trunk carrying the user VLANs", carries=(va, vb)),
            member("b", vb, f"B is in VLAN {vb}"),
            reaches("a", "d", "A can ping D"), reaches("b", "c", "B can ping C"),
            reaches("a", "srv", "A can reach the server"), reaches("d", "srv", "D can reach the server"),
            survives("a", "srv", links, "A reaches the server with any one inter-switch link removed")],
        "explanation": ["The core routes between department VLANs; the triangle gives every switch a second path, "
                        "and placing the root at the core keeps traffic on the short paths."],
        "addressing": _gateways(numbers),
    }


def _lab(slug, title, summary, difficulty, topics, build, *objectives):
    return SwitchLab(slug, title, summary, objectives, topics, build, difficulty)


SWITCH_LABS = {lab.slug: lab for lab in (
    _lab("sw-mac", "Explore MAC address learning", "Watch a switch learn where hosts are.", BEGINNER,
         ("net02", "net04"), mac_learning, "Explain source learning"),
    _lab("sw-flood", "Observe broadcast flooding", "See who receives a broadcast.", BEGINNER,
         ("net04", "net05"), flooding, "Predict flooding", "Shut down a port"),
    _lab("sw-vlan", "Create a VLAN", "Add VLANs to a switch.", BEGINNER, ("net06",), create_vlan,
         "Create and name VLANs"),
    _lab("sw-access", "Assign access ports", "Move hosts into VLANs.", BEGINNER, ("net07",), assign_ports,
         "Configure access ports in bulk"),
    _lab("sw-departments", "Separate two departments", "Isolate two teams on one switch.", BEGINNER,
         ("net05", "net06"), departments, "Design VLAN separation"),
    _lab("sw-multivlan", "Configure multiple VLANs", "Finish a three-VLAN switch.", BEGINNER, ("net06", "net07"),
         several_vlans, "Manage several VLANs"),
    _lab("sw-trunk", "Connect switches using a trunk", "Carry two VLANs on one link.", INTERMEDIATE, ("net08",),
         build_trunk, "Configure trunks"),
    _lab("sw-allowed", "Configure allowed VLANs", "Restrict what a trunk carries.", INTERMEDIATE, ("net11",),
         allowed_list, "Write allowed lists"),
    _lab("sw-native", "Configure native VLANs", "Fix a mismatch.", INTERMEDIATE, ("net10",), native_vlan,
         "Diagnose native VLAN mismatch"),
    _lab("sw-tagging", "Observe 802.1Q tagging", "Read tags in the inspector.", INTERMEDIATE, ("net09",), tagging,
         "Interpret tagged frames"),
    _lab("sw-stick", "Router-on-a-stick", "Route two VLANs on one interface.", INTERMEDIATE, ("net12", "net13"),
         on_a_stick, "Configure subinterfaces"),
    _lab("sw-three", "Route three VLANs", "Extend inter-VLAN routing.", INTERMEDIATE, ("net13",), three_routed,
         "Scale router-on-a-stick"),
    _lab("sw-multilayer", "Configure a multilayer switch", "Route without a router.", INTERMEDIATE, ("net14",),
         multilayer, "Enable layer 3 switching"),
    _lab("sw-svi", "Configure and repair SVIs", "Bring VLAN interfaces up.", INTERMEDIATE, ("net14",), svi_faults,
         "Diagnose SVI status"),
    _lab("sw-root", "Identify the STP root bridge", "Read the spanning tree.", INTERMEDIATE, ("net15", "net16"),
         find_root, "Identify roles"),
    _lab("sw-election", "Change the root election", "Choose the root and its backup.", ADVANCED, ("net16",),
         change_root, "Set priorities"),
    _lab("sw-costs", "Modify STP path costs", "Steer traffic with port costs.", ADVANCED, ("net16",), path_costs,
         "Calculate path cost"),
    _lab("sw-failover", "Restore connectivity after link failure", "Build a redundant link.", ADVANCED,
         ("net15", "net17"), failover, "Design redundancy"),
    _lab("sw-trouble", "Troubleshoot a multi-switch network", "Find several faults.", ADVANCED, ("net18",),
         troubleshoot, "Troubleshoot methodically"),
    _lab("sw-enterprise", "Enterprise departmental network", "Bring a whole site up.", ADVANCED,
         ("net14", "net16", "net18"), enterprise, "Integrate VLANs, routing and STP"),
)}
