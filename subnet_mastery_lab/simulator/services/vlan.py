"""VLAN identifiers, names and allowed lists."""

MIN_ID, MAX_ID = 1, 4094
MAX_VLANS = 64          # per switch, to keep topologies bounded
TPID = 0x8100


def parse_id(value):
    """An integer VLAN ID, or None."""
    text = str(value).strip()
    if isinstance(value, bool) or not (text.isascii() and text.isdigit() and len(text) <= 4):
        return None
    number = int(text)
    return number if MIN_ID <= number <= MAX_ID else None


def parse_list(value):
    """Canonical form of an allowed list: "all", "none" or e.g. "10,20,30-40". None if invalid."""
    if isinstance(value, list):
        value = ",".join(str(v) for v in value)
    text = str("all" if value is None else value).replace(" ", "").lower()
    if text in ("all", ""):
        return "all"
    if text == "none":
        return "none"
    if len(text) > 400:
        return None
    ranges = []
    for part in text.split(","):
        low, dash, high = part.partition("-")
        first, last = parse_id(low), parse_id(high if dash else low)
        if first is None or last is None or last < first:
            return None
        ranges.append((first, last))
    merged = []
    for first, last in sorted(ranges):
        if merged and first <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], last)
        else:
            merged.append([first, last])
    return ",".join(str(a) if a == b else f"{a}-{b}" for a, b in merged)


def allows(spec, vlan):
    if spec == "all":
        return True
    if spec == "none":
        return False
    for part in spec.split(","):
        low, _, high = part.partition("-")
        if int(low) <= vlan <= int(high or low):
            return True
    return False
