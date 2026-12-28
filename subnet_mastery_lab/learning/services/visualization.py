"""Data for the subnet diagram, shared by the explorer and worked solutions."""

from dataclasses import asdict

from . import subnet_engine as engine

MAX_BLOCKS = 16


def subnet_data(ip, prefix):
    info = engine.calculate(ip, prefix)
    value = engine.parse_ipv4(info.ip)
    start = engine.parse_ipv4(info.network)

    # Show the subnet beside its neighbours: all blocks inside the next larger
    # whole-octet boundary, or a window of 16 around it when there are more.
    parent_prefix = max(8 * info.interesting_octet, 0)
    parent = engine.calculate(info.ip, parent_prefix)
    count = 1 << (info.prefix - parent_prefix)
    index = (start - engine.parse_ipv4(parent.network)) // info.total_addresses
    shown = min(count, MAX_BLOCKS)
    first = min(max(index - shown // 2, 0), count - shown)
    blocks = []
    for i in range(first, first + shown):
        block_start = engine.parse_ipv4(parent.network) + i * info.total_addresses
        blocks.append(
            {
                "start": engine.int_to_ip(block_start),
                "end": engine.int_to_ip(block_start + info.total_addresses - 1),
                "label": engine.int_to_ip(block_start).split(".")[info.interesting_octet],
                "current": i == index,
            }
        )

    data = asdict(info)
    data.update(
        note=info.note,
        role=info.role_of(info.ip),
        last_address=info.last_address,
        offset=value - start,
        position=0.5 if info.total_addresses == 1 else (value - start) / (info.total_addresses - 1),
        parent=f"{parent.network}/{parent_prefix}",
        block_count=count,
        blocks=blocks,
        binary={
            "ip": engine.ip_to_binary(info.ip),
            "mask": engine.ip_to_binary(info.mask),
            "network": engine.ip_to_binary(info.network),
            "last": engine.ip_to_binary(info.last_address),
        },
    )
    return data
