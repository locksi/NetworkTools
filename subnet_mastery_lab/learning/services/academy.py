"""Learning tracks and what this app actually covers of each.

The area list is our own summary of common Network+ and CCNA subject matter, not
either vendor's blueprint. Nothing here claims certification coverage.
"""

from simulator.services import labs
from simulator.services.catalogue import ALL_LABS
from simulator.services.switch_labs import SWITCH_LABS

AVAILABLE, PARTIAL, PLANNED = "available", "partial", "planned"
STATUS_TEXT = {AVAILABLE: "Available", PARTIAL: "Partly covered", PLANNED: "Not yet implemented"}
BOTH, NETWORK_PLUS, CCNA = ("network_plus", "ccna"), ("network_plus",), ("ccna",)

# (title, tracks, status, what exists, lab slugs)
AREAS = (
    ("Binary, IPv4 addressing and subnetting", BOTH, AVAILABLE, "Lessons, practice, puzzles and reviews.", ()),
    ("VLSM and route summarisation", BOTH, AVAILABLE, "Module 6, the Design Lab and graded exercises.", ()),
    ("Ethernet switching and MAC learning", BOTH, AVAILABLE, "Modules 1–5, the simulator and labs.",
     ("switching",)),
    ("ARP, ICMP and how packets move", BOTH, PARTIAL, "Simulator and labs.", ("direct", "arp", "subnets")),
    ("IPv4 routing: connected, static and default routes", BOTH, PARTIAL, "Simulator and labs.",
     ("routing", "static")),
    ("Troubleshooting IPv4 connectivity", BOTH, PARTIAL, "Graded questions and fault-finding labs.",
     ("gateway", "mask")),
    ("OSI and TCP/IP models, cabling and hardware", NETWORK_PLUS, PLANNED, "", ()),
    ("VLANs, trunks and inter-VLAN routing", BOTH, AVAILABLE, "Modules 6–14, the simulator and labs.", ()),
    ("Spanning tree and EtherChannel", CCNA, PARTIAL,
     "Modules 15–17: classic 802.1D as one common tree. No Rapid or per-VLAN STP, no EtherChannel.", ()),
    ("OSPF and dynamic routing", BOTH, PLANNED, "", ()),
    ("IPv6", BOTH, PLANNED, "", ()),
    ("DHCP, DNS and NAT", BOTH, PLANNED, "", ()),
    ("Access control lists and network security", BOTH, PLANNED, "", ()),
    ("Wireless networking", BOTH, PLANNED, "", ()),
    ("Network operations, monitoring and automation", BOTH, PLANNED, "", ()),
    ("Cisco-style command line", CCNA, PLANNED, "", ()),
)

# The order in which labs are suggested. Network+ brings fault-finding forward,
# CCNA brings routing forward.
LAB_ORDER = {
    "network_plus": ("direct", "switching", "arp", "subnets", "gateway", "mask", "routing", "static"),
    "ccna": ("direct", "switching", "arp", "subnets", "routing", "static", "gateway", "mask"),
    "combined": tuple(labs.LABS),
}


def areas(track):
    rows = []
    for title, tracks, status, note, slugs in AREAS:
        if track in ("network_plus", "ccna") and track not in tracks:
            continue
        rows.append({"title": title, "status": status, "label": STATUS_TEXT[status], "note": note,
                     "tracks": " · ".join({"network_plus": "Network+", "ccna": "CCNA"}[t] for t in tracks),
                     "labs": [labs.LABS[s] for s in slugs]})
    return rows


def next_lab(learner):
    """The first lab not yet passed, in the order for the chosen track."""
    order = LAB_ORDER.get(learner.track)
    if not order:
        return None
    passed = set(learner.lab_attempts.exclude(completed_at=None).values_list("slug", flat=True))
    return next((labs.LABS[s] for s in order if s not in passed), None)


def lab_record(learner):
    attempts = list(learner.lab_attempts.prefetch_related("submissions"))
    done = [a for a in attempts if a.completed_at]
    return {
        "attempts": [{"attempt": a, "title": ALL_LABS[a.slug].title, "checks": len(a.submissions.all()),
                      "failed": sum(not s.passed for s in a.submissions.all())}
                     for a in attempts if a.slug in ALL_LABS],
        "independent": sum(a.success == "independent" for a in done),
        "assisted": sum(a.success == "assisted" for a in done),
        "passed": len({a.slug for a in done if a.slug in labs.LABS}),
        "total": len(labs.LABS),
        "switching_passed": len({a.slug for a in done if a.slug in SWITCH_LABS}),
        "switching_total": len(SWITCH_LABS),
    }
