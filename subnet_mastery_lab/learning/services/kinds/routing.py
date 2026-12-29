"""Route summarisation question types."""

import ipaddress

from .. import route_summarizer as routes
from ..question_generator import ADVANCED, BEGINNER, INTERMEDIATE
from .base import Kind, as_int, choice_field, text_field
from .vlsm import as_block, block

YES_NO = [("yes", "Yes, one exact prefix"), ("no", "No, not exactly")]


def supernet(difficulty, rng):
    """A block to carve up, and the prefix length of its smallest pieces."""
    child = {BEGINNER: 24, INTERMEDIATE: rng.choice((24, 25, 26, 27)),
             ADVANCED: rng.choice((18, 19, 20, 21, 22, 23, 28, 29, 30))}[difficulty]
    levels = {BEGINNER: 1, INTERMEDIATE: rng.choice((1, 2)), ADVANCED: rng.choice((2, 3))}[difficulty]
    address = int(ipaddress.ip_address(f"10.{rng.randrange(1, 250)}.{rng.randrange(256)}.{rng.randrange(256)}")) \
        if rng.random() < 0.5 else int(ipaddress.ip_address(
            f"192.168.{rng.randrange(256)}.{rng.randrange(256)}"))
    return ipaddress.ip_network((address, child - levels), strict=False), child


def pieces(whole, child, difficulty, rng):
    """Split a block completely; above beginner the pieces may differ in size."""
    parts = list(whole.subnets(new_prefix=child))
    if difficulty != BEGINNER and len(parts) > 2:
        collapsed = rng.choice((0, 2))
        parts[collapsed:collapsed + 2] = [parts[collapsed].supernet()]
    return parts


def facts(items):
    return {"head": ["Networks"], "rows": [[i] for i in items]}


class SummaryKind(Kind):
    topic = "summary"
    mistake_category = "summary"

    def _draft(self, items, **params):
        first = ipaddress.ip_network(items[0])
        return {"ip": str(first.network_address), "prefix": first.prefixlen,
                "params": {"networks": items, **params}}

    def context(self, q):
        return {"facts": facts(q.params["networks"])}

    def diagrams(self, q):
        return []

    def solution(self, q):
        return routes.explain(q.params["networks"])

    def solution_bits(self, q):
        return routes.bit_rows(q.params["networks"])

    def hint(self, q, mistake):
        return "Write the octet where the networks differ in binary and count the leading bits they share."


class SumExact(SummaryKind):
    code, label, widget = "sum_exact", "Summarise the routes", "single"

    def generate(self, difficulty, rng):
        whole, child = supernet(difficulty, rng)
        return self._draft([block(n) for n in pieces(whole, child, difficulty, rng)])

    def prompt(self, q):
        return "Give the single prefix that summarises exactly these networks."

    def fields(self, q):
        return {"answer": text_field("Summary (address/prefix)")}

    def expected(self, q):
        return {"answer": block(routes.exact_summary(q.params["networks"]))}

    def normalise(self, q, name, value):
        return as_block(value)


def near_miss(difficulty, rng):
    """Networks that look summarisable: not aligned, gapped, or incomplete."""
    while True:
        whole, child = supernet(difficulty, rng)
        step = 2 ** (32 - child)
        base = int(whole.network_address)
        shape = rng.choice(("unaligned", "gap", "missing"))
        offsets = {"unaligned": (1, 2), "gap": (0, 2), "missing": (0, 1, 2)}[shape]
        items = [block(ipaddress.ip_network((base + o * step, child))) for o in offsets]
        if routes.exact_summary(items) is None:
            return items


class SumPossible(SummaryKind):
    code, label, widget = "sum_possible", "Can it be summarised exactly?", "choice"

    def generate(self, difficulty, rng):
        if rng.random() < 0.5:
            whole, child = supernet(difficulty, rng)
            return self._draft([block(n) for n in pieces(whole, child, difficulty, rng)])
        return self._draft(near_miss(difficulty, rng))

    def prompt(self, q):
        return "Can one prefix cover exactly these networks, with no extra addresses?"

    def fields(self, q):
        return {"answer": choice_field("Exact summary possible?", YES_NO)}

    def expected(self, q):
        return {"answer": "yes" if routes.exact_summary(q.params["networks"]) else "no"}


class SumCover(SummaryKind):
    code, label, widget = "sum_cover", "Covering prefix and overreach", "fields"

    def generate(self, difficulty, rng):
        return self._draft(near_miss(difficulty, rng))

    def prompt(self, q):
        return ("These networks have no exact summary. Give the smallest single prefix that covers them all, "
                "and how many unlisted addresses it would also include.")

    def fields(self, q):
        return {"cover": text_field("Covering prefix (address/prefix)"),
                "extra": text_field("Unlisted addresses included", inputmode="numeric")}

    def expected(self, q):
        return {"cover": block(routes.covering_prefix(q.params["networks"])),
                "extra": str(routes.extra_addresses(q.params["networks"]))}

    def normalise(self, q, name, value):
        return as_block(value) if name == "cover" else as_int(value)


class SumBits(SummaryKind):
    code, label, widget = "sum_bits", "Count the shared bits", "single"

    def generate(self, difficulty, rng):
        whole, child = supernet(difficulty, rng)
        parts = list(whole.subnets(new_prefix=child))
        return self._draft([block(parts[0]), block(parts[-1])])

    def prompt(self, q):
        return "How many leading bits do these two network addresses have in common?"

    def fields(self, q):
        return {"answer": text_field("Number of bits", inputmode="numeric")}

    def expected(self, q):
        return {"answer": str(routes.covering_prefix(q.params["networks"]).prefixlen)}

    def normalise(self, q, name, value):
        return as_int(str(value).strip().lstrip("/"))


KINDS = (SumExact(), SumPossible(), SumCover(), SumBits())
