"""Reusable IPv4 subnetting calculations.

Pure Python with no Django imports, so later milestones (or a command line
tool) can use it unchanged. Parsing is delegated to the standard library's
``ipaddress``; the arithmetic is written out so it can be explained to a
learner. The test-suite cross-checks it against ``ipaddress``.

Special prefixes:
* /31 (RFC 3021 point-to-point): both addresses are usable, no broadcast.
* /32 (host route): exactly one address, no broadcast.
"""

import ipaddress
from dataclasses import dataclass

ALL_ONES = 0xFFFFFFFF
ORDINALS = ("1st", "2nd", "3rd", "4th")


class SubnetError(ValueError):
    """Raised for an invalid address, prefix or mask."""


def parse_ipv4(text):
    """Return the 32-bit integer for a dotted-decimal IPv4 address."""
    if not isinstance(text, str):
        raise SubnetError("An IPv4 address must be text.")
    try:
        return int(ipaddress.IPv4Address(text.strip()))
    except ipaddress.AddressValueError:
        raise SubnetError(
            "Enter an IPv4 address as four numbers from 0 to 255, such as 192.168.10.70."
        ) from None


def int_to_ip(value):
    if not 0 <= value <= ALL_ONES:
        raise SubnetError("Address is outside the IPv4 range.")
    return str(ipaddress.IPv4Address(value))


def parse_prefix(value):
    """Accept 26, "26" or "/26" and return the integer prefix length."""
    text = str(value).strip()
    if text.startswith("/"):
        text = text[1:]
    if not (text.isascii() and text.isdigit()) or not 0 <= int(text) <= 32:
        raise SubnetError("The prefix length must be a whole number from 0 to 32.")
    return int(text)


def mask_int(prefix):
    prefix = parse_prefix(prefix)
    return (ALL_ONES << (32 - prefix)) & ALL_ONES


def subnet_mask(prefix):
    return int_to_ip(mask_int(prefix))


def prefix_from_mask(mask):
    """Return the prefix length of a dotted mask; reject non-contiguous masks."""
    value = parse_ipv4(mask)
    prefix = bin(value).count("1")
    if value != mask_int(prefix):
        raise SubnetError("That is not a valid subnet mask: its 1 bits must be contiguous.")
    return prefix


def octet_to_binary(value):
    if not 0 <= value <= 255:
        raise SubnetError("An octet must be from 0 to 255.")
    return format(value, "08b")


def binary_to_decimal(bits):
    bits = bits.strip()
    if not bits or len(bits) > 32 or set(bits) - {"0", "1"}:
        raise SubnetError("Enter 1 to 32 binary digits.")
    return int(bits, 2)


def ip_to_binary(ip):
    """Dotted binary form, e.g. 11000000.10101000.00001010.01000110."""
    value = parse_ipv4(ip)
    return ".".join(octet_to_binary((value >> shift) & 255) for shift in (24, 16, 8, 0))


def interesting_octet(prefix):
    """Zero-based index of the octet where the network/host boundary falls."""
    prefix = parse_prefix(prefix)
    return 0 if prefix == 0 else (prefix - 1) // 8


def block_size(prefix):
    """Step between subnet boundaries within the interesting octet."""
    prefix = parse_prefix(prefix)
    return 1 << (8 * (interesting_octet(prefix) + 1) - prefix)


def total_addresses(prefix):
    return 1 << (32 - parse_prefix(prefix))


def usable_hosts(prefix):
    prefix = parse_prefix(prefix)
    if prefix == 32:
        return 1
    if prefix == 31:
        return 2
    return total_addresses(prefix) - 2


def smallest_prefix_for_hosts(hosts):
    """Longest prefix whose ordinary subnet (network + broadcast) fits ``hosts``."""
    if not 1 <= hosts <= (1 << 32) - 2:
        raise SubnetError("Host requirement is out of range.")
    for prefix in range(30, -1, -1):
        if usable_hosts(prefix) >= hosts:
            return prefix


@dataclass(frozen=True)
class SubnetInfo:
    ip: str
    prefix: int
    mask: str
    wildcard: str
    network: str
    broadcast: str | None
    first_usable: str
    last_usable: str
    total_addresses: int
    usable_hosts: int
    block_size: int
    interesting_octet: int  # zero-based

    @property
    def last_address(self):
        return int_to_ip(parse_ipv4(self.network) + self.total_addresses - 1)

    @property
    def note(self):
        if self.prefix == 31:
            return "/31 point-to-point link (RFC 3021): both addresses are usable and there is no broadcast address."
        if self.prefix == 32:
            return "/32 host route: it identifies exactly one address and there is no broadcast address."
        if self.prefix == 0:
            return "/0 covers the entire IPv4 address space (used for default routes)."
        return ""

    def role_of(self, ip):
        """Describe where an address inside this subnet sits."""
        value = parse_ipv4(ip)
        start = parse_ipv4(self.network)
        if not start <= value < start + self.total_addresses:
            return "outside this subnet"
        if self.broadcast is not None:
            if value == start:
                return "network address"
            if value == parse_ipv4(self.broadcast):
                return "broadcast address"
        return "usable host address"


def calculate(ip, prefix):
    """Return every derived value for ``ip``/``prefix``."""
    value = parse_ipv4(ip)
    prefix = parse_prefix(prefix)
    mask = mask_int(prefix)
    network = value & mask
    last = network | (mask ^ ALL_ONES)
    if prefix >= 31:
        broadcast, first_host, last_host = None, network, last
    else:
        broadcast, first_host, last_host = int_to_ip(last), network + 1, last - 1
    return SubnetInfo(
        ip=int_to_ip(value),
        prefix=prefix,
        mask=int_to_ip(mask),
        wildcard=int_to_ip(mask ^ ALL_ONES),
        network=int_to_ip(network),
        broadcast=broadcast,
        first_usable=int_to_ip(first_host),
        last_usable=int_to_ip(last_host),
        total_addresses=total_addresses(prefix),
        usable_hosts=usable_hosts(prefix),
        block_size=block_size(prefix),
        interesting_octet=interesting_octet(prefix),
    )


def same_network(first_ip, second_ip, prefix):
    mask = mask_int(prefix)
    return parse_ipv4(first_ip) & mask == parse_ipv4(second_ip) & mask


def block_method_steps(ip, prefix):
    """The mental 'block size' method as a list of sentences."""
    info = calculate(ip, prefix)
    index = info.interesting_octet
    mask_octet = int(info.mask.split(".")[index])
    ip_octet = int(info.ip.split(".")[index])
    net_octet = int(info.network.split(".")[index])
    name = ORDINALS[index]
    if info.prefix in (8, 16, 24):
        whole = info.prefix // 8
        kept = "the first octet" if whole == 1 else f"the first {whole} octets"
        return [
            f"/{info.prefix} is the mask {info.mask}: the boundary falls exactly between octets, "
            "so no block-size arithmetic is needed.",
            f"Keep {kept} of {info.ip} and set every later octet to 0: "
            f"the network address is {info.network}.",
            f"Keep {kept} and set every later octet to 255: the broadcast address is {info.broadcast}.",
            f"Usable hosts run from {info.first_usable} to {info.last_usable}: "
            f"2^{32 - info.prefix} − 2 = {info.usable_hosts}.",
        ]
    steps = [
        f"/{info.prefix} is the mask {info.mask}.",
        f"The boundary falls in the {name} octet (mask value {mask_octet}), "
        f"so the block size there is 256 − {mask_octet} = {info.block_size}.",
        f"Subnets start at multiples of {info.block_size} in that octet. "
        f"The {name} octet of {info.ip} is {ip_octet}; the largest multiple not above it is {net_octet}.",
        f"Keep the octets before it, use {net_octet}, and set every later octet to 0: "
        f"the network address is {info.network}.",
    ]
    if info.broadcast is None:
        steps.append(info.note)
    else:
        next_start = net_octet + info.block_size
        steps.append(
            f"The next block would start at {next_start} in the {name} octet, so this block ends one "
            f"address earlier: the broadcast address is {info.broadcast}."
        )
        steps.append(
            f"Usable hosts run from {info.first_usable} to {info.last_usable}: "
            f"2^{32 - info.prefix} − 2 = {info.usable_hosts}."
        )
    return steps
