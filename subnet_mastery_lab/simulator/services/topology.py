"""The topology document: the one format shared by the editor, the store and the engine.

``normalise`` rejects anything malformed and fills in what the server owns
(interfaces and MAC addresses). A configuration that is well formed but wrong,
such as a bad mask or gateway, is accepted: finding it is the exercise.

Settings added in Milestone 7 (descriptions, EtherChannel, RSTP, PortFast, a
startup configuration, tagged interfaces and static routes on hosts, management
addresses on switches) are left out of the document when unset, so older
networks read exactly as before.
"""

import copy
import hashlib
import ipaddress
import json
import re

from . import vlan
from .devices import DEVICE_TYPES

MAX_DEVICES = 40
MAX_LINKS = 80
MAX_ROUTES = 32
MAX_SUBINTERFACES = 32
MAX_SVIS = 32
MAX_GROUP = 48              # port-channel numbers, as on larger access switches
MAX_MEMBERS = 8             # cables in one EtherChannel
MAX_DESCRIPTION = 80
CHANNEL_MODES = ("on", "active", "passive")
DEFAULT_PRIORITY = 32768
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
ID_RE = re.compile(r"^[a-z0-9]{1,16}$")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,23}$")
MAC_RE = re.compile(r"^02(:[0-9a-f]{2}){5}$")
DESCRIPTION_RE = re.compile(r"^[\x21-\x7e]([\x20-\x7e]*[\x21-\x7e])?$")


class TopologyError(ValueError):
    pass


def empty():
    return {"devices": [], "links": []}


def address(value, what):
    """A unicast IPv4 address as text, or "" if nothing was entered."""
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        ip = ipaddress.IPv4Address(text)
    except ValueError:
        raise TopologyError(f"{what}: “{text[:40]}” is not an IPv4 address.") from None
    if ip.is_multicast or ip.is_loopback or ip.is_reserved or int(ip) >> 24 == 0:
        raise TopologyError(f"{what}: {ip} is not a usable unicast address.")
    return str(ip)


def mask_to_prefix(value, what):
    """Accept 24, "/24" or "255.255.255.0"."""
    text = str("" if value is None else value).strip().lstrip("/")
    if not text:
        return None
    if text.isascii() and text.isdigit() and int(text) <= 32:
        return int(text)
    try:
        bits = f"{int(ipaddress.IPv4Address(text)):032b}"
    except ValueError:
        bits = ""
    if bits and "01" not in bits:
        return bits.count("1")
    raise TopologyError(f"{what}: “{text[:40]}” is not a subnet mask or prefix length.")


def _mac(device_id, port, taken):
    salt = 0
    while True:
        digest = hashlib.sha256(f"{device_id}/{port}/{salt}".encode()).hexdigest()
        mac = "02:" + ":".join(digest[i:i + 2] for i in range(0, 10, 2))
        if mac not in taken:
            return mac
        salt += 1


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0
    return round(max(-5000, min(5000, number))) if number == number else 0


def _list(value, what):
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise TopologyError(f"The {what} list is malformed.")
    return value


def _ip_pair(item, where):
    """A validated (address, prefix) for an interface; ("", None) when unset."""
    ip = address(item.get("ip"), where)
    prefix = mask_to_prefix(item.get("prefix"), where)
    if ip and prefix is None:
        raise TopologyError(f"{where}: give a subnet mask with the address.")
    if ip and prefix <= 30:
        network = ipaddress.IPv4Network(f"{ip}/{prefix}", strict=False)
        if ipaddress.IPv4Address(ip) in (network.network_address, network.broadcast_address):
            raise TopologyError(f"{where}: {ip}/{prefix} is the network or broadcast address "
                                "and cannot be given to an interface.")
    return ip, prefix if ip else None


def _vlan_id(value, what):
    number = vlan.parse_id(value)
    if number is None:
        raise TopologyError(f"{what}: “{str(value)[:20]}” is not a VLAN ID. Use a number from "
                            f"{vlan.MIN_ID} to {vlan.MAX_ID}.")
    return number


def _described(entry, item, where):
    """Copy a description across. Nothing is recorded when there is none."""
    text = str(item.get("description") or "").strip()
    if not text:
        return entry
    if len(text) > MAX_DESCRIPTION or not DESCRIPTION_RE.match(text):
        raise TopologyError(f"{where}: a description is up to {MAX_DESCRIPTION} plain characters.")
    entry["description"] = text
    return entry


def _channel(item, where):
    """Membership of an EtherChannel: {"group": 1, "mode": "active"}, or None."""
    given = item.get("channel")
    if not given:
        return None
    if not isinstance(given, dict) or given.get("mode") not in CHANNEL_MODES:
        raise TopologyError(f"{where}: an EtherChannel mode is on, active or passive.")
    text = str(given.get("group", "")).strip()
    if not (text.isascii() and text.isdigit() and 1 <= int(text) <= MAX_GROUP):
        raise TopologyError(f"{where}: a channel group is a number from 1 to {MAX_GROUP}.")
    return {"group": int(text), "mode": given["mode"]}


def _switchport(item, where):
    mode = item.get("mode", "access")
    if mode not in ("access", "trunk"):
        raise TopologyError(f"{where}: the mode is either access or trunk.")
    allowed = vlan.parse_list(item.get("allowed"))
    if allowed is None:
        raise TopologyError(f"{where}: write allowed VLANs like “10,20,30-40”, “all” or “none”.")
    cost = item.get("cost")
    if cost in (None, ""):
        cost = None
    else:
        text = str(cost).strip()
        if not (text.isascii() and text.isdigit() and 1 <= int(text) <= 200_000_000):
            raise TopologyError(f"{where}: the STP port cost is a whole number of 1 or more.")
        cost = int(text)
    return {"mode": mode, "vlan": _vlan_id(item.get("vlan", 1), f"{where} access VLAN"),
            "native": _vlan_id(item.get("native", 1), f"{where} native VLAN"), "allowed": allowed,
            "cost": cost}


def _interfaces(raw, device, kind, macs):
    given = {}
    for item in _list(raw.get("interfaces", []), "interface"):
        if item.get("name") not in kind.ports:
            raise TopologyError(f"{device['name']} has no interface called {str(item.get('name'))[:20]!r}.")
        given[item["name"]] = item
    result = []
    for port in kind.ports:
        item = given.get(port, {})
        where = f"{device['name']} {port}"
        entry = {"name": port, "enabled": item.get("enabled", True) is not False}
        mac = item.get("mac")
        if not (isinstance(mac, str) and MAC_RE.match(mac)) or mac in macs:
            mac = _mac(device["id"], port, macs)
        macs.add(mac)
        entry["mac"] = mac
        if kind.bridges:
            entry.update(_switchport(item, where))
            if kind.routes:
                entry["routed"] = item.get("routed") is True
                entry["ip"], entry["prefix"] = _ip_pair(item, where) if entry["routed"] else ("", None)
            channel = _channel(item, where)
            if channel and entry.get("routed"):
                raise TopologyError(f"{where}: a routed port cannot join an EtherChannel here.")
            if channel:
                entry["channel"] = channel
            if item.get("edge") is True:
                entry["edge"] = True
        else:
            entry["ip"], entry["prefix"] = _ip_pair(item, where)
        result.append(_described(entry, item, where))
    return result


def _port_channels(raw, device):
    """The logical interfaces of the EtherChannels. One is made for any group that has members."""
    name = device["name"]
    groups = {}
    for item in device["interfaces"]:
        if "channel" in item:
            groups.setdefault(item["channel"]["group"], []).append(item)
    for number, members in groups.items():
        if len(members) > MAX_MEMBERS:
            raise TopologyError(f"{name}: an EtherChannel holds at most {MAX_MEMBERS} ports.")
        if len({m["channel"]["mode"] == "on" for m in members}) > 1:
            raise TopologyError(f"{name}: channel group {number} mixes static (on) and LACP ports.")
    result = {}
    for item in _list(raw.get("port_channels", []), "port-channel"):
        text = str(item.get("id", "")).strip()
        if not (text.isascii() and text.isdigit() and 1 <= int(text) <= MAX_GROUP):
            raise TopologyError(f"{name}: a port-channel number is from 1 to {MAX_GROUP}.")
        number, where = int(text), f"{name} Po{text}"
        if number in result:
            raise TopologyError(f"{where} is listed twice.")
        result[number] = _described({"id": number, "enabled": item.get("enabled", True) is not False,
                                     **_switchport(item, where)}, item, where)
    for number, members in groups.items():
        if number not in result:
            first = members[0]
            result[number] = {"id": number, "enabled": True,
                              **{k: first[k] for k in ("mode", "vlan", "native", "allowed", "cost")}}
    return [result[n] for n in sorted(result)]


def _vlans(raw, name):
    items = _list(raw.get("vlans", []), "VLAN")
    if len(items) > vlan.MAX_VLANS:
        raise TopologyError(f"{name}: at most {vlan.MAX_VLANS} VLANs on one switch.")
    found = {1: {"id": 1, "name": "default", "active": True, "color": ""}}
    seen = set()
    for item in items:
        number = _vlan_id(item.get("id"), f"{name} VLAN")
        if number in seen:
            raise TopologyError(f"{name}: VLAN {number} is listed twice.")
        seen.add(number)
        label = str(item.get("name", "")).strip() or ("default" if number == 1 else f"VLAN{number:04d}")
        if not NAME_RE.match(label):
            raise TopologyError(f"{name}: “{label[:30]}” is not a valid VLAN name.")
        color = str(item.get("color") or "")
        if color and not COLOR_RE.match(color):
            raise TopologyError(f"{name}: a VLAN colour looks like #1a2b3c.")
        # VLAN 1 always exists and cannot be suspended.
        found[number] = {"id": number, "name": label, "color": color.lower(),
                         "active": number == 1 or item.get("active", True) is not False}
    return [found[n] for n in sorted(found)]


def _stp(raw, name):
    given = raw.get("stp") or {}
    if not isinstance(given, dict):
        raise TopologyError(f"{name}: the spanning tree settings are malformed.")
    text = str(given.get("priority", DEFAULT_PRIORITY)).strip()
    if not (text.isascii() and text.isdigit() and int(text) <= 61440 and int(text) % 4096 == 0):
        raise TopologyError(f"{name}: a bridge priority is a multiple of 4096 from 0 to 61440.")
    mode = given.get("mode", "stp")
    if mode not in ("stp", "rstp"):
        raise TopologyError(f"{name}: the spanning tree mode is stp or rstp.")
    # Absent means off, which is how networks saved before Spanning Tree behaved.
    result = {"enabled": given.get("enabled") is True, "priority": int(text)}
    if mode == "rstp":
        result["mode"] = mode
    return result


def _svis(raw, name):
    items = _list(raw.get("svis", []), "SVI")
    if len(items) > MAX_SVIS:
        raise TopologyError(f"{name}: at most {MAX_SVIS} VLAN interfaces.")
    result = {}
    for item in items:
        number = _vlan_id(item.get("vlan"), f"{name} VLAN interface")
        if number in result:
            raise TopologyError(f"{name}: there are two interfaces for VLAN {number}.")
        ip, prefix = _ip_pair(item, f"{name} Vlan{number}")
        result[number] = _described({"vlan": number, "ip": ip, "prefix": prefix,
                                     "enabled": item.get("enabled", True) is not False}, item, f"{name} Vlan{number}")
    return [result[n] for n in sorted(result)]


def _subinterfaces(raw, name, ports):
    items = _list(raw.get("subinterfaces", []), "subinterface")
    if len(items) > MAX_SUBINTERFACES:
        raise TopologyError(f"{name}: at most {MAX_SUBINTERFACES} subinterfaces.")
    result, numbers, tags, natives = [], set(), set(), set()
    for item in items:
        parent = item.get("parent")
        if parent not in ports:
            raise TopologyError(f"{name}: a subinterface needs one of this device's interfaces as parent.")
        text = str(item.get("number", "")).strip()
        if not (text.isascii() and text.isdigit() and 1 <= int(text) <= 4094):
            raise TopologyError(f"{name}: a subinterface number is from 1 to 4094, as in {parent}.10.")
        number = int(text)
        label = f"{name} {parent}.{number}"
        if (parent, number) in numbers:
            raise TopologyError(f"{label} is listed twice.")
        numbers.add((parent, number))
        tag = item.get("vlan")
        tag = None if tag in (None, "") else _vlan_id(tag, f"{label} encapsulation")
        if tag is not None:
            if (parent, tag) in tags:
                raise TopologyError(f"{label}: VLAN {tag} is already used by another subinterface of {parent}.")
            tags.add((parent, tag))
        native = item.get("native") is True and tag is not None
        if native:
            if parent in natives:
                raise TopologyError(f"{label}: {parent} already has a native subinterface.")
            natives.add(parent)
        ip, prefix = _ip_pair(item, label)
        result.append(_described({"parent": parent, "number": number, "vlan": tag, "native": native, "ip": ip,
                                  "prefix": prefix, "enabled": item.get("enabled", True) is not False},
                                 item, label))
    return sorted(result, key=lambda s: (s["parent"], s["number"]))


def _routes(raw, name):
    result = []
    items = _list(raw.get("routes", []), "route")
    if len(items) > MAX_ROUTES:
        raise TopologyError(f"{name}: at most {MAX_ROUTES} static routes.")
    for item in items:
        text = str(item.get("prefix", "")).strip()
        try:
            if "/" not in text:
                raise ValueError
            network = ipaddress.IPv4Network(text)
        except ValueError:
            raise TopologyError(f"{name}: route destination “{text[:40]}” must be a network address "
                                "with a prefix, such as 10.0.2.0/24, with no host bits set.") from None
        hop = address(item.get("next_hop"), f"{name} next hop")
        if not hop:
            raise TopologyError(f"{name}: each static route needs a next hop.")
        route = {"prefix": str(network), "next_hop": hop}
        if route not in result:
            result.append(route)
    return result


def _router_overlap(device):
    used = []
    items = [(i["name"], i) for i in device["interfaces"]]
    items += [(f"{s['parent']}.{s['number']}", s) for s in device.get("subinterfaces", [])]
    items += [(f"Vlan{s['vlan']}", s) for s in device.get("svis", [])]
    for label, item in items:
        if item.get("ip"):
            network = ipaddress.IPv4Network(f"{item['ip']}/{item['prefix']}", strict=False)
            for name, other in used:
                if network.overlaps(other):
                    raise TopologyError(f"{device['name']}: {label} overlaps the network on {name}. "
                                        "A router needs a separate network on each interface.")
            used.append((label, network))


def default_name(kind, names):
    number = 1
    while f"{kind.prefix}{number}".lower() in names:
        number += 1
    return f"{kind.prefix}{number}"


def _settings(raw, device, kind, macs):
    """Everything a real device keeps in its configuration, validated into ``device``."""
    name = device["name"]
    device["interfaces"] = _interfaces(raw, device, kind, macs)
    if kind.is_host:
        device["gateway"] = address(raw.get("gateway"), f"{name} default gateway")
        device["dns"] = address(raw.get("dns"), f"{name} DNS server")
        if raw.get("os") and raw["os"] != kind.shell:
            if raw["os"] not in ("windows", "linux"):
                raise TopologyError(f"{name}: the operating system is windows or linux.")
            device["os"] = raw["os"]
        extra = {"routes": _routes(raw, name)}
        if kind.tags:
            extra["subinterfaces"] = _subinterfaces(raw, name, kind.ports)
        device.update({key: value for key, value in extra.items() if value})
    if kind.bridges:
        device["vlans"] = _vlans(raw, name)
        device["stp"] = _stp(raw, name)
        channels = _port_channels(raw, device)
        if channels:
            device["port_channels"] = channels
        if not kind.routes:     # management addresses, which a switch has only if someone sets them
            extra = {"svis": _svis(raw, name), "gateway": address(raw.get("gateway"), f"{name} default gateway")}
            device.update({key: value for key, value in extra.items() if value})
    if kind.routes:
        device["routes"] = _routes(raw, name)
        if kind.bridges:
            device["ip_routing"] = raw.get("ip_routing") is True
            device["svis"] = _svis(raw, name)
        else:
            device["subinterfaces"] = _subinterfaces(raw, name, kind.ports)
            if raw.get("ip_routing") is False:      # routers route unless told not to
                device["ip_routing"] = False
    if kind.routes or device.get("subinterfaces") or device.get("svis"):
        _router_overlap(device)


def _startup(raw, device, kind):
    """The saved startup configuration in the same form as the running one, or None."""
    given = raw.get("startup")
    if given is None or kind.is_host:
        return None
    if not isinstance(given, dict):
        raise TopologyError(f"{device['name']}: the startup configuration is malformed.")
    name = str(given.get("name", "")).strip() or device["name"]
    if not NAME_RE.match(name):
        raise TopologyError(f"{device['name']}: the startup configuration has an invalid hostname.")
    saved = {"id": device["id"], "name": name}
    _settings(given, saved, kind, set())
    return snapshot(saved)


# What belongs to the box on the canvas rather than to its configuration.
IDENTITY = ("id", "type", "x", "y", "power", "startup")


def snapshot(device):
    """The configuration of a device, as kept in its startup configuration."""
    saved = copy.deepcopy({key: value for key, value in device.items() if key not in IDENTITY})
    for item in saved["interfaces"]:
        item.pop("mac", None)
    return saved


def _device(raw, ids, names, macs, chosen=frozenset()):
    """One validated device. Its identifier, name and MAC addresses join the ones in use."""
    device_id, code = raw.get("id"), raw.get("type")
    if not (isinstance(device_id, str) and ID_RE.match(device_id)) or device_id in ids:
        raise TopologyError("Every device needs its own identifier.")
    if not isinstance(code, str) or code not in DEVICE_TYPES:
        raise TopologyError(f"Unsupported device type: {str(code)[:20]!r}.")
    kind = DEVICE_TYPES[code]
    name = str(raw.get("name", "")).strip() or default_name(kind, names | chosen)
    if not NAME_RE.match(name):
        raise TopologyError(f"“{name[:30]}” is not a valid name: up to 24 letters, digits, spaces, - or _.")
    if name.lower() in names:
        raise TopologyError(f"Two devices are called {name}. Names must differ.")
    ids.add(device_id)
    names.add(name.lower())
    device = {"id": device_id, "type": code, "name": name, "x": _number(raw.get("x")),
              "y": _number(raw.get("y")), "power": raw.get("power", True) is not False}
    _settings(raw, device, kind, macs)
    startup = _startup(raw, device, kind)
    if startup is not None:
        device["startup"] = startup
    return device


def revise(document, device):
    """Validate one changed device against the rest of an already valid network, in place.

    Commands change one device at a time, so the other devices need not be read again.
    """
    at = next(i for i, d in enumerate(document["devices"]) if d["id"] == device["id"])
    others = [d for d in document["devices"] if d["id"] != device["id"]]
    clean = _device(device, {d["id"] for d in others}, {d["name"].lower() for d in others},
                    {i["mac"] for d in others for i in d["interfaces"]})
    document["devices"][at] = clean
    return clean


def normalise(document):
    if not isinstance(document, dict):
        raise TopologyError("The topology is malformed.")
    raw_devices = _list(document.get("devices", []), "device")
    raw_links = _list(document.get("links", []), "link")
    if len(raw_devices) > MAX_DEVICES:
        raise TopologyError(f"A topology holds at most {MAX_DEVICES} devices.")
    if len(raw_links) > MAX_LINKS:
        raise TopologyError(f"A topology holds at most {MAX_LINKS} cables.")

    devices, ids, names, macs = [], set(), set(), set()
    # Names already chosen are reserved before any default is handed out.
    chosen = {str(d.get("name", "")).strip().lower() for d in raw_devices}
    for raw in raw_devices:
        devices.append(_device(raw, ids, names, macs, chosen))

    ports = {d["id"]: {i["name"] for i in d["interfaces"]} for d in devices}
    labels = {d["id"]: d["name"] for d in devices}
    links, used = [], set()
    for raw in raw_links:
        ends = []
        for side in ("a", "b"):
            end = raw.get(side)
            if not (isinstance(end, list) and len(end) == 2 and all(isinstance(v, str) for v in end)):
                raise TopologyError("A cable is malformed.")
            if end[0] not in ports:
                raise TopologyError("A cable points at a device that does not exist.")
            if end[1] not in ports[end[0]]:
                raise TopologyError(f"{labels[end[0]]} has no interface called {end[1][:20]!r}.")
            ends.append(end)
        if ends[0][0] == ends[1][0]:
            raise TopologyError(f"A cable cannot connect {labels[ends[0][0]]} to itself.")
        for device_id, port in ends:
            if (device_id, port) in used:
                raise TopologyError(f"{labels[device_id]} {port} already has a cable.")
            used.add((device_id, port))
        links.append({"a": list(ends[0]), "b": list(ends[1])})
    return {"devices": devices, "links": links}


def fingerprint(document, extra=None):
    """Identifies the configuration. Moving a device on the canvas does not change it."""
    trimmed = copy.deepcopy(document)
    for device in trimmed["devices"]:
        device.pop("x", None)
        device.pop("y", None)
        if device.get("startup") == snapshot(device):
            del device["startup"]       # saved and unchanged is the same state as before there was one
    trimmed["devices"].sort(key=lambda d: d["id"])
    trimmed["links"] = sorted(sorted([link["a"], link["b"]]) for link in trimmed["links"])
    return hashlib.sha256(json.dumps([trimmed, extra], sort_keys=True).encode()).hexdigest()
