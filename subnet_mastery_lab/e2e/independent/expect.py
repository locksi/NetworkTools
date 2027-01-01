"""Independent specifications of the 28 laboratories.

Written from networking principles and from what each lab page asks. Nothing here imports the
application or reads its reference solutions: numbers, addresses and cabling are read from the
page at run time, because every lab instance is randomised.

Each lab gives: ``expected`` (what a correct learner result looks like), ``wrong`` (a plausible
mistake; returns a pattern for the requirement that must stay unmet), ``right`` (a correct solution;
``variant`` 1 is a different valid solution) and ``alternative`` (what variant 1 does differently,
or None when there is only one sensible way).
"""
import ipaddress
import re
from dataclasses import dataclass

LABS = []


@dataclass
class Spec:
    slug: str
    title: str
    expected: str
    wrong_text: str
    alternative: str
    wrong: object = None
    right: object = None


def lab(title, expected, wrong_text, alternative=None):
    def register(cls):
        LABS.append(Spec(cls.__name__.strip("_").replace("_", "-"), title, expected, wrong_text, alternative,
                         cls.wrong, cls.right))
        return cls
    return register


def nets(text):
    """Every network written in the text, in order, without repeats."""
    return list(dict.fromkeys(re.findall(r"\d+\.\d+\.\d+\.0/\d+", text)))


def host_in(net, n):
    return str(ipaddress.ip_network(net)[n])


def numbers(ws):
    """VLAN numbers named in the requirements, in order."""
    text = " ".join(ws.tasks()) + " " + ws.brief()
    return list(dict.fromkeys(int(n) for n in re.findall(r"(?:VLANs?|Vlan) ?(\d+)", text)))


def members(ws):
    return {name: int(v) for name, v in (re.search(r"^(\w+) is in VLAN (\d+)$", t).groups()
                                         for t in ws.tasks() if re.search(r"^\w+ is in VLAN \d+$", t))}


def put_in_vlans(ws, switch, wanted, one_by_one=False):
    groups = {}
    for host, vlan in wanted.items():
        groups.setdefault(vlan, []).append(ws.port_to(switch, host))
    for vlan, ports in groups.items():
        for batch in ([[p] for p in ports] if one_by_one else [ports]):
            ws.configure(switch, batch, mode="access", vlan=vlan)


# --- the eight original labs ------------------------------------------------------------

@lab("Direct host communication", "PC1 and PC2 cabled, addressed in the same network, PC1 pings PC2",
     "put PC2 in a different network from PC1", "different host addresses, cable drawn from PC2")
class direct:
    def right(ws, variant):
        net = nets(ws.brief())[0]
        if not ws.peer_of("PC1", "Eth0"):
            ends = ("PC2", "Eth0", "PC1", "Eth0") if variant else ("PC1", "Eth0", "PC2", "Eth0")
            ws.cable(*ends)
        ws.address("PC1", host_in(net, 201 if variant else 11), "/24")
        ws.address("PC2", host_in(net, 202 if variant else 12), "255.255.255.0" if variant else "/24")
        ws.answer("no default gateway", "Both addresses are on the same network")

    def wrong(ws):
        net = ipaddress.ip_network(nets(ws.brief())[0])
        other = f"172.20.{net.network_address.packed[2]}.12"
        ws.cable("PC1", "Eth0", "PC2", "Eth0")
        ws.address("PC1", host_in(net, 11), "/24")
        ws.address("PC2", other, "/24")
        ws.answer("no default gateway", "Both addresses are on the same network")
        return "PC1 can ping PC2"


@lab("Basic switching", "all three computers on SW1 with addresses in the network; PC1 reaches PC2 and PC3",
     "give PC3 an address outside the network", "higher-numbered switch ports")
class switching:
    def right(ws, variant):
        net = nets(ws.brief())[0]
        for n, host in enumerate(("PC1", "PC2", "PC3")):
            if not ws.peer_of(host, "Eth0"):
                ws.cable(host, "Eth0", "SW1", f"Port{(15 if variant else 1) + n}")
        used = {ws.read_host(h)["ip"] for h in ("PC1", "PC2")}
        free = next(a for a in (host_in(net, n) for n in (250, 251, 252)) if a not in used)
        ws.address("PC3", free, "/24")
        assert ws.ping("PC1", ws.read_host("PC2")["ip"])
        ws.answer("fill its MAC address table", "The source MAC of frames arriving on each port")
        ws.answer("has not learned", "It is sent out of every other working port")

    def wrong(ws):
        ws.cable("PC2", "Eth0", "SW1", "Port2")
        ws.cable("PC3", "Eth0", "SW1", "Port3")
        ws.address("PC3", "172.20.0.9", "/24")
        ws.answer("fill its MAC address table", "The source MAC of frames arriving on each port")
        ws.answer("has not learned", "It is sent out of every other working port")
        return "PC1 can ping PC3"


@lab("ARP discovery", "a successful ping from PC1 to Server1 and correct ARP answers",
     "answer the ARP questions wrongly without running a ping")
class arp:
    def right(ws, variant):
        assert ws.ping("PC1", ws.read_host("Server1")["ip"])
        ws.answer("destination MAC does an ARP request", "ff:ff:ff:ff:ff:ff (broadcast)")
        ws.answer("Who sends the ARP reply", "The device that owns the requested IP address")
        ws.answer("second ping", "PC1 still has the answer in its ARP cache")

    def wrong(ws):
        ws.answer("destination MAC does an ARP request", "Server1's MAC")
        ws.answer("Who sends the ARP reply", "The switch")
        ws.answer("second ping", "ICMP never needs ARP")
        return "You ran a successful ping"


@lab("Different subnets", "PC1 and PC2 addressed in different networks, no router, ping fails",
     "put both computers in the same network")
class subnets:
    def right(ws, variant):
        first, second = nets(ws.brief())[:2]
        ws.address("PC1", host_in(first, 10), "/24")
        ws.address("PC2", host_in(second, 10), "/24")
        ws.answer("Why does the ping fail", "PC2 is outside PC1's subnet and PC1 has no next hop to send to")
        ws.answer("put on the wire", "Nothing at all")

    def wrong(ws):
        first = nets(ws.brief())[0]
        ws.address("PC1", host_in(first, 10), "/24")
        ws.address("PC2", host_in(first, 11), "/24")
        ws.answer("Why does the ping fail", "PC2 is outside PC1's subnet and PC1 has no next hop to send to")
        ws.answer("put on the wire", "Nothing at all")
        return "PC1 cannot reach PC2|PC2 has an address"


def _join(ws, last, gateway_ok=True):
    left, right = nets(ws.brief())[:2]
    if not ws.peer_of("R1", "Gi0/1"):
        ws.cable("R1", "Gi0/1", "SW2", "Port1")
    ws.address("R1", host_in(left, last), "/24", port="Gi0/0")
    ws.address("R1", host_in(right, last), "/24", port="Gi0/1")
    ws.address("PC1", gateway=host_in(left, last if gateway_ok else 99))
    ws.address("PC2", gateway=host_in(right, last))


@lab("Basic routing", "R1 addressed in both networks, hosts use it as gateway, pings work both ways",
     "point PC1 at a gateway address nothing owns", "router uses the .254 address in each network")
class routing:
    def right(ws, variant):
        _join(ws, 253 if variant else 1)

    def wrong(ws):
        _join(ws, 1, gateway_ok=False)
        return "PC1 can ping PC2"


@lab("Incorrect default gateway", "PC1's gateway is R1's address on PC1's network; R1 untouched",
     "use R1's address on the other network as PC1's gateway")
class gateway:
    def right(ws, variant):
        ws.address("PC1", gateway=ws.read_host("R1", "Gi0/0")["ip"])
        ws.answer("affected by a wrong default gateway", "Only traffic to other networks")

    def wrong(ws):
        ws.address("PC1", gateway=ws.read_host("R1", "Gi0/1")["ip"])
        ws.answer("affected by a wrong default gateway", "Only traffic to other networks")
        return "PC1 can ping PC2"


def _bad_mask(ws):
    return next(h for h in ("PC1", "PC2", "PC3") if ws.read_host(h)["prefix"] != "/24")


@lab("Incorrect subnet mask", "every computer has the /24 mask; all pings work",
     "change the wrong mask to another wrong one (/26)", "type the mask in dotted form")
class mask:
    def right(ws, variant):
        host = next((h for h in ("PC1", "PC2", "PC3") if ws.read_host(h)["prefix"] != "/24"), None)
        ws.address(host, prefix="255.255.255.0" if variant else "/24")

    def wrong(ws):
        ws.address(_bad_mask(ws), prefix="/26")
        return "is configured for"


def _static(ws, default_routes):
    left, right = nets(ws.brief())[0], None
    right = next(n for n in nets(" ".join(ws.tasks())) if n != left)
    r1_link = ws.read_host("R1", "Gi0/1")["ip"]
    r2_link = ws.read_host("R2", "Gi0/0")["ip"]
    for router in ("R1", "R2"):
        ws.remove_routes(router)
    ws.add_route("R1", "0.0.0.0/0" if default_routes else right, r2_link)
    ws.add_route("R2", "0.0.0.0/0" if default_routes else left, r1_link)


@lab("Static routing", "each router has a route to the far LAN; pings work both ways",
     "configure only the forward route, not the return route", "default routes instead of specific ones")
class static:
    def right(ws, variant):
        _static(ws, variant)

    def wrong(ws):
        left = nets(ws.brief())[0]
        right = next(n for n in nets(" ".join(ws.tasks())) if n != left)
        r2_link = ws.read_host("R2", "Gi0/0")["ip"]
        ws.remove_routes("R2")
        if not ws.routes("R1"):
            ws.add_route("R1", right, r2_link)
        return "PC1 can ping PC2|PC2 can ping PC1"


# --- switching: beginner ------------------------------------------------------------------

def _mac_answers(ws):
    ws.answer("record for port 1", "A's source MAC")
    ws.answer("first (broadcast) ARP request", "Flooded it to every other port")


@lab("Explore MAC address learning", "C cabled to SW1, A reaches B and C, learning questions answered",
     "cable C but never run the ping from A to B", "C on Port20")
class sw_mac:
    def right(ws, variant):
        if not ws.peer_of("C", "Eth0"):
            ws.cable("C", "Eth0", "SW1", "Port20" if variant else "Port3")
        assert ws.ping("A", ws.read_host("B")["ip"])
        _mac_answers(ws)

    def wrong(ws):
        ws.cable("C", "Eth0", "SW1", "Port3")
        _mac_answers(ws)
        return "successful ping from A to B"


def _flood_answers(ws):
    ws.answer("who received A's ARP request", "B, C and D")
    ws.answer("who receives A's echo request", "Only B")


@lab("Observe broadcast flooding", "the switch port facing C is shut down; A still reaches B and D, not C",
     "disable C's own network interface and leave the switch port up")
class sw_flood:
    def right(ws, variant):
        assert ws.ping("A", ws.read_host("B")["ip"])
        port = ws.port_to("SW1", "C")
        ws.configure("SW1", [port], admin="down")
        _flood_answers(ws)

    def wrong(ws):
        assert ws.ping("A", ws.read_host("B")["ip"])
        ws.select("C")
        ws.form.locator('input[name="enabled:Eth0"]').uncheck()
        ws.form.get_by_role("button", name="Apply changes").click()
        ws.settle()
        ws.log("C Eth0: disable the computer's interface")
        _flood_answers(ws)
        return "switch port facing C"


@lab("Create a VLAN", "both new VLANs exist on SW1 and no port has moved",
     "create only the first VLAN", "create them in the other order with other names")
class sw_vlan:
    def right(ws, variant):
        wanted = numbers(ws)[:2]
        have = ws.vlans("SW1")
        for vlan in (reversed(wanted) if variant else wanted):
            if vlan not in have:
                ws.add_vlan("SW1", vlan, f"Team-{vlan}" if variant else "")
        ws.answer("Which VLAN are the ports of A and B in now", "VLAN 1")

    def wrong(ws):
        ws.add_vlan("SW1", numbers(ws)[0])
        ws.answer("Which VLAN are the ports of A and B in now", "VLAN 1")
        return "exists and is active"


@lab("Assign access ports", "A and B in one VLAN, C and D in the other, and the two isolated",
     "put B in the wrong VLAN", "one port at a time instead of in bulk")
class sw_access:
    def right(ws, variant):
        put_in_vlans(ws, "SW1", members(ws), one_by_one=bool(variant))

    def wrong(ws):
        wanted = members(ws)
        put_in_vlans(ws, "SW1", dict(wanted, B=wanted["C"]))
        return "B is in VLAN"


def _departments(ws, wanted):
    have = ws.vlans("SW1")
    for vlan in sorted(set(wanted.values()) - set(have)):
        ws.add_vlan("SW1", vlan)
    put_in_vlans(ws, "SW1", wanted)
    if any("How many broadcast domains" in q for q in ws.panel.locator("legend").all_inner_texts()):
        ws.answer("How many broadcast domains", "Two")


@lab("Separate two departments", "A, C in one VLAN and B, D in another",
     "swap one user between the departments")
class sw_departments:
    def right(ws, variant):
        _departments(ws, members(ws))

    def wrong(ws):
        wanted = members(ws)
        _departments(ws, dict(wanted, B=wanted["A"]))
        return "B is in VLAN"


@lab("Configure multiple VLANs", "three VLANs with two hosts each, isolated from one another",
     "leave the third VLAN's hosts in the second VLAN", "one port at a time")
class sw_multivlan:
    def right(ws, variant):
        wanted = members(ws)
        for vlan in sorted(set(wanted.values()) - set(ws.vlans("SW1"))):
            ws.add_vlan("SW1", vlan)
        put_in_vlans(ws, "SW1", wanted, one_by_one=bool(variant))

    def wrong(ws):
        wanted = members(ws)
        sw_multivlan.right_for(ws, dict(wanted, E=wanted["C"], F=wanted["C"]))
        return "E is in VLAN"


def _multi(ws, wanted):
    for vlan in sorted(set(wanted.values()) - set(ws.vlans("SW1"))):
        ws.add_vlan("SW1", vlan)
    put_in_vlans(ws, "SW1", wanted)


sw_multivlan.right_for = _multi


# --- switching: intermediate ----------------------------------------------------------------

def _uplink(ws, switch, peer, **settings):
    ws.configure(switch, [ws.port_to(switch, peer)], **settings)


@lab("Connect switches using a trunk", "one cable between the switches, trunk at both ends",
     "make only one end a trunk", "use Port10 and Port11 for the link")
class sw_trunk:
    def right(ws, variant):
        ports = ("Port10", "Port11") if variant else ("Port24", "Port24")
        if not any(r["peer"] and r["peer"].startswith("SW2 ") for r in ws.ports("SW1").values()):
            ws.cable("SW1", ports[0], "SW2", ports[1])
        _uplink(ws, "SW1", "SW2", mode="trunk")
        _uplink(ws, "SW2", "SW1", mode="trunk")

    def wrong(ws):
        ws.cable("SW1", "Port24", "SW2", "Port24")
        _uplink(ws, "SW1", "SW2", mode="trunk")
        return "joined by a trunk"


def _allowed(ws):
    found = ws.task(r"trunk carries (\d+) and (\d+) but not (\d+)")
    return tuple(map(int, found))


@lab("Configure allowed VLANs", "the trunk passes the two permitted VLANs and blocks the third",
     "permit only one of the two required VLANs", "list that also names the native VLAN 1")
class sw_allowed:
    def right(ws, variant):
        first, second, _ = _allowed(ws)
        allowed = f"1,{first},{second}" if variant else f"{first},{second}"
        _uplink(ws, "SW1", "SW2", allowed=allowed)
        if variant:
            # Restricting one end is not enough: the lab asks for both.
            passed, results = ws.check()
            assert not passed and any("but not" in t for ok, t in results if not ok), "one end was accepted"
        _uplink(ws, "SW2", "SW1", allowed=allowed)

    def wrong(ws):
        first, _, _ = _allowed(ws)
        _uplink(ws, "SW1", "SW2", allowed=str(first))
        _uplink(ws, "SW2", "SW1", allowed=str(first))
        return "trunk carries"


@lab("Configure native VLANs", "native VLAN 99 at both ends and both user VLANs working",
     "change the native VLAN at one end only")
class sw_native:
    def right(ws, variant):
        _uplink(ws, "SW1", "SW2", native=99)
        _uplink(ws, "SW2", "SW1", native=99)
        ws.answer("What did the mismatch do", "Moved untagged frames into another VLAN")

    def wrong(ws):
        _uplink(ws, "SW1", "SW2", native=99)
        ws.answer("What did the mismatch do", "Moved untagged frames into another VLAN")
        return "native VLAN 99 at both ends"


def _tag_answers(ws):
    ws.answer("802.1Q tagged", "0x8100")
    ws.answer("Where is the tag removed", "When the frame leaves an access port")


@lab("Observe 802.1Q tagging", "the named VLAN is native at both ends and traffic still works",
     "change the native VLAN at one end only")
class sw_tagging:
    def right(ws, variant):
        vlan = int(ws.task(r"VLAN (\d+) is the native VLAN")[0])
        _uplink(ws, "SW1", "SW2", native=vlan)
        _uplink(ws, "SW2", "SW1", native=vlan)
        assert ws.ping("A", ws.read_host("C")["ip"])
        _tag_answers(ws)

    def wrong(ws):
        vlan = int(ws.task(r"VLAN (\d+) is the native VLAN")[0])
        _uplink(ws, "SW1", "SW2", native=vlan)
        _tag_answers(ws)
        return "native VLAN at both ends"


def _routed_vlans(ws):
    return [int(n) for n in dict.fromkeys(re.findall(r"VLAN (\d+): 192\.168", ws.brief()))]


def _stick(ws, vlans, number=lambda n, vlan: vlan):
    for n, vlan in enumerate(vlans, 1):
        ws.add_sub("R1", number(n, vlan), vlan, f"192.168.{vlan}.1")


@lab("Router-on-a-stick", "trunk to R1 and one subinterface per VLAN as its gateway",
     "give each subinterface the other VLAN's number", "subinterfaces numbered 1 and 2")
class sw_stick:
    def right(ws, variant):
        vlans = _routed_vlans(ws)
        _uplink(ws, "SW1", "R1", mode="trunk")
        if ws.subinterfaces("R1"):
            ws.remove_subinterfaces("R1")
        _stick(ws, vlans, (lambda n, vlan: n) if variant else (lambda n, vlan: vlan))

    def wrong(ws):
        first, second = _routed_vlans(ws)
        _uplink(ws, "SW1", "R1", mode="trunk")
        ws.add_sub("R1", first, second, f"192.168.{first}.1")
        ws.add_sub("R1", second, first, f"192.168.{second}.1")
        return "subinterface for VLAN|can ping"


@lab("Route three VLANs", "all three VLANs allowed on the trunk and routed",
     "add the subinterfaces but leave the trunk's allowed list", "allowed list written out instead of 'all'")
class sw_three:
    def right(ws, variant):
        vlans = _routed_vlans(ws)
        existing = ws.subinterfaces("R1")
        for vlan in vlans:
            if f"Gi0/0.{vlan}" not in existing:
                ws.add_sub("R1", vlan, vlan, f"192.168.{vlan}.1")
        _uplink(ws, "SW1", "R1", allowed=",".join(map(str, vlans)) if variant else "all")

    def wrong(ws):
        for vlan in _routed_vlans(ws)[1:]:
            ws.add_sub("R1", vlan, vlan, f"192.168.{vlan}.1")
        return "trunk carries all three"


@lab("Configure a multilayer switch", "an SVI per VLAN with IP routing enabled",
     "add the SVIs but leave IP routing off", "routing enabled first, dotted mask")
class sw_multilayer:
    def right(ws, variant):
        if variant:
            ws.ip_routing("DSW1")
        have = ws.svis("DSW1")
        for vlan in _routed_vlans(ws):
            if vlan not in have:
                ws.add_svi("DSW1", vlan, f"192.168.{vlan}.1", "255.255.255.0" if variant else "/24")
        if not variant:
            ws.ip_routing("DSW1")

    def wrong(ws):
        for vlan in _routed_vlans(ws):
            ws.add_svi("DSW1", vlan, f"192.168.{vlan}.1")
        return "IP routing is enabled"


def _bring_up(ws, create, enable_first=False):
    vlans = _routed_vlans(ws)

    def enable():
        for vlan in ws.svis("DSW1"):
            ws.enable_svi("DSW1", vlan)

    if enable_first:
        enable()
    if create:
        for vlan in sorted(set(vlans) - set(ws.vlans("DSW1"))):
            ws.add_vlan("DSW1", vlan)
    if not enable_first:
        enable()


@lab("Configure and repair SVIs", "all three VLAN interfaces up",
     "enable the shut interface but do not create the missing VLAN", "repair in the other order")
class sw_svi:
    def right(ws, variant):
        _bring_up(ws, True, enable_first=bool(variant))

    def wrong(ws):
        _bring_up(ws, False)
        return r"Vlan\d+ is up"


def _tree(ws):
    return {name: ws.spanning_tree(name) for name in ("SW1", "SW2", "SW3")}


def _root_answers(ws, root, blocked):
    ws.answer("Which switch is the root bridge", root)
    ws.answer("Which switch has the blocked port", blocked)
    ws.answer("Why was that root chosen", "It has the lowest bridge priority")


@lab("Identify the STP root bridge", "the root and blocking switch read from the Spanning Tree tabs",
     "name the switch with the blocked port as root")
class sw_root:
    def right(ws, variant):
        tree = _tree(ws)
        root = next(n for n, t in tree.items() if t["root"])
        blocked = next(n for n, t in tree.items() if any(r.startswith("Blocked") for r in t["roles"].values()))
        assert ws.ping("A", ws.read_host("C")["ip"])
        _root_answers(ws, root, blocked)

    def wrong(ws):
        tree = _tree(ws)
        blocked = next(n for n, t in tree.items() if any(r.startswith("Blocked") for r in t["roles"].values()))
        assert ws.ping("A", ws.read_host("C")["ip"])
        _root_answers(ws, blocked, blocked)
        return "Which switch is the root bridge"


def _wanted_roots(ws):
    return (ws.task(r"^(SW\d) is the root bridge")[0], ws.task(r"^(SW\d) becomes root")[0])


@lab("Change the root election", "the named switch is root and the named backup takes over",
     "set the primary only, so the backup is not the one asked for", "priorities 0, 4096 and 8192")
class sw_election:
    def right(ws, variant):
        primary, backup = _wanted_roots(ws)
        third = next(n for n in ("SW1", "SW2", "SW3") if n not in (primary, backup))
        values = (0, 4096, 8192) if variant else (4096, 8192, 32768)
        for switch, priority in zip((primary, backup, third), values):
            ws.stp(switch, priority=priority)
        ws.converge()

    def wrong(ws):
        primary, _ = _wanted_roots(ws)
        ws.stp(primary, priority=0)
        return "becomes root"


def _detour(ws):
    return ws.task(r"^(SW\d)'s root port faces (SW\d)")


@lab("Modify STP path costs", "the leaf switch reaches the root through the other switch",
     "raise the cost on the root's side of the link", "a cost of 50, set on the Interfaces tab")
class sw_costs:
    def right(ws, variant):
        leaf, _ = _detour(ws)
        ws.configure(leaf, [ws.port_to(leaf, "SW1")], cost=50 if variant else 100)
        ws.converge()

    def wrong(ws):
        leaf, _ = _detour(ws)
        ws.configure("SW1", [ws.port_to("SW1", leaf)], cost=100)
        return "root port faces"


def _failover_answers(ws):
    ws.answer("What is the backup port doing", "Blocking")
    ws.answer("until the backup forwards", "30 seconds")


@lab("Restore connectivity after link failure", "Spanning Tree on both switches and a second, blocked link",
     "enable Spanning Tree but add no second cable", "backup on Port7 and Port8")
class sw_failover:
    def right(ws, variant):
        for switch in ("SW1", "SW2"):
            ws.stp(switch, enabled=True)
        links = [r for r in ws.ports("SW1").values() if r["peer"] and r["peer"].startswith("SW2 ")]
        if len(links) < 2:
            ws.cable("SW1", "Port7" if variant else "Port2", "SW2", "Port8" if variant else "Port2")
        ws.converge()
        _failover_answers(ws)

    def wrong(ws):
        for switch in ("SW1", "SW2"):
            ws.stp(switch, enabled=True)
        _failover_answers(ws)
        return "either inter-switch cable removed"


def _two_site_vlans(ws):
    return tuple(map(int, re.search(r"A, C: 192\.168\.(\d+)\.0/24; B, D: 192\.168\.(\d+)", ws.brief()).groups()))


@lab("Troubleshoot a multi-switch network", "both VLANs work across the trunk and stay separate",
     "fix only the allowed list", "matching native VLAN 99 and an explicit allowed list")
class sw_trouble:
    def right(ws, variant):
        first, second = _two_site_vlans(ws)
        ws.configure("SW2", [ws.port_to("SW2", "D")], mode="access", vlan=second)
        allowed = f"{first},{second},99" if variant else "all"
        for switch, peer in (("SW1", "SW2"), ("SW2", "SW1")):
            _uplink(ws, switch, peer, native=99 if variant else 1, allowed=allowed)

    def wrong(ws):
        _uplink(ws, "SW1", "SW2", allowed="all")
        _uplink(ws, "SW2", "SW1", allowed="all")
        return "D is in VLAN"


def _enterprise(ws, priority, fix_uplink=True):
    vlans = _routed_vlans(ws)
    ws.stp("CORE", priority=priority)
    if priority != 0:
        ws.stp("SW1", priority=32768)
    have = ws.svis("CORE")
    for vlan in vlans:
        if vlan not in have:
            ws.add_svi("CORE", vlan, f"192.168.{vlan}.1")
    ws.ip_routing("CORE")
    if fix_uplink:
        _uplink(ws, "SW2", "CORE", mode="trunk")
    ws.configure("SW1", [ws.port_to("SW1", "B")], mode="access", vlan=members(ws)["B"])
    ws.converge()


@lab("Enterprise departmental network", "core is root and routes all VLANs; redundant trunks; users correct",
     "leave one uplink as an access port", "core priority 0, leaving SW1's priority alone")
class sw_enterprise:
    def right(ws, variant):
        _enterprise(ws, 0 if variant else 4096)

    def wrong(ws):
        _enterprise(ws, 0, fix_uplink=False)
        return "uplink is a trunk|with any one inter-switch link removed"
