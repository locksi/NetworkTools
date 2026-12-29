"""Prompts and checklists for written explanations.

The app cannot read free text for meaning, so it never grades it: the learner
compares their writing with a checklist and a worked answer.
"""

import random

from . import route_summarizer as routes
from . import subnet_engine as engine
from . import vlsm_engine as vlsm

PROMPTS = {
    "network": ("Network address", ("Subnet mask", "Relevant octet", "Block size", "Correct boundary",
                                    "Network-address calculation")),
    "broadcast": ("Broadcast address", ("Subnet mask", "Relevant octet", "Block size", "Next boundary",
                                        "One address before the next block")),
    "vlsm": ("VLSM allocation order", ("Size each segment as hosts + 2", "Round up to a power of two",
                                       "Place the largest first", "Blocks start on their own boundary",
                                       "Check for overlap and leftover space")),
    "summary": ("Route summarisation", ("Shared leading bits", "Alignment", "Contiguity",
                                        "Extra addresses in a covering prefix")),
}


def _values(seed):
    rng = random.Random(seed)
    prefix = rng.choice((26, 27, 28, 29, 20, 21, 22))
    ip = f"192.168.{rng.randrange(1, 250)}.{rng.randrange(1, 254)}"
    return rng, ip, prefix, engine.calculate(ip, prefix)


def _route_pair(rng):
    start = rng.randrange(2, 250)
    return [f"192.168.{start}.0/24", f"192.168.{start + 1}.0/24"]


def _departments(rng):
    return rng.sample((("Administration", 60), ("Finance", 30), ("IT", 14), ("Guest Wi-Fi", 6)), 4)


def question(kind, seed):
    rng, ip, prefix, info = _values(seed)
    if kind == "network":
        return f"Explain why {ip}/{prefix} belongs to the network {info.network}."
    if kind == "broadcast":
        return f"Explain why the broadcast address for {ip}/{prefix} is {info.broadcast}."
    if kind == "vlsm":
        wanted = ", ".join(f"{n} {h} hosts" for n, h in _departments(rng))
        return f"In what order would you allocate these inside 192.168.50.0/24, and why? {wanted}."
    a, b = _route_pair(rng)
    return f"Can {a} and {b} be summarised exactly by one prefix? Explain how you know."


def worked(kind, seed):
    rng, ip, prefix, _ = _values(seed)
    if kind in ("network", "broadcast"):
        return engine.block_method_steps(ip, prefix)
    if kind == "vlsm":
        plan = vlsm.allocate("192.168.50.0/24", _departments(rng))
        return ["Largest first, so each block falls on its own boundary with no gaps:"] + [
            f"{name}: {hosts} hosts, /{net.prefixlen}, starting at {net.network_address}."
            for name, hosts, net in sorted(plan, key=lambda r: int(r[2].network_address))]
    return routes.explain(_route_pair(rng))
