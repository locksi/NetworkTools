"""Single-step subnet exercises used by lessons, puzzles and challenges."""

from .. import subnet_engine as engine
from ..question_generator import ADVANCED, BEGINNER, INTERMEDIATE, PREFIXES, _random_ip
from .base import Kind, as_int, as_ip, as_prefix, choice_field, text_field


def host_ip(rng, difficulty, prefix):
    """A random address that is a usable host (never the answer to a boundary question)."""
    while True:
        ip = _random_ip(rng, difficulty)
        if engine.calculate(ip, prefix).role_of(ip) == "usable host address":
            return ip


def block(ip, prefix):
    info = engine.calculate(ip, prefix)
    return info.network, info.last_address


class BorrowedBits(Kind):
    code, label, topic = "borrowed", "Borrowed bits and subnet count", "cidr"

    def generate(self, difficulty, rng):
        parents = {BEGINNER: (24,), INTERMEDIATE: (16, 24), ADVANCED: (8, 12, 16, 20)}[difficulty]
        parent = rng.choice(parents)
        longest = {BEGINNER: 28, INTERMEDIATE: 30, ADVANCED: parent + 12}[difficulty]
        child = rng.randint(parent + 1, min(longest, 30))
        ip = host_ip(rng, difficulty, child)
        return {"ip": ip, "prefix": child, "params": {"parent": parent}}

    def prompt(self, q):
        return f"A /{q.params['parent']} network is divided into /{q.prefix} subnets."

    def fields(self, q):
        return {"bits": text_field("Bits borrowed from the host part", inputmode="numeric"),
                "count": text_field("Number of subnets created", inputmode="numeric")}

    def expected(self, q):
        bits = q.prefix - q.params["parent"]
        return {"bits": str(bits), "count": str(2 ** bits)}

    def normalise(self, q, name, value):
        return as_int(value)

    def hint(self, q, mistake):
        return "Borrowed bits are the difference between the two prefixes. Each borrowed bit doubles the count."

    def solution(self, q):
        parent = q.params["parent"]
        bits = q.prefix - parent
        return [
            f"Borrowed bits = {q.prefix} − {parent} = {bits}.",
            f"Each borrowed bit doubles the number of subnets: 2^{bits} = {2 ** bits}.",
        ]


class HostRange(Kind):
    code, label, topic = "host_range", "First and last usable host", "hosts"
    mistake_category = "host_range_mixup"

    def generate(self, difficulty, rng):
        # A /30 has only two hosts, so any host address shown would be one of the answers.
        prefix = rng.choice([p for p in PREFIXES[difficulty] if p != 30])
        while True:  # the address shown must not be one of the two answers
            ip = host_ip(rng, difficulty, prefix)
            info = engine.calculate(ip, prefix)
            if ip not in (info.first_usable, info.last_usable):
                return {"ip": ip, "prefix": prefix, "params": {}}

    def prompt(self, q):
        return f"What is the usable host range of the subnet containing {q.ip}/{q.prefix}?"

    def fields(self, q):
        return {"first": text_field("First usable host", inputmode="decimal"),
                "last": text_field("Last usable host", inputmode="decimal")}

    def expected(self, q):
        info = engine.calculate(q.ip, q.prefix)
        return {"first": info.first_usable, "last": info.last_usable}

    def normalise(self, q, name, value):
        return as_ip(value)

    def hint(self, q, mistake):
        return (
            "Find the two ends of the block first. The network and broadcast addresses cannot be "
            "given to hosts, so step one inward from each."
        )

    def solution(self, q):
        info = engine.calculate(q.ip, q.prefix)
        return engine.block_method_steps(q.ip, q.prefix) + [
            f"First usable = network + 1 = {info.first_usable}; last usable = broadcast − 1 = {info.last_usable}."
        ]


class SpecialPrefix(Kind):
    """/31 and /32 behave differently from ordinary subnets."""

    code, label, topic = "special", "/31 and /32 behaviour", "hosts"
    mistake_category = "hosts"

    def generate(self, difficulty, rng):
        variant = rng.choice(("has_broadcast", "partner", "usable"))
        prefix = 31 if variant == "partner" else rng.choice((30, 31, 32))
        ip = f"10.{rng.randint(0, 255)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}"
        return {"ip": ip, "prefix": prefix, "params": {"variant": variant}}

    def prompt(self, q):
        variant = q.params["variant"]
        if variant == "partner":
            return f"{q.ip}/31 is one end of a point-to-point link. What is the address of the other end?"
        if variant == "has_broadcast":
            return f"Does the subnet {q.ip}/{q.prefix} have a broadcast address?"
        return f"How many addresses can be assigned to interfaces in {q.ip}/{q.prefix}?"

    def fields(self, q):
        variant = q.params["variant"]
        if variant == "has_broadcast":
            return {"answer": choice_field("Broadcast address?", [("yes", "Yes"), ("no", "No")])}
        label = "Other address" if variant == "partner" else "Assignable addresses"
        return {"answer": text_field(label)}

    def expected(self, q):
        variant = q.params["variant"]
        info = engine.calculate(q.ip, q.prefix)
        if variant == "has_broadcast":
            return {"answer": "yes" if info.broadcast else "no"}
        if variant == "usable":
            return {"answer": str(info.usable_hosts)}
        return {"answer": info.last_usable if info.ip == info.first_usable else info.first_usable}

    def normalise(self, q, name, value):
        return {"partner": as_ip, "usable": as_int}.get(q.params["variant"], str)(value)

    def hint(self, q, mistake):
        return "Ordinary subnets reserve two addresses. Ask whether there is room to do that with this few host bits."

    def solution(self, q):
        info = engine.calculate(q.ip, q.prefix)
        steps = [f"/{q.prefix} leaves {32 - q.prefix} host bit(s): {info.total_addresses} address(es)."]
        if info.note:
            steps.append(info.note)
        else:
            steps.append("A /30 is ordinary: one network, two hosts and one broadcast address.")
        steps.append(f"Assignable: {info.first_usable} to {info.last_usable}.")
        return steps


class InterestingOctet(Kind):
    code, label, topic = "interesting", "Interesting octet and block size", "cidr"
    mistake_category = "block_size"

    def generate(self, difficulty, rng):
        pool = [p for p in PREFIXES[difficulty] if p % 8]
        if difficulty == BEGINNER:
            pool += [17, 18, 19]
        prefix = rng.choice(pool)
        return {"ip": host_ip(rng, difficulty, prefix), "prefix": prefix, "params": {}}

    def prompt(self, q):
        return f"For {q.ip}/{q.prefix}: which octet is the interesting one, and what is the block size there?"

    def fields(self, q):
        return {
            "octet": choice_field("Interesting octet", [(str(i), engine.ORDINALS[i - 1]) for i in range(1, 5)]),
            "size": text_field("Block size", inputmode="numeric"),
        }

    def expected(self, q):
        return {"octet": str(engine.interesting_octet(q.prefix) + 1), "size": str(engine.block_size(q.prefix))}

    def normalise(self, q, name, value):
        return as_int(value)

    def hint(self, q, mistake):
        return "The interesting octet is where the mask is neither 255 nor 0. Block size = 256 − that mask value."

    def solution(self, q):
        index = engine.interesting_octet(q.prefix)
        mask = engine.subnet_mask(q.prefix)
        value = int(mask.split(".")[index])
        return [
            f"/{q.prefix} is {mask}.",
            f"The {engine.ORDINALS[index]} octet of the mask is {value}: that is the interesting octet.",
            f"Block size = 256 − {value} = {engine.block_size(q.prefix)}.",
        ]


class NextSubnet(Kind):
    code, label, topic = "next_subnet", "Next subnet boundary", "boundaries"
    mistake_category = "boundary"

    def generate(self, difficulty, rng):
        prefix = rng.choice(PREFIXES[difficulty])
        return {"ip": host_ip(rng, difficulty, prefix), "prefix": prefix, "params": {}}

    def prompt(self, q):
        return f"What is the network address of the subnet that comes right after the one containing {q.ip}/{q.prefix}?"

    def fields(self, q):
        return {"answer": text_field("Next network address", inputmode="decimal")}

    def expected(self, q):
        info = engine.calculate(q.ip, q.prefix)
        return {"answer": engine.int_to_ip((engine.parse_ipv4(info.network) + info.total_addresses) % (1 << 32))}

    def normalise(self, q, name, value):
        return as_ip(value)

    def hint(self, q, mistake):
        return "Find where this block starts, then add one block size in the interesting octet (carry if you pass 255)."

    def solution(self, q):
        info = engine.calculate(q.ip, q.prefix)
        return [
            f"This block starts at {info.network} and holds {info.total_addresses} addresses.",
            f"It ends at {info.last_address}; one address later is {self.expected(q)['answer']}.",
        ]


class ValidHost(Kind):
    code, label, topic, widget = "valid_host", "Validate a host address", "boundaries", "choice"
    mistake_category = "network_broadcast_mixup"
    CHOICES = [("usable host address", "A usable host"), ("network address", "The network address"),
               ("broadcast address", "The broadcast address")]

    def generate(self, difficulty, rng):
        prefix = rng.choice(PREFIXES[difficulty])
        info = engine.calculate(host_ip(rng, difficulty, prefix), prefix)
        role = rng.choice(self.CHOICES)[0]
        if role == "network address":
            ip = info.network
        elif role == "broadcast address":
            ip = info.broadcast
        else:  # favour the edges, where mistakes happen
            ip = rng.choice((info.first_usable, info.last_usable, info.ip))
        return {"ip": ip, "prefix": prefix, "params": {}}

    def prompt(self, q):
        return f"With a /{q.prefix} mask, what is the address {q.ip}?"

    def fields(self, q):
        return {"answer": choice_field("It is", self.CHOICES)}

    def expected(self, q):
        return {"answer": engine.calculate(q.ip, q.prefix).role_of(q.ip)}

    def normalise(self, q, name, value):
        return str(value)

    def hint(self, q, mistake):
        return "Work out the block that contains the address, then see whether it sits at either end."

    def solution(self, q):
        return engine.block_method_steps(q.ip, q.prefix) + [f"So {q.ip} is: {self.expected(q)['answer']}."]


class CommonPrefix(Kind):
    code, label, topic = "common_prefix", "Choose the right mask", "boundaries"
    mistake_category = "cidr"

    def generate(self, difficulty, rng):
        target = rng.choice({BEGINNER: (24, 25, 26), INTERMEDIATE: (26, 27, 28, 29),
                             ADVANCED: (18, 19, 20, 21, 22, 23)}[difficulty])
        first = host_ip(rng, difficulty, target)
        info = engine.calculate(first, target)
        start, half = engine.parse_ipv4(info.network), info.total_addresses // 2
        # Put the second address in the other half so that exactly /target is needed.
        low_side = engine.parse_ipv4(first) - start < half
        offset = rng.randint(half, 2 * half - 2) if low_side else rng.randint(1, half - 1)
        return {"ip": first, "prefix": target, "params": {"other": engine.int_to_ip(start + offset)}}

    def prompt(self, q):
        return (f"What is the longest prefix (smallest subnet) that puts {q.ip} and {q.params['other']} "
                "in the same subnet?")

    def fields(self, q):
        return {"answer": text_field("Prefix, e.g. /20")}

    def expected(self, q):
        difference = engine.parse_ipv4(q.ip) ^ engine.parse_ipv4(q.params["other"])
        return {"answer": f"/{32 - difference.bit_length()}"}

    def normalise(self, q, name, value):
        return as_prefix(value)

    def hint(self, q, mistake):
        return "Compare the two addresses in binary. The network part can only include the bits they share."

    def solution(self, q):
        other = q.params["other"]
        return [
            f"In binary: {engine.ip_to_binary(q.ip)}",
            f"and:       {engine.ip_to_binary(other)}",
            f"They agree on the first {self.expected(q)['answer'][1:]} bits and differ at the next one, "
            f"so {self.expected(q)['answer']} is the longest prefix containing both.",
        ]


class SameNetwork(Kind):
    code, label, topic, widget = "same_network", "Same or different network", "boundaries", "choice"
    mistake_category = "boundary"

    def generate(self, difficulty, rng):
        prefix = rng.choice(PREFIXES[difficulty])
        first = host_ip(rng, difficulty, prefix)
        info = engine.calculate(first, prefix)
        start, size = engine.parse_ipv4(info.network), info.total_addresses
        if rng.random() < 0.5:
            other = start + rng.randint(1, size - 2)
        else:  # a neighbouring block, so the two addresses look alike
            step = size if start + 2 * size < (1 << 32) else -size
            if start >= size and rng.random() < 0.5:
                step = -size
            other = start + step + rng.randint(1, size - 2)
        other = engine.int_to_ip(other)
        if other == first:
            other = info.first_usable if first != info.first_usable else info.last_usable
        return {"ip": first, "prefix": prefix, "params": {"other": other}}

    def prompt(self, q):
        return f"Are {q.ip} and {q.params['other']} in the same /{q.prefix} network?"

    def fields(self, q):
        return {"answer": choice_field("Verdict", [("same", "Same network"), ("different", "Different networks")])}

    def expected(self, q):
        same = engine.same_network(q.ip, q.params["other"], q.prefix)
        return {"answer": "same" if same else "different"}

    def hint(self, q, mistake):
        return "Find the network address of each one separately, then compare the two."

    def solution(self, q):
        other = q.params["other"]
        a, b = block(q.ip, q.prefix), block(other, q.prefix)
        verdict = ("Both fall in one block, so they are on the same network."
                   if a == b else "The blocks differ, so they are on different networks and need a router to talk.")
        return [
            f"{q.ip} lies in {a[0]} – {a[1]}.",
            f"{other} lies in {b[0]} – {b[1]}.",
            verdict,
        ]

    def diagrams(self, q):
        other = q.params["other"]
        pairs = [(q.ip, q.prefix)]
        if not engine.same_network(q.ip, other, q.prefix):
            pairs.append((other, q.prefix))
        return pairs


class RangePick(Kind):
    code, label, topic, widget = "range_pick", "Subnet boundary challenge", "boundaries", "ranges"
    mistake_category = "boundary"

    def generate(self, difficulty, rng):
        prefix = rng.choice(PREFIXES[difficulty])
        ip = host_ip(rng, difficulty, prefix)
        info = engine.calculate(ip, prefix)
        start, size = engine.parse_ipv4(info.network), info.total_addresses
        value = engine.parse_ipv4(ip)

        def span(first, length):
            return [engine.int_to_ip(first), engine.int_to_ip(first + length - 1)]

        # Wrong answers that also contain the address: misaligned, or the wrong block size.
        shift = rng.randint(1, size - 1)
        misaligned = start + shift if start + shift <= value else start + shift - size
        double = engine.parse_ipv4(engine.calculate(ip, prefix - 1).network)
        neighbour = start + size if start + 2 * size <= (1 << 32) else start - size
        options = [span(start, size), span(misaligned, size), span(neighbour, size), span(double, 2 * size),
                   span(value - value % (size // 2), size // 2)]
        wanted = {BEGINNER: 3, INTERMEDIATE: 4, ADVANCED: 5}[difficulty]
        unique = []
        for option in options:
            if option not in unique:
                unique.append(option)
        options = unique[:wanted]
        rng.shuffle(options)
        return {"ip": ip, "prefix": prefix, "params": {"options": options}}

    def prompt(self, q):
        return f"Which range is the /{q.prefix} subnet that contains {q.ip}?"

    def fields(self, q):
        return {"answer": choice_field(
            "Ranges", [(str(i), f"{a} – {b}") for i, (a, b) in enumerate(q.params["options"])])}

    def expected(self, q):
        return {"answer": str(q.params["options"].index(list(block(q.ip, q.prefix))))}

    def context(self, q):
        """Draw every option on one shared scale."""
        spans = [(engine.parse_ipv4(a), engine.parse_ipv4(b)) for a, b in q.params["options"]]
        low = min(a for a, _ in spans)
        width = max(b for _, b in spans) - low + 1
        bars = [{"left": round(100 * (a - low) / width, 2), "width": round(100 * (b - a + 1) / width, 2)}
                for a, b in spans]
        return {"bars": bars}

    def hint(self, q, mistake):
        return (
            "A real subnet starts at a multiple of its block size and is exactly one block long. "
            "Containing the address is not enough."
        )

    def solution(self, q):
        first, last = block(q.ip, q.prefix)
        return engine.block_method_steps(q.ip, q.prefix) + [f"The block is {first} – {last}."]


KINDS = (BorrowedBits(), HostRange(), SpecialPrefix(), InterestingOctet(), NextSubnet(), ValidHost(),
         CommonPrefix(), SameNetwork(), RangePick())
