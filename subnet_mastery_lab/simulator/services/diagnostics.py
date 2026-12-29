"""Configuration problems a network engineer would look for. Read-only advice."""

from . import vlan


def _item(severity, device, text):
    return {"severity": severity, "device": device, "text": text}


def check(net):
    found = []
    for (switch, port), item in net.interfaces.items():
        if not net.switchport(switch, port):
            continue
        name, peer = net.name(switch), net.peers.get((switch, port))
        if peer is None:
            continue
        if not item["enabled"]:
            found.append(_item("warning", switch, f"{name} {port} has a cable but is administratively down."))
        if item["mode"] == "access":
            problem = net.vlan_problem(switch, item["vlan"])
            if problem:
                found.append(_item("error", switch, f"{name} {port} is assigned to VLAN {item['vlan']}, but "
                                                    f"{problem}."))
        if not net.switchport(*peer):
            continue
        other = net.interfaces[peer]
        far = f"{net.name(peer[0])} {peer[1]}"
        if (switch, port) > peer:
            continue
        if item["mode"] != other["mode"]:
            found.append(_item("error", switch, f"Mode mismatch: {name} {port} is {item['mode']} but {far} is "
                                                f"{other['mode']}."))
        elif item["mode"] == "trunk":
            if item["native"] != other["native"]:
                found.append(_item("error", switch, f"Native VLAN mismatch: {name} {port} uses "
                                                    f"{item['native']}, {far} uses {other['native']}. Untagged "
                                                    "traffic changes VLAN as it crosses."))
            mine = {v["id"] for v in net.devices[switch]["vlans"] if vlan.allows(item["allowed"], v["id"])}
            theirs = {v["id"] for v in net.devices[peer[0]]["vlans"] if vlan.allows(other["allowed"], v["id"])}
            if mine != theirs:
                odd = ", ".join(str(n) for n in sorted(mine ^ theirs))
                found.append(_item("warning", switch, f"The trunk {name} {port} – {far} does not carry VLAN "
                                                      f"{odd} at both ends."))
        elif item["vlan"] != other["vlan"]:
            found.append(_item("error", switch, f"{name} {port} (VLAN {item['vlan']}) is cabled to {far} "
                                                f"(VLAN {other['vlan']}): the two VLANs are joined by accident."))

    addresses = {}
    for device_id, device in net.devices.items():
        name = device["name"]
        for iface, info in net.l3(device_id).items():
            if info["ip"]:
                addresses.setdefault(info["ip"], []).append(f"{name} {iface}")
            if info["kind"] in ("sub", "svi"):
                problem = net.l3_problem(device_id, iface)
                if problem:
                    found.append(_item("error", device_id, f"{name} {iface} is down: {problem}."))
        kind = net.kind(device_id)
        if kind.routes and kind.bridges and device["svis"] and not device["ip_routing"]:
            found.append(_item("error", device_id, f"{name} has VLAN interfaces but IP routing is disabled."))
        if device.get("gateway"):
            for iface, info in net.l3(device_id).items():
                if not net.l3_up(device_id, iface):
                    continue
                reached = net.reach(device_id, iface)[0]
                if not any(net.l3(d)[n]["ip"] == device["gateway"] for d, n in reached):
                    found.append(_item("warning", device_id, f"{name}'s default gateway {device['gateway']} is "
                                                             "not reachable in its broadcast domain."))
    for ip, owners in addresses.items():
        if len(owners) > 1:
            found.append(_item("error", "", f"Duplicate address {ip}: {', '.join(owners)}."))
    if net.layer2_loop_links():
        found.append(_item("error", "", "A switching loop is not being blocked (STP is off)."))
    return found
