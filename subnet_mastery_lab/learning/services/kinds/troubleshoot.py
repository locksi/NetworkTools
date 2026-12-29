"""Troubleshooting scenarios with stated assumptions.

These are addressing puzzles, not a network emulator. Each scenario states what
is true about cabling, VLANs, routing and filtering so that exactly one
explanation fits.
"""

import ipaddress

from ..question_generator import ADVANCED, BEGINNER, INTERMEDIATE
from .base import Kind, as_ip, as_prefix, choice_field, text_field

YES_NO = [("yes", "Yes, on-link"), ("no", "No, it would go to a gateway")]


class TroubleKind(Kind):
    topic = "trouble"
    mistake_category = "troubleshoot"

    def diagrams(self, q):
        return [(q.ip, q.prefix)]


def lan(difficulty, rng):
    prefix = rng.choice({BEGINNER: (24, 25, 26), INTERMEDIATE: (26, 27, 28), ADVANCED: (20, 22, 27, 28, 29)}
                        [difficulty])
    address = int(ipaddress.ip_address(f"192.168.{rng.randrange(1, 240)}.{rng.randrange(256)}"))
    return ipaddress.ip_network((address, prefix), strict=False)


def host_in(network, rng):
    return str(network[rng.randrange(1, network.num_addresses - 1)])


class MaskMismatch(TroubleKind):
    code, label, widget = "ts_mask", "Mismatched subnet masks", "fields"

    def generate(self, difficulty, rng):
        while True:
            narrow = lan(difficulty, rng)
            wide_prefix = max(16, narrow.prefixlen - rng.choice((1, 2)))
            wide = narrow.supernet(new_prefix=wide_prefix)
            a, b = host_in(narrow, rng), host_in(wide, rng)
            if ipaddress.ip_address(b) not in narrow:
                break
        first = [a, narrow.prefixlen]
        second = [b, wide_prefix]
        if rng.random() < 0.5:
            first, second = second, first
        return {"ip": first[0], "prefix": first[1], "params": {"a": first, "b": second}}

    def prompt(self, q):
        return ("PC A and PC B are on the same switch and VLAN, with no router and no host firewall. They "
                "cannot reliably talk. What does each PC believe about the other?")

    def context(self, q):
        return {"facts": {"head": ["Host", "Address", "Mask"], "rows": [
            [name, ip, str(ipaddress.ip_network(f"0.0.0.0/{p}").netmask)]
            for name, (ip, p) in (("PC A", q.params["a"]), ("PC B", q.params["b"]))]}}

    def fields(self, q):
        return {"a": choice_field("According to PC A, is PC B on A's subnet?", YES_NO),
                "b": choice_field("According to PC B, is PC A on B's subnet?", YES_NO)}

    def expected(self, q):
        def sees(mine, other):
            network = ipaddress.ip_network(f"{mine[0]}/{mine[1]}", strict=False)
            return "yes" if ipaddress.ip_address(other[0]) in network else "no"

        return {"a": sees(q.params["a"], q.params["b"]), "b": sees(q.params["b"], q.params["a"])}

    def hint(self, q, mistake):
        return "Each PC applies only its own mask. Work out both networks separately."

    def diagrams(self, q):
        return [tuple(q.params["a"]), tuple(q.params["b"])]

    def solution(self, q):
        steps = []
        for name, (ip, prefix) in (("A", q.params["a"]), ("B", q.params["b"])):
            network = ipaddress.ip_network(f"{ip}/{prefix}", strict=False)
            steps.append(f"PC {name} computes its subnet as {network}: {network[0]} to {network[-1]}.")
        steps.append(
            "One side treats the other as on-link while the other sends replies to a gateway that does not "
            "exist here, so two-way traffic fails. Give both hosts the same mask. (A matching mask fixes the "
            "addressing only; VLAN, firewall and cabling still have to be right.)")
        return steps


PROBLEMS = [("outside", "The gateway is not in the host's subnet"),
            ("network", "The gateway is the subnet's network address"),
            ("broadcast", "The gateway is the subnet's broadcast address"),
            ("self", "The gateway is the host's own address")]


class BadGateway(TroubleKind):
    code, label, widget = "ts_gateway", "Wrong default gateway", "fields"
    reference_label = "A valid answer"

    def generate(self, difficulty, rng):
        network = lan(difficulty, rng)
        while True:
            host = network[rng.randrange(2, network.num_addresses - 2)]
            fault = rng.choice([p[0] for p in PROBLEMS])
            gateway = {
                "outside": network[0] - rng.randrange(2, network.num_addresses),
                "network": network[0], "broadcast": network[-1], "self": host,
            }[fault]
            if host != network[1]:
                break
        return {"ip": str(host), "prefix": network.prefixlen,
                "params": {"gateway": str(gateway), "fault": fault}}

    def _network(self, q):
        return ipaddress.ip_network(f"{q.ip}/{q.prefix}", strict=False)

    def prompt(self, q):
        return ("This PC reaches its own subnet but nothing beyond it. The router and its interface are "
                "working. What is wrong, and what could the gateway be?")

    def context(self, q):
        return {"facts": {"head": ["Setting", "Value"], "rows": [
            ["IP address", q.ip], ["Subnet mask", str(self._network(q).netmask)],
            ["Default gateway", q.params["gateway"]]]}}

    def fields(self, q):
        return {"problem": choice_field("What is wrong?", PROBLEMS),
                "gateway": text_field("An address the gateway could use")}

    def expected(self, q):
        return {"problem": q.params["fault"], "gateway": str(self._network(q)[1])}

    def check(self, q, response):
        network = self._network(q)
        gateway = as_ip(response.get("gateway", ""))
        usable = (gateway is not None and ipaddress.ip_address(gateway) in network
                  and gateway not in (str(network[0]), str(network[-1]), q.ip))
        return {"problem": response.get("problem") == q.params["fault"], "gateway": usable}

    def answer_text(self, q):
        network = self._network(q)
        return (f"{dict(PROBLEMS)[q.params['fault']]}; the gateway can be any usable address from "
                f"{network[1]} to {network[-2]} except {q.ip}, matching the router's interface")

    def hint(self, q, mistake):
        return "Find the host's network and broadcast addresses first. The gateway must lie strictly between."

    def solution(self, q):
        network = self._network(q)
        return [
            f"{q.ip}/{q.prefix} is in {network}: usable {network[1]} to {network[-2]}.",
            f"The configured gateway {q.params['gateway']} fails because: "
            f"{dict(PROBLEMS)[q.params['fault']].lower()}.",
            "A host can only hand packets to a gateway it can reach directly, so the gateway must be a usable "
            "address of the host's own subnet, and the one actually configured on the router.",
        ]


class PointToPoint(TroubleKind):
    code, label, widget = "ts_p2p", "Point-to-point link addressing", "fields"

    def generate(self, difficulty, rng):
        prefix = {BEGINNER: 30, INTERMEDIATE: rng.choice((30, 31)), ADVANCED: 31}[difficulty]
        base = f"10.{rng.randrange(256)}.{rng.randrange(256)}.0"
        # Never the first block: its start would be the address already on screen.
        number = rng.randrange(2, {30: 64, 31: 128}[prefix] + 1)
        return {"ip": base, "prefix": prefix, "params": {"number": number, "ask_prefix": difficulty == ADVANCED}}

    def _link(self, q):
        start = ipaddress.ip_address(q.ip) + (q.params["number"] - 1) * 2 ** (32 - q.prefix)
        return ipaddress.ip_network(f"{start}/{q.prefix}")

    def _usable(self, q):
        link = self._link(q)
        return [str(link[0]), str(link[1])] if q.prefix == 31 else [str(link[1]), str(link[2])]

    def _ordinal(self, q):
        n = q.params["number"]
        return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"

    def prompt(self, q):
        if q.params["ask_prefix"]:
            return ("Two routers need a point-to-point link and both support 31-bit addressing (RFC 3021). "
                    "Which prefix uses the fewest addresses? Then, using blocks of that size inside "
                    f"{q.ip}/24, give the two interface addresses of the {self._ordinal(q)} block "
                    "(the block starting at .0 is the 1st).")
        return (f"Two routers use the {self._ordinal(q)} /{q.prefix} block inside {q.ip}/24 for their link "
                "(the block starting at .0 is the 1st). Give the two interface addresses.")

    def fields(self, q):
        fields = {"first": text_field("Router A address"), "second": text_field("Router B address")}
        if q.params["ask_prefix"]:
            fields = {"prefix": text_field("Prefix"), **fields}
        return fields

    def expected(self, q):
        answers = dict(zip(("first", "second"), self._usable(q)))
        return {"prefix": "/31", **answers} if q.params["ask_prefix"] else answers

    def diagrams(self, q):
        return [(self._usable(q)[0], q.prefix)]

    def check(self, q, response):
        """Either router may take either address, but not the same one."""
        usable = set(self._usable(q))
        first, second = as_ip(response.get("first", "")), as_ip(response.get("second", ""))
        result = {"first": first in usable, "second": second in usable and second != first}
        if q.params["ask_prefix"]:
            result = {"prefix": as_prefix(response.get("prefix", "")) == "/31", **result}
        return result

    def hint(self, q, mistake):
        return ("A /30 has four addresses, two of them usable. A /31 point-to-point link has two addresses "
                "and both are used: there is no broadcast.")

    def solution(self, q):
        link, (low, high) = self._link(q), self._usable(q)
        where = f"Blocks of {link.num_addresses} start every {link.num_addresses}, so that one is {link}."
        if q.prefix == 31:
            return [where, f"/31 (RFC 3021) gives a two-address link with no network or broadcast address: "
                    f"{low} and {high}. It works only if both ends support it."]
        return [where, f"A /30 holds 4 addresses: network {link[0]}, usable {low} and {high}, then the broadcast.",
                "Where both routers support it, a /31 would use half the space."]


CAUSES = [("addressing", "IP addressing: the hosts disagree about subnets or use a bad address"),
          ("vlan", "Layer 2: the switch ports are in different VLANs"),
          ("routing", "Routing: a router has no route to the destination or back"),
          ("firewall", "Filtering: a firewall rule blocks this traffic"),
          ("physical", "Physical: a link or interface is down")]

# Each story states enough to rule out every cause but one. {a}, {b} and {p} are filled in.
STORIES = (
    ("vlan", True, "PC A {a}/{p} and PC B {b}/{p} are on the same switch. Ping fails both ways, both links are "
                   "up, no filtering is configured. The switch shows A's port in VLAN 10 and B's in VLAN 20, and "
                   "no device routes between the VLANs."),
    ("firewall", True, "PC A {a}/{p} and server B {b}/{p} share a VLAN. Ping succeeds both ways. A cannot open "
                       "the web page on B, while a browser on B itself can. The web service is running and listening "
                       "on all addresses."),
    ("physical", True, "PC A {a}/{p} and PC B {b}/{p} share a VLAN with no filtering. Ping fails. The switch shows "
                       "B's port as down and B's network adapter reports no link."),
    ("routing", False, "PC A {a}/{p} and server B {b}/{p} are on different subnets joined by two routers. Both "
                       "hosts can ping their own gateway, links are up and no filtering exists. The first router "
                       "has a route to B's subnet; the second has no route back to A's subnet."),
    ("routing", False, "Server B {b}/{p} is in another site. PC A {a}/{p} reaches its gateway, but the gateway "
                       "answers 'destination network unreachable' for B. No filtering is configured."),
    ("addressing", True, "PC A {a}/{p} and PC B {b}/{p} share a VLAN with no filtering. A reports 'duplicate "
                         "address detected' and a third device on the segment is found using {a} as well."),
)


class CauseKind(TroubleKind):
    code, label, widget = "ts_cause", "Which kind of fault is it?", "choice"

    def generate(self, difficulty, rng):
        story = rng.randrange(len(STORIES))
        network = lan(difficulty, rng)
        a = host_in(network, rng)
        other = network if STORIES[story][1] else lan(difficulty, rng)
        while True:
            b = host_in(other, rng)
            if b != a and (STORIES[story][1] or not other.overlaps(network)):
                break
            other = network if STORIES[story][1] else lan(difficulty, rng)
        return {"ip": a, "prefix": network.prefixlen,
                "params": {"story": story, "b": b}}

    def prompt(self, q):
        text = STORIES[q.params["story"]][2].format(a=q.ip, b=q.params["b"], p=q.prefix)
        return f"{text} What is the cause?"

    def fields(self, q):
        return {"answer": choice_field("Most direct cause", CAUSES)}

    def expected(self, q):
        return {"answer": STORIES[q.params["story"]][0]}

    def hint(self, q, mistake):
        return "Work up the layers: link, VLAN, addressing, routing, then filtering. What does each fact rule out?"

    def diagrams(self, q):
        return []

    def solution(self, q):
        return [
            f"The cause is: {self.answer_text(q)}.",
            "Matching subnets are necessary for direct delivery but not sufficient: VLAN membership, the "
            "physical link, routing and filtering each have to be right as well.",
        ]


KINDS = (MaskMismatch(), BadGateway(), PointToPoint(), CauseKind())
