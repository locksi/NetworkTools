"""A configuration as IOS would write it, and the difference between two of them.

The text is always generated from the topology document. Settings at their default are
left out, as IOS leaves them out, so an untouched port is an interface line and nothing more.
"""

import re

from ...services import topology
from .. import names

DEFAULT_PRIORITY = topology.DEFAULT_PRIORITY


def dotted(prefix):
    bits = (0xFFFFFFFF << (32 - prefix)) & 0xFFFFFFFF
    return ".".join(str(bits >> shift & 255) for shift in (24, 16, 8, 0))


def ip_address(item):
    return f"ip address {item['ip']} {dotted(item['prefix'])}" if item.get("ip") else "no ip address"


def _switchport(item):
    out = []
    if item["vlan"] != 1:
        out.append(f"switchport access vlan {item['vlan']}")
    if item["native"] != 1:
        out.append(f"switchport trunk native vlan {item['native']}")
    if item["allowed"] != "all":
        out.append(f"switchport trunk allowed vlan {item['allowed']}")
    if item["mode"] == "trunk" or item["vlan"] != 1:
        out.append(f"switchport mode {item['mode']}")
    return out


def sections(config, kind):
    """[(heading, [lines])] for a device or a saved configuration. Global commands have no lines."""
    out = [(f"hostname {names.hostname(config)}", [])]
    if kind.bridges:
        stp = config.get("stp") or {}
        out.append((f"spanning-tree mode {'rapid-pvst' if stp.get('mode') == 'rstp' else 'pvst'}", []))
        if not stp.get("enabled"):
            out.append(("no spanning-tree vlan 1-4094", []))
        if stp.get("priority", DEFAULT_PRIORITY) != DEFAULT_PRIORITY:
            out.append((f"spanning-tree vlan 1-4094 priority {stp['priority']}", []))
        for info in config.get("vlans", []):
            if info["id"] == 1:
                continue
            lines = [f"name {info['name']}"] if info["name"] != f"VLAN{info['id']:04d}" else []
            out.append((f"vlan {info['id']}", lines + ([] if info["active"] else ["state suspend"])))
    if kind.routes:
        on = config.get("ip_routing", not kind.bridges)
        if on == kind.bridges:      # say so only when it is not the default of this kind of device
            out.append(("ip routing" if on else "no ip routing", []))
    for item in config.get("port_channels", []):
        out.append((f"interface {names.long('Po' + str(item['id']))}", _described(item) + _switchport(item)
                    + _cost(item) + _down(item)))
    for item in config["interfaces"]:
        lines = _described(item)
        if kind.bridges and not item.get("routed"):
            lines += _switchport(item)
        else:
            lines += (["no switchport"] if kind.bridges else []) + [ip_address(item)]
        lines += _cost(item)
        if item.get("edge"):
            lines.append("spanning-tree portfast")
        if item.get("channel"):
            lines.append(f"channel-group {item['channel']['group']} mode {item['channel']['mode']}")
        out.append((f"interface {names.long(item['name'])}", lines + _down(item)))
        for sub in config.get("subinterfaces", []):
            if sub["parent"] == item["name"]:
                out.append((f"interface {names.long(sub['parent'])}.{sub['number']}", _described(sub) + (
                    [f"encapsulation dot1Q {sub['vlan']}{' native' if sub['native'] else ''}"] if sub["vlan"] else [])
                    + [ip_address(sub)] + _down(sub)))
    for item in config.get("svis", []):
        out.append((f"interface Vlan{item['vlan']}", _described(item) + [ip_address(item)] + _down(item)))
    if config.get("gateway"):
        out.append((f"ip default-gateway {config['gateway']}", []))
    for route in config.get("routes", []):
        network, prefix = route["prefix"].split("/")
        out.append((f"ip route {network} {dotted(int(prefix))} {route['next_hop']}", []))
    return out


def _described(item):
    return [f"description {item['description']}"] if item.get("description") else []


def _cost(item):
    return [f"spanning-tree cost {item['cost']}"] if item.get("cost") else []


def _down(item):
    return [] if item["enabled"] else ["shutdown"]


def text(config, kind):
    """The lines of show running-config, without the heading."""
    out, before = ["!"], ""
    for heading, lines in sections(config, kind):
        family = heading.split()[0]
        if out[-1] != "!" and (lines or heading.startswith(("interface", "vlan")) or family != before):
            out.append("!")
        out.append(heading)
        out += [f" {line}" for line in lines]
        if lines or heading.startswith(("interface", "vlan")):
            out.append("!")
        before = family
    return out + (["!"] if out[-1] != "!" else []) + ["end"]


# --- comparing ------------------------------------------------------------------------

# The part of a line that says what is being set; the rest is its value.
STEMS = [re.compile(p) for p in (
    r"hostname", r"spanning-tree mode", r"(?:no )?spanning-tree vlan 1-4094(?: priority)?", r"name", r"description",
    r"switchport access vlan", r"switchport trunk native vlan", r"switchport trunk allowed vlan", r"switchport mode",
    r"spanning-tree cost", r"channel-group", r"encapsulation dot1Q", r"(?:no )?ip address", r"(?:no )?ip routing",
    r"ip default-gateway", r"ip route \S+ \S+")]


def _stem(line):
    for pattern in STEMS:
        found = pattern.match(line)
        if found:
            return found[0].removeprefix("no ")
    return line


def difference(was, now, kind):
    """Line by line from the configuration ``was`` to ``now``: same, added, removed or changed."""
    old, new = sections(was, kind), sections(now, kind)
    out = _pair([h for h, lines in old if not _block(h)], [h for h, lines in new if not _block(h)], "")
    before, after = ({h: lines for h, lines in part if _block(h)} for part in (old, new))
    for heading in list(after) + [h for h in before if h not in after]:
        if heading not in before or heading not in after:
            op, lines = ("added", after[heading]) if heading in after else ("removed", before[heading])
            out += [{"op": op, "text": heading, "was": "", "section": heading}]
            out += [{"op": op, "text": f" {line}", "was": "", "section": heading} for line in lines]
            continue
        inner = _pair(before[heading], after[heading], heading, " ")
        out += [{"op": "same", "text": heading, "was": "", "section": heading}] + inner
    return out


def _block(heading):
    return heading.startswith(("interface ", "vlan "))


def _pair(old, new, section, indent=""):
    gone = [line for line in old if line not in new]
    out = []
    for line in new:
        if line in old:
            out.append({"op": "same", "text": indent + line, "was": "", "section": section})
            continue
        twin = next((g for g in gone if _stem(g) == _stem(line)), None)
        if twin:
            gone.remove(twin)
        out.append({"op": "changed" if twin else "added", "text": indent + line, "was": indent + twin if twin else "",
                    "section": section})
    return out + [{"op": "removed", "text": indent + line, "was": "", "section": section} for line in gone]


def differs(was, now, kind):
    return any(row["op"] != "same" for row in difference(was, now, kind))
