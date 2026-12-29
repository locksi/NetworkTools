"""Variable-length subnet planning: allocation and validation.

Pure Python on top of the standard library's ``ipaddress``; no Django. LAN
segments reserve a network and a broadcast address, so the longest LAN prefix
is /30. /31 (point-to-point) and /32 (host route) are handled elsewhere.
"""

import ipaddress
import re

MAX_LAN_PREFIX = 30
MAX_SEGMENTS = 12


class PlanError(ValueError):
    """A parent network or requirement that cannot be planned with."""


def parse_block(text):
    """(IPv4Address, prefix) from "a.b.c.d/p", host bits allowed; None if unreadable."""
    match = re.fullmatch(r"\s*([0-9.]+)\s*/\s*(\d{1,2})\s*", str(text))
    if not match or int(match[2]) > 32:
        return None
    try:
        return ipaddress.IPv4Address(match[1]), int(match[2])
    except ipaddress.AddressValueError:
        return None


def network_of(address, prefix):
    return ipaddress.ip_network((int(address), prefix), strict=False)


def parse_parent(text):
    block = parse_block(text)
    if block is None:
        raise PlanError("Write the parent network as address/prefix, such as 192.168.50.0/24.")
    address, prefix = block
    network = network_of(address, prefix)
    if network.network_address != address:
        raise PlanError(f"{address}/{prefix} has host bits set. The /{prefix} network is {network}.")
    if not 8 <= prefix <= MAX_LAN_PREFIX:
        raise PlanError("Use a parent network between /8 and /30.")
    return network


def parse_hosts(value):
    text = str(value).strip()
    if not (text.isascii() and text.isdigit()) or not 1 <= int(text) <= 2 ** 24 - 2:
        raise PlanError("A host requirement must be a whole number of at least 1.")
    return int(text)


def capacity(prefix):
    """Usable hosts of a LAN segment."""
    if not 0 <= prefix <= MAX_LAN_PREFIX:
        raise PlanError("LAN segments use /30 or shorter.")
    return 2 ** (32 - prefix) - 2


def prefix_for_hosts(hosts):
    """The longest LAN prefix (smallest block) with room for ``hosts``."""
    hosts = parse_hosts(hosts)
    return min(MAX_LAN_PREFIX, 32 - (hosts + 1).bit_length())


def block_size(prefix):
    return 2 ** (32 - prefix)


def minimum_total(hosts_list):
    """Addresses needed when every segment gets its smallest block."""
    return sum(block_size(prefix_for_hosts(h)) for h in hosts_list)


def fits(parent, hosts_list):
    """Exact test: power-of-two blocks placed largest first leave no alignment gaps."""
    return minimum_total(hosts_list) <= parse_parent(str(parent)).num_addresses


def allocate(parent, requirements):
    """One valid minimal plan, largest first, as [(name, hosts, network)] in input order."""
    parent = parse_parent(str(parent))
    order = sorted(range(len(requirements)), key=lambda i: (prefix_for_hosts(requirements[i][1]), i))
    cursor = int(parent.network_address)
    placed = {}
    for i in order:
        name, hosts = requirements[i]
        network = ipaddress.ip_network((cursor, prefix_for_hosts(hosts)), strict=False) \
            if cursor <= int(parent.broadcast_address) else None
        if network is None or not network.subnet_of(parent):
            raise PlanError(f"{parent} does not have room for every segment.")
        placed[i] = (name, parse_hosts(hosts), network)
        cursor += network.num_addresses
    return [placed[i] for i in range(len(requirements))]


def next_free(parent, used, prefix):
    """The first correctly aligned /prefix block inside parent that overlaps nothing."""
    parent = ipaddress.ip_network(parent)
    step = block_size(prefix)
    start = int(parent.network_address)
    while start + step - 1 <= int(parent.broadcast_address):
        candidate = ipaddress.ip_network((start, prefix))
        if not any(candidate.overlaps(u) for u in used):
            return candidate
        start += step
    return None


def free_blocks(parent, used):
    """The unallocated space of ``parent`` as the fewest CIDR blocks."""
    parent = ipaddress.ip_network(parent)
    spans = sorted(
        (max(int(u.network_address), int(parent.network_address)),
         min(int(u.broadcast_address), int(parent.broadcast_address)))
        for u in used if u.overlaps(parent)
    )
    free, cursor = [], int(parent.network_address)
    for first, last in spans + [(int(parent.broadcast_address) + 1, None)]:
        if first > cursor:
            free.extend(ipaddress.summarize_address_range(
                ipaddress.IPv4Address(cursor), ipaddress.IPv4Address(first - 1)))
        if last is not None:
            cursor = max(cursor, last + 1)
    return free


def validate_plan(parent, segments):
    """Check a plan in any order.

    ``segments`` is a list of {"name", "hosts", "alloc": "a.b.c.d/p"}. Returns a
    report with per-segment problems in plain words.
    """
    parent = parse_parent(str(parent))
    rows, placed = [], []
    for segment in segments:
        row = {"name": segment["name"], "hosts": parse_hosts(segment["hosts"]),
               "alloc": str(segment.get("alloc", "")).strip(), "network": None, "problems": [], "codes": []}
        rows.append(row)

        def problem(code, text):
            row["codes"].append(code)
            row["problems"].append(text)

        if not row["alloc"]:
            problem("missing", "No address block has been assigned yet.")
            continue
        block = parse_block(row["alloc"])
        if block is None:
            problem("format", "Write the block as address/prefix, such as 192.168.50.0/26.")
            continue
        address, prefix = block
        network = network_of(address, prefix)
        if network.network_address != address:
            problem("boundary", f"{address} is not a /{prefix} boundary: blocks of {block_size(prefix)} "
                                f"would start this one at {network.network_address}.")
        if prefix > MAX_LAN_PREFIX:
            problem("lan_prefix", f"/{prefix} is not an ordinary LAN subnet. /31 is for point-to-point links "
                                  "and /32 for a single host route.")
        elif capacity(prefix) < row["hosts"]:
            problem("capacity", f"/{prefix} has {capacity(prefix)} usable hosts but {row['hosts']} are needed "
                                f"(/{prefix_for_hosts(row['hosts'])} or shorter).")
        if not network.subnet_of(parent):
            problem("outside", f"{network} is not inside the parent {parent}.")
        row["network"] = network
        placed.append(row)

    for i, a in enumerate(placed):
        for b in placed[i + 1:]:
            if a["network"].overlaps(b["network"]):
                for row, other in ((a, b), (b, a)):
                    row["codes"].append("overlap")
                    row["problems"].append(f"Overlaps {other['name']} ({other['network']}).")

    for row in rows:
        row["ok"] = not row["problems"]
        net = row["network"]
        if net is not None and net.prefixlen <= MAX_LAN_PREFIX:
            row["usable"] = capacity(net.prefixlen)
            row["first"], row["last"] = str(net[1]), str(net[-2])
            row["broadcast"] = str(net.broadcast_address)
            row["larger_than_needed"] = net.prefixlen < prefix_for_hosts(row["hosts"])

    valid = bool(rows) and all(row["ok"] for row in rows)
    used = [row["network"] for row in placed if row["network"].overlaps(parent)]
    free = free_blocks(parent, used)
    allocated = parent.num_addresses - sum(f.num_addresses for f in free)
    needed = minimum_total([row["hosts"] for row in rows]) if rows else 0
    return {
        "parent": parent, "rows": rows, "valid": valid,
        "free": [str(f) for f in free], "free_addresses": parent.num_addresses - allocated,
        "allocated": allocated, "needed": needed, "possible": needed <= parent.num_addresses,
        "minimal": valid and allocated == needed,
    }


def space_map(parent, blocks):
    """Geometry for drawing blocks of a parent network, to scale.

    ``blocks`` is [(label, network)]. Overlapping blocks are drawn on extra lanes.
    """
    parent = ipaddress.ip_network(parent)
    size, base = parent.num_addresses, int(parent.network_address)
    lanes, segments = [], []
    for label, network in sorted(blocks, key=lambda b: (int(b[1].network_address), b[1].prefixlen)):
        if not network.overlaps(parent):
            continue
        first = max(int(network.network_address) - base, 0)
        last = min(int(network.broadcast_address) - base, size - 1)
        lane = next((n for n, end in enumerate(lanes) if first > end), len(lanes))
        if lane == len(lanes):
            lanes.append(last)
        lanes[lane] = last
        segments.append({"label": label, "block": str(network), "x": round(100 * first / size, 3),
                         "width": round(100 * (last - first + 1) / size, 3), "lane": lane,
                         "clash": lane > 0, "range": f"{network.network_address} – {network.broadcast_address}"})
    free = free_blocks(parent, [b[1] for b in blocks])
    return {
        "parent": str(parent),
        "segments": [{**s, "y": 22 * s["lane"]} for s in segments],
        "height": 22 * max(1, len(lanes)),
        "free": [{"block": str(f), "x": round(100 * (int(f.network_address) - base) / size, 3),
                  "width": round(100 * f.num_addresses / size, 3)} for f in free],
    }
