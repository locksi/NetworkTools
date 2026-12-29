"""Deterministic answer checking, mistake detection, hints and worked solutions.

No AI is involved: each mistake category is a fixed rule comparing the
submitted value with other values derived from the same question.

``question`` is anything with qtype, ip, prefix and hosts_needed attributes.
"""

import re

from . import subnet_engine as engine

MISTAKES = {
    "networking": "Switching concept or behaviour",
    "block_size": "Incorrect block size",
    "boundary": "Incorrect subnet boundary",
    "broadcast": "Incorrect broadcast address",
    "network_broadcast_mixup": "Network and broadcast confused",
    "host_range_mixup": "Host address confused with a boundary",
    "hosts": "Incorrect usable host calculation",
    "cidr": "Incorrect CIDR conversion",
    "mask": "Invalid subnet mask value",
    "host_bits": "Incorrect host bit count",
    "format": "Answer not in the expected format",
    "unknown": "Did not know",
    "binary": "Binary conversion error",
    "vlsm": "Incorrect subnet allocation",
    "overlap": "Overlapping subnets",
    "summary": "Incorrect route summary",
    "troubleshoot": "Misdiagnosed network fault",
}


def prompt(question):
    q = question
    if q.qtype == "network":
        return f"What is the network address of {q.ip}/{q.prefix}?"
    if q.qtype == "broadcast":
        return f"What is the broadcast address of the subnet containing {q.ip}/{q.prefix}?"
    if q.qtype == "hosts":
        return f"How many usable host addresses does a /{q.prefix} subnet have?"
    if q.qtype == "mask":
        return f"Write the subnet mask for /{q.prefix} in dotted-decimal form."
    if q.qtype == "prefix":
        return f"What CIDR prefix length is the subnet mask {engine.subnet_mask(q.prefix)}?"
    if q.qtype == "host_bits":
        return f"How many host bits does a /{q.prefix} prefix leave?"
    if q.qtype == "total":
        return f"How many addresses in total are in a /{q.prefix} block?"
    if q.qtype == "block_size":
        octet = engine.ORDINALS[engine.interesting_octet(q.prefix)]
        return f"For /{q.prefix}, what is the block size in the {octet} octet?"
    if q.qtype == "fit_hosts":
        return (
            f"You need a subnet for {q.hosts_needed} hosts. What is the longest prefix "
            "(the smallest subnet) that fits them?"
        )
    raise ValueError(f"Unknown question type: {q.qtype}")


def answer_format(qtype):
    if qtype in ("network", "broadcast", "mask"):
        return "Dotted decimal, e.g. 203.0.113.0"
    if qtype in ("prefix", "fit_hosts"):
        return "A prefix, e.g. /20 or 20"
    return "A whole number"


def correct_answer(question):
    q = question
    if q.qtype in ("network", "broadcast"):
        info = engine.calculate(q.ip, q.prefix)
        return info.network if q.qtype == "network" else info.broadcast
    if q.qtype == "hosts":
        return str(engine.usable_hosts(q.prefix))
    if q.qtype == "mask":
        return engine.subnet_mask(q.prefix)
    if q.qtype == "prefix":
        return f"/{q.prefix}"
    if q.qtype == "host_bits":
        return str(32 - q.prefix)
    if q.qtype == "total":
        return str(engine.total_addresses(q.prefix))
    if q.qtype == "block_size":
        return str(engine.block_size(q.prefix))
    if q.qtype == "fit_hosts":
        return f"/{engine.smallest_prefix_for_hosts(q.hosts_needed)}"
    raise ValueError(f"Unknown question type: {q.qtype}")


def normalise(qtype, submitted):
    """Return the canonical form of an answer, or None if it cannot be read."""
    text = (submitted or "").strip()
    try:
        if qtype in ("network", "broadcast", "mask"):
            return engine.int_to_ip(engine.parse_ipv4(text))
        if qtype in ("prefix", "fit_hosts"):
            return f"/{engine.parse_prefix(text)}"
    except engine.SubnetError:
        return None
    # Plain counts; accept thousands separators such as 4,094.
    if re.fullmatch(r"\d{1,3}(,\d{3})+|\d+", text) and len(text) <= 16:
        return str(int(text.replace(",", "")))
    return None


def is_correct(question, submitted):
    return normalise(question.qtype, submitted) == correct_answer(question)


def classify_mistake(question, submitted):
    """Return the MISTAKES key that best explains a wrong answer."""
    q = question
    value = normalise(q.qtype, submitted)
    if value is None:
        return "format"

    if q.qtype in ("network", "broadcast"):
        info = engine.calculate(q.ip, q.prefix)
        if q.qtype == "network":
            if value == info.broadcast:
                return "network_broadcast_mixup"
            if value in (q.ip, info.first_usable):
                return "host_range_mixup"
        else:
            if value == info.network:
                return "network_broadcast_mixup"
            if value in (q.ip, info.last_usable):
                return "host_range_mixup"
        # Is it the right answer for a neighbouring block size?
        for other in (q.prefix - 1, q.prefix + 1, q.prefix - 2, q.prefix + 2):
            if 0 <= other <= 30:
                alternative = engine.calculate(q.ip, other)
                if value == getattr(alternative, q.qtype):
                    return "block_size"
        return "boundary" if q.qtype == "network" else "broadcast"

    if q.qtype == "hosts":
        return "hosts"
    if q.qtype == "mask":
        try:
            engine.prefix_from_mask(value)
        except engine.SubnetError:
            return "mask"
        return "cidr"
    if q.qtype == "host_bits":
        return "host_bits"
    if q.qtype == "block_size":
        return "block_size"
    if q.qtype == "total":
        return "host_bits"
    if q.qtype == "fit_hosts":
        return "hosts"
    return "cidr"


def hint(question, mistake):
    """A nudge toward the method. It must never contain the answer."""
    q = question
    if mistake == "format":
        return f"Check the format of your answer: {answer_format(q.qtype).lower()}."

    if q.qtype in ("network", "broadcast"):
        octet = engine.ORDINALS[engine.interesting_octet(q.prefix)]
        method = (
            f"Work in the {octet} octet: that is where /{q.prefix} splits network bits from host bits. "
            "Block size = 256 − the mask value in that octet, and subnets start at multiples of it."
        )
        if q.prefix in (8, 16, 24):
            method = (
                f"/{q.prefix} splits exactly between octets: the mask is made only of 255s and 0s. "
                "Decide which octets stay as they are, then what the host octets become."
            )
        lead = {
            "network_broadcast_mixup": (
                "The network address has all host bits 0; the broadcast address has all host bits 1."
            ),
            "host_range_mixup": "That is a host position, not the address at the edge of the block that was asked for.",
            "block_size": "Your answer fits a different block size. Recheck the mask value.",
            "boundary": "That is not the block boundary that contains this address.",
            "broadcast": "The broadcast address is one address before the next block begins.",
        }.get(mistake, "")
        return f"{lead} {method}".strip()

    if q.qtype == "hosts":
        return (
            "First count host bits (32 minus the prefix). Two raised to that number gives all addresses; "
            "then ask which of them cannot be given to a host. /31 and /32 are special cases."
        )
    if q.qtype == "mask":
        return (
            "Write the prefix as that many 1 bits, then fill up to 32 with 0 bits. "
            "Convert each group of 8 using the place values 128, 64, 32, 16, 8, 4, 2, 1."
        )
    if q.qtype == "prefix":
        return "Count the 1 bits. Every 255 is 8 of them; convert the remaining mask octet to binary."
    if q.qtype == "host_bits":
        return "An IPv4 address has 32 bits in all, and the prefix says how many belong to the network."
    if q.qtype == "total":
        return "Every host bit doubles the number of addresses. Work out the host bits first."
    if q.qtype == "block_size":
        return "Find the mask value in that octet, then ask how far it is from 256."
    return (
        "Find the smallest power of two that holds the hosts plus the network and broadcast addresses, "
        "then turn its exponent (the host bits) into a prefix."
    )


def worked_solution(question):
    """Step-by-step explanation, ending with the answer."""
    q = question
    prefix = q.prefix
    host_bits = 32 - prefix
    if q.qtype in ("network", "broadcast"):
        return engine.block_method_steps(q.ip, prefix)
    if q.qtype == "hosts":
        steps = [f"A /{prefix} leaves 32 − {prefix} = {host_bits} host bits, so 2^{host_bits} = "
                 f"{engine.total_addresses(prefix)} addresses."]
        if prefix >= 31:
            steps.append(engine.calculate(q.ip, prefix).note)
            steps.append(f"Usable addresses: {engine.usable_hosts(prefix)}.")
        else:
            steps.append(
                f"Remove the network and broadcast addresses: {engine.total_addresses(prefix)} − 2 = "
                f"{engine.usable_hosts(prefix)}."
            )
        return steps
    if q.qtype in ("mask", "prefix"):
        mask = engine.subnet_mask(prefix)
        octets = "  ".join(f"{int(o)} = {engine.octet_to_binary(int(o))}" for o in mask.split("."))
        return [
            f"/{prefix} means {prefix} one-bits followed by {host_bits} zero-bits.",
            f"Octet by octet: {octets}.",
            f"So /{prefix} and {mask} are the same mask.",
        ]
    if q.qtype == "host_bits":
        return [f"IPv4 has 32 bits. {prefix} are network bits, leaving 32 − {prefix} = {host_bits} host bits."]
    if q.qtype == "total":
        return [
            f"A /{prefix} leaves {host_bits} host bits.",
            f"2^{host_bits} = {engine.total_addresses(prefix)} addresses.",
        ]
    if q.qtype == "block_size":
        index = engine.interesting_octet(prefix)
        mask_octet = int(engine.subnet_mask(prefix).split(".")[index])
        return [
            f"/{prefix} is the mask {engine.subnet_mask(prefix)}.",
            f"The {engine.ORDINALS[index]} mask octet is {mask_octet}, so the block size is "
            f"256 − {mask_octet} = {engine.block_size(prefix)}.",
        ]
    needed = q.hosts_needed + 2
    bits = 32 - prefix
    return [
        f"{q.hosts_needed} hosts plus the network and broadcast addresses is {needed} addresses.",
        f"The smallest power of two that holds {needed} is 2^{bits} = {2 ** bits}, so {bits} host bits are needed.",
        f"32 − {bits} = {prefix}, so use /{prefix} ({engine.usable_hosts(prefix)} usable hosts).",
    ]
