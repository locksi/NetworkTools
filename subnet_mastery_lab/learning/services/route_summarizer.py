"""Route summarisation, built on ``ipaddress``.

An *exact* summary is one prefix containing precisely the listed addresses. A
*covering* prefix contains them all and possibly others; advertising it claims
addresses you may not own, so the two are always reported separately.
"""

import ipaddress


def networks(items):
    return [ipaddress.ip_network(item) for item in items]


def exact_summary(items):
    """The single prefix equal to the union of the networks, or None."""
    collapsed = list(ipaddress.collapse_addresses(networks(items)))
    return collapsed[0] if len(collapsed) == 1 else None


def covering_prefix(items):
    """The longest single prefix that contains every network."""
    nets = networks(items)
    low = min(int(n.network_address) for n in nets)
    high = max(int(n.broadcast_address) for n in nets)
    prefix = 32 - (low ^ high).bit_length()
    return ipaddress.ip_network((low, prefix), strict=False)


def extra_addresses(items):
    """Addresses the covering prefix includes that were not listed."""
    union = sum(n.num_addresses for n in ipaddress.collapse_addresses(networks(items)))
    return covering_prefix(items).num_addresses - union


def bit_rows(items):
    """Each network's 32 bits, split where the shared prefix ends."""
    shared = covering_prefix(items).prefixlen
    rows = []
    for network in networks(items):
        bits = format(int(network.network_address), "032b")
        dotted = lambda part, start: "".join(
            ("." if (start + i) % 8 == 0 and start + i else "") + b for i, b in enumerate(part))
        rows.append({"network": str(network), "shared": dotted(bits[:shared], 0),
                     "rest": dotted(bits[shared:], shared)})
    return rows


def explain(items):
    cover = covering_prefix(items)
    exact = exact_summary(items)
    steps = [
        "Write the networks in binary and find how many leading bits they all share: "
        f"here it is {cover.prefixlen}.",
        f"A summary keeps those bits and zeroes the rest, giving {cover} "
        f"({cover[0]} to {cover[-1]}).",
    ]
    if exact:
        steps.append(f"The listed networks fill that whole range with no gaps, so {exact} is an exact summary.")
    else:
        steps.append(
            f"The listed networks do not fill it: {extra_addresses(items)} addresses in {cover} were never "
            "listed. No single exact summary exists; advertising the covering prefix would be overbroad.")
    return steps
