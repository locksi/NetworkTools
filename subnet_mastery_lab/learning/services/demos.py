"""Step-by-step visual demonstrations for Module 6 and the design lab."""

from . import route_summarizer as routes
from . import vlsm_engine as vlsm

EXAMPLE_PARENT = "192.168.50.0/24"
EXAMPLE_DEPARTMENTS = (("Administration", 60), ("Finance", 30), ("IT", 14), ("Guest Wi-Fi", 6))
EXAMPLE_ROUTES = ("192.168.8.0/24", "192.168.9.0/24", "192.168.10.0/24", "192.168.11.0/24")


def plan_panels(parent=EXAMPLE_PARENT, departments=EXAMPLE_DEPARTMENTS):
    """Largest-first allocation, one segment per panel."""
    plan = sorted(vlsm.allocate(parent, departments), key=lambda row: int(row[2].network_address))
    panels = [{"title": "Start with an empty parent network", "text": f"{parent} is entirely free.",
               "map": vlsm.space_map(parent, [])}]
    placed = []
    for name, hosts, network in plan:
        placed.append((name, network))
        panels.append({
            "title": f"Place {name}: {hosts} hosts",
            "text": f"{hosts} + 2 rounds up to {network.num_addresses} addresses, a /{network.prefixlen}. "
                    f"It takes {network.network_address} to {network.broadcast_address} "
                    f"({network.num_addresses - 2} usable).",
            "map": vlsm.space_map(parent, placed),
        })
    free = vlsm.free_blocks(parent, [n for _, n in placed])
    panels[-1]["text"] += " Left free: " + (", ".join(str(f) for f in free) or "nothing") + "."
    return panels


def summary_panels():
    """Shorten the prefix one bit at a time and watch what it takes in."""
    panels = []
    for count, prefix in ((1, 24), (2, 23), (4, 22)):
        items = list(EXAMPLE_ROUTES[:count])
        cover = routes.covering_prefix(items)
        panels.append({
            "title": f"/{prefix} covers {count} of the networks",
            "text": f"{cover} holds exactly {', '.join(items)}. The shared leading bits are listed below.",
            "bits": routes.bit_rows(items),
        })
    items = list(EXAMPLE_ROUTES[1:3])
    panels.append({
        "title": "Adjacent is not enough",
        "text": f"{items[0]} and {items[1]} are neighbours, but the smallest prefix holding both is "
                f"{routes.covering_prefix(items)}, which adds {routes.extra_addresses(items)} unlisted addresses.",
        "bits": routes.bit_rows(items),
    })
    return panels


def panels(kind):
    return plan_panels() if kind == "plan" else summary_panels()
