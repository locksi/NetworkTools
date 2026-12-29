"""VLSM question types. Plans are graded by the validator, so any valid plan passes."""

import ipaddress

from .. import vlsm_engine as vlsm
from ..question_generator import ADVANCED, BEGINNER, INTERMEDIATE
from .base import Kind, as_ip, as_prefix, choice_field, text_field

DEPARTMENTS = ("Administration", "Finance", "IT", "Guest Wi-Fi", "Sales", "HR", "Voice",
               "Warehouse", "Engineering", "Printers", "Cameras", "Servers")
YES_NO = [("yes", "Yes, it fits"), ("no", "No, it does not fit")]


def block(network):
    return f"{network.network_address}/{network.prefixlen}"


def as_block(value):
    parsed = vlsm.parse_block(value)
    return f"{parsed[0]}/{parsed[1]}" if parsed else None


def parent_network(difficulty, rng):
    prefix = {BEGINNER: 24, INTERMEDIATE: 24, ADVANCED: rng.choice((22, 23, 24))}[difficulty]
    base = rng.choice((
        f"192.168.{rng.randrange(0, 252)}.0", f"10.{rng.randrange(1, 250)}.{rng.randrange(0, 252)}.0",
        f"172.{rng.randrange(16, 32)}.{rng.randrange(0, 252)}.0"))
    return ipaddress.ip_network(f"{base}/{prefix}", strict=False)


def departments(parent, count, rng, fill=1.0):
    """Names and host counts that are guaranteed to fit inside ``fill`` of the parent."""
    while True:
        prefixes = [rng.randrange(parent.prefixlen + 1, min(parent.prefixlen + 7, 31)) for _ in range(count)]
        if sum(vlsm.block_size(p) for p in prefixes) <= parent.num_addresses * fill:
            break
    names = rng.sample(DEPARTMENTS, count)
    result = []
    for name, prefix in zip(names, prefixes):
        low = vlsm.capacity(prefix + 1) + 1 if prefix < 30 else 1
        result.append([name, rng.randrange(low, vlsm.capacity(prefix) + 1)])
    return result


def sized(difficulty, rng):
    return rng.randrange(*{BEGINNER: (2, 4), INTERMEDIATE: (3, 5), ADVANCED: (4, 7)}[difficulty])


def question(parent, params):
    return {"ip": str(parent.network_address), "prefix": parent.prefixlen,
            "params": {"parent": block(parent), **params}}


def plan_of(q):
    return vlsm.allocate(q.params["parent"], q.params["departments"])


def segments(q, allocations):
    return [{"name": n, "hosts": h, "alloc": a} for (n, h), a in zip(q.params["departments"], allocations)]


class VlsmKind(Kind):
    topic = "vlsm"
    mistake_category = "vlsm"

    def diagrams(self, q):
        return []


class VlsmPrefix(VlsmKind):
    code, label, widget = "vlsm_prefix", "Choose the prefix for a requirement", "single"

    def generate(self, difficulty, rng):
        prefix = rng.randrange(*{BEGINNER: (25, 30), INTERMEDIATE: (24, 31), ADVANCED: (19, 31)}[difficulty])
        low = vlsm.capacity(prefix + 1) + 1 if prefix < 30 else 1
        hosts = rng.randrange(low, vlsm.capacity(prefix) + 1)
        return {"ip": "192.168.0.0", "prefix": prefix, "hosts_needed": hosts, "params": {}}

    def prompt(self, q):
        return (f"A LAN segment needs {q.hosts_needed} host addresses. Which prefix gives enough room "
                "with the least waste?")

    def fields(self, q):
        return {"answer": text_field("Prefix (such as /26)")}

    def expected(self, q):
        return {"answer": f"/{vlsm.prefix_for_hosts(q.hosts_needed)}"}

    def normalise(self, q, name, value):
        return as_prefix(value)

    def hint(self, q, mistake):
        return "Add 2 (network and broadcast) to the requirement, then round up to a power of two."

    def solution(self, q):
        prefix = vlsm.prefix_for_hosts(q.hosts_needed)
        return [
            f"{q.hosts_needed} hosts plus a network and a broadcast address is {q.hosts_needed + 2} addresses.",
            f"The smallest power of two that holds them is {vlsm.block_size(prefix)} = 2^{32 - prefix}.",
            f"{32 - prefix} host bits leave a prefix of /{prefix}: {vlsm.capacity(prefix)} usable hosts.",
        ]


class VlsmNext(VlsmKind):
    code, label, widget = "vlsm_next", "Find the next aligned block", "single"

    def generate(self, difficulty, rng):
        parent = parent_network(difficulty, rng)
        first = rng.randrange(parent.prefixlen + 2, parent.prefixlen + 6)
        span = {BEGINNER: (first, first), INTERMEDIATE: (first - 1, first + 1),
                ADVANCED: (first - 1, first + 2)}[difficulty]
        wanted = rng.randrange(max(span[0], parent.prefixlen + 1), min(span[1], 30) + 1)
        used = ipaddress.ip_network((int(parent.network_address), first))
        return question(parent, {"used": block(used), "wanted": wanted})

    def _answer(self, q):
        return vlsm.next_free(q.params["parent"], [ipaddress.ip_network(q.params["used"])], q.params["wanted"])

    def prompt(self, q):
        return (f"Inside {q.params['parent']}, {q.params['used']} is already allocated. What is the network "
                f"address of the first free /{q.params['wanted']} block?")

    def fields(self, q):
        return {"answer": text_field("Network address")}

    def expected(self, q):
        return {"answer": str(self._answer(q).network_address)}

    def normalise(self, q, name, value):
        return as_ip(str(value).split("/")[0])

    def mistake(self, q, response):
        return "boundary"

    def hint(self, q, mistake):
        return (f"A /{q.params['wanted']} block holds {vlsm.block_size(q.params['wanted'])} addresses and must "
                "start on a multiple of that size, after the used block ends.")

    def solution(self, q):
        used = ipaddress.ip_network(q.params["used"])
        answer = self._answer(q)
        return [
            f"{used} runs from {used[0]} to {used[-1]}.",
            f"/{q.params['wanted']} blocks of {answer.num_addresses} can only start on multiples of that size.",
            f"The first such start that is clear of the used block is {answer.network_address}.",
        ]

    def solution_map(self, q):
        used = ipaddress.ip_network(q.params["used"])
        return [("Allocations", vlsm.space_map(q.params["parent"],
                                               [("used", used), ("next", self._answer(q))]))]


class VlsmPlan(VlsmKind):
    code, label, widget = "vlsm_plan", "Allocate the departments", "fields"
    minimise = False
    reference_label = "One valid plan"

    def generate(self, difficulty, rng):
        parent = parent_network(difficulty, rng)
        fill = {BEGINNER: 0.75, INTERMEDIATE: 0.9, ADVANCED: 1.0}[difficulty]
        return question(parent, {"departments": departments(parent, sized(difficulty, rng), rng, fill)})

    def prompt(self, q):
        aim = " Use as few addresses as possible." if self.minimise else ""
        return (f"Allocate a separate subnet inside {q.params['parent']} to every segment below, "
                f"written as address/prefix. Any valid layout is accepted.{aim}")

    def fields(self, q):
        return {
            f"a{i}": text_field(f"{name} ({hosts} hosts)", **{"data-alloc": name})
            for i, (name, hosts) in enumerate(q.params["departments"])
        }

    def expected(self, q):
        return {f"a{i}": block(network) for i, (_, _, network) in enumerate(plan_of(q))}

    def normalise(self, q, name, value):
        return as_block(value)

    def report(self, q, response):
        allocations = [str(response.get(f"a{i}", "")) for i in range(len(q.params["departments"]))]
        return vlsm.validate_plan(q.params["parent"], segments(q, allocations))

    def check(self, q, response):
        return {
            f"a{i}": row["ok"] and not (self.minimise and row.get("larger_than_needed"))
            for i, row in enumerate(self.report(q, response)["rows"])
        }

    def answer_text(self, q):
        plan = "; ".join(f"{name} {block(network)}" for name, _, network in plan_of(q))
        return f"one valid plan is {plan}"

    def mistake(self, q, response):
        codes = [c for row in self.report(q, response)["rows"] for c in row["codes"]]
        order = (("overlap", "overlap"), ("boundary", "boundary"), ("capacity", "hosts"), ("format", "format"))
        return next((category for code, category in order if code in codes), "vlsm")

    def hint(self, q, mistake):
        return ("Size every segment first (hosts + 2, rounded up to a power of two), then place the largest "
                "first: each block then lands on its own boundary.")

    def review_notes(self, q, response):
        """What is wrong with the learner's own plan, segment by segment."""
        report = self.report(q, response)
        notes = [f"{row['name']}: {text}" for row in report["rows"] for text in row["problems"]]
        if self.minimise:
            notes += [f"{row['name']}: the block is larger than {row['hosts']} hosts need."
                      for row in report["rows"] if row.get("larger_than_needed")]
        return notes

    def solution(self, q):
        steps = [
            f"{name}: {hosts} hosts need /{network.prefixlen} ({network.num_addresses} addresses)."
            for name, hosts, network in sorted(plan_of(q), key=lambda r: r[2].prefixlen)
        ]
        free = vlsm.free_blocks(q.params["parent"], [r[2] for r in plan_of(q)])
        steps.append("Placing them largest first keeps every block aligned. Left free: "
                     + (", ".join(str(f) for f in free) or "nothing") + ".")
        return steps

    def context(self, q):
        return {"planner_parent": q.params["parent"]}

    def solution_map(self, q):
        return [("One valid plan", vlsm.space_map(q.params["parent"], [(n, net) for n, _, net in plan_of(q)]))]


class VlsmMinimise(VlsmPlan):
    code, label = "vlsm_min", "Allocate with no waste"
    minimise = True


class VlsmOverlap(VlsmKind):
    code, label, widget = "vlsm_overlap", "Find the overlap", "choice"

    def generate(self, difficulty, rng):
        count = {BEGINNER: 3, INTERMEDIATE: 4, ADVANCED: 5}[difficulty]
        while True:
            parent = parent_network(difficulty, rng)
            plan = vlsm.allocate(str(parent), departments(parent, count, rng))
            nets = [net for _, _, net in plan]
            bad, onto = rng.sample(range(count), 2)
            inside = ipaddress.ip_address(int(nets[onto].network_address)
                                          + rng.randrange(nets[onto].num_addresses))
            nets[bad] = vlsm.network_of(inside, nets[bad].prefixlen)
            if nets[bad].subnet_of(parent) and len(self._pairs(nets)) == 1:
                break
        rows = [[name, block(net)] for (name, _, _), net in zip(plan, nets)]
        return question(parent, {"rows": rows})

    @staticmethod
    def _pairs(nets):
        return [(i, j) for i in range(len(nets)) for j in range(i + 1, len(nets)) if nets[i].overlaps(nets[j])]

    def prompt(self, q):
        return f"This plan for {q.params['parent']} has two subnets that overlap. Which two?"

    def context(self, q):
        return {"facts": {"head": ["Segment", "Allocation"], "rows": q.params["rows"]}}

    def fields(self, q):
        names = [r[0] for r in q.params["rows"]]
        return {"answer": choice_field("Overlapping pair", [
            (f"{i}-{j}", f"{names[i]} and {names[j]}")
            for i in range(len(names)) for j in range(i + 1, len(names))])}

    def expected(self, q):
        i, j = self._pairs([ipaddress.ip_network(r[1]) for r in q.params["rows"]])[0]
        return {"answer": f"{i}-{j}"}

    def mistake(self, q, response):
        return "overlap"

    def hint(self, q, mistake):
        return "Write each block's first and last address, then sort by first address and compare neighbours."

    def solution(self, q):
        nets = [ipaddress.ip_network(r[1]) for r in q.params["rows"]]
        return [f"{name}: {net[0]} to {net[-1]}." for (name, _), net in zip(q.params["rows"], nets)] + [
            f"Only one pair shares addresses: {self.answer_text(q)}."]

    def solution_map(self, q):
        blocks = [(name, ipaddress.ip_network(a)) for name, a in q.params["rows"]]
        return [("The plan as given", vlsm.space_map(q.params["parent"], blocks))]


class VlsmRepair(VlsmKind):
    code, label, widget = "vlsm_repair", "Repair the plan", "single"
    reference_label = "One valid fix"

    def generate(self, difficulty, rng):
        while True:
            parent = parent_network(difficulty, rng)
            needs = departments(parent, sized(difficulty, rng), rng, 0.75)
            plan = vlsm.allocate(str(parent), needs)
            rows = [[n, h, block(net)] for n, h, net in plan]
            k = rng.randrange(len(rows))
            net = plan[k][2]
            fault = rng.choice(("boundary", "capacity", "overlap"))
            if fault == "boundary":
                rows[k][2] = f"{net.network_address + net.num_addresses // 2}/{net.prefixlen}"
            elif fault == "capacity" and net.prefixlen < 30:
                rows[k][2] = f"{net.network_address}/{net.prefixlen + 1}"
            elif fault == "overlap":
                other = plan[rng.choice([i for i in range(len(rows)) if i != k])][2]
                rows[k][2] = f"{other.network_address}/{net.prefixlen}"
            else:
                continue
            if not self._report(block(parent), rows)["valid"]:
                return question(parent, {"rows": rows, "broken": k,
                                         "departments": [[n, h] for n, h, _ in rows]})

    @staticmethod
    def _report(parent, rows):
        return vlsm.validate_plan(parent, [{"name": n, "hosts": h, "alloc": a} for n, h, a in rows])

    def _with(self, q, alloc):
        rows = [list(r) for r in q.params["rows"]]
        rows[q.params["broken"]][2] = alloc
        return self._report(q.params["parent"], rows)

    def prompt(self, q):
        name = q.params["rows"][q.params["broken"]][0]
        return (f"The allocation for {name} in this plan for {q.params['parent']} is wrong. Give a new block "
                "for it that works, leaving the others where they are.")

    def context(self, q):
        return {"facts": {"head": ["Segment", "Hosts needed", "Allocation"], "rows": q.params["rows"]}}

    def fields(self, q):
        return {"answer": text_field("New block (address/prefix)")}

    def expected(self, q):
        """The smallest block in the first free aligned position."""
        k = q.params["broken"]
        others = [ipaddress.ip_network(a) for i, (_, _, a) in enumerate(q.params["rows"]) if i != k]
        prefix = vlsm.prefix_for_hosts(q.params["rows"][k][1])
        return {"answer": block(vlsm.next_free(q.params["parent"], others, prefix))}

    def normalise(self, q, name, value):
        return as_block(value)

    def check(self, q, response):
        answer = as_block(response.get("answer", ""))
        return {"answer": bool(answer) and self._with(q, answer)["valid"]}

    def answer_text(self, q):
        return f"one valid fix is {self.expected(q)['answer']}"

    def mistake(self, q, response):
        codes = self._with(q, str(response.get("answer", "")))["rows"][q.params["broken"]]["codes"]
        order = (("overlap", "overlap"), ("boundary", "boundary"), ("capacity", "hosts"), ("format", "format"))
        return next((category for code, category in order if code in codes), "vlsm")

    def hint(self, q, mistake):
        return "Check three things in turn: is it on a boundary, is it big enough, and does it avoid the others?"

    def review_notes(self, q, response):
        report = self._with(q, str(response.get("answer", "")))
        return [f"Your block: {text}" for text in report["rows"][q.params["broken"]]["problems"]]

    def solution(self, q):
        name, hosts, _ = q.params["rows"][q.params["broken"]]
        given = self._report(q.params["parent"], q.params["rows"])
        return [f"Problem found: {text}" for text in given["rows"][q.params["broken"]]["problems"]] + [
            f"{name} needs {hosts} hosts, so /{vlsm.prefix_for_hosts(hosts)}. The first free aligned block is "
            f"{self.expected(q)['answer']}."]

    def solution_map(self, q):
        k = q.params["broken"]
        fixed = [(n, ipaddress.ip_network(a if i != k else self.expected(q)["answer"]))
                 for i, (n, _, a) in enumerate(q.params["rows"])]
        return [("After the fix", vlsm.space_map(q.params["parent"], fixed))]


class VlsmFit(VlsmKind):
    code, label, widget = "vlsm_fit", "Is there enough space?", "choice"

    def generate(self, difficulty, rng):
        parent = parent_network(difficulty, rng)
        count = sized(difficulty, rng) + 1
        if rng.random() < 0.5:
            needs = departments(parent, count, rng)
        else:
            while True:
                prefixes = [rng.randrange(parent.prefixlen + 1, parent.prefixlen + 5) for _ in range(count)]
                total = sum(vlsm.block_size(p) for p in prefixes)
                if parent.num_addresses < total <= parent.num_addresses * 1.5:
                    break
            needs = [[n, rng.randrange(vlsm.capacity(p + 1) + 1, vlsm.capacity(p) + 1)]
                     for n, p in zip(rng.sample(DEPARTMENTS, count), prefixes)]
        return question(parent, {"departments": needs})

    def prompt(self, q):
        return f"Can every segment below get its own subnet inside {q.params['parent']}?"

    def context(self, q):
        return {"facts": {"head": ["Segment", "Hosts needed"], "rows": q.params["departments"]}}

    def fields(self, q):
        return {"answer": choice_field("Your verdict", YES_NO)}

    def expected(self, q):
        hosts = [h for _, h in q.params["departments"]]
        return {"answer": "yes" if vlsm.fits(q.params["parent"], hosts) else "no"}

    def hint(self, q, mistake):
        return "Add up the block sizes each segment needs, not the raw host counts."

    def solution(self, q):
        sizes = [vlsm.block_size(vlsm.prefix_for_hosts(h)) for _, h in q.params["departments"]]
        size = ipaddress.ip_network(q.params["parent"]).num_addresses
        verdict = "they fit" if sum(sizes) <= size else "they cannot all fit"
        return [
            "Block sizes needed: " + " + ".join(str(s) for s in sorted(sizes, reverse=True))
            + f" = {sum(sizes)} addresses.",
            f"{q.params['parent']} holds {size}, so {verdict}.",
        ]


KINDS = (VlsmPrefix(), VlsmNext(), VlsmPlan(), VlsmMinimise(), VlsmOverlap(), VlsmRepair(), VlsmFit())
