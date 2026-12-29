"""The topology document: the one format shared by the editor, the store and the engine.

``normalise`` rejects anything malformed and fills in what the server owns
(interfaces and MAC addresses). A configuration that is well formed but wrong,
such as a bad mask or gateway, is accepted: finding it is the exercise.
"""

import copy
import hashlib
import ipaddress
import json
import re

from .devices import DEVICE_TYPES

MAX_DEVICES = 40
MAX_LINKS = 80
MAX_ROUTES = 32
ID_RE = re.compile(r"^[a-z0-9]{1,16}$")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,23}$")
MAC_RE = re.compile(r"^02(:[0-9a-f]{2}){5}$")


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
        if kind.addressable:
            ip = address(item.get("ip"), where)
            prefix = mask_to_prefix(item.get("prefix"), where)
            if ip and prefix is None:
                raise TopologyError(f"{where}: give a subnet mask with the address.")
            if ip and prefix <= 30:
                network = ipaddress.IPv4Network(f"{ip}/{prefix}", strict=False)
                if ipaddress.IPv4Address(ip) in (network.network_address, network.broadcast_address):
                    raise TopologyError(f"{where}: {ip}/{prefix} is the network or broadcast address "
                                        "and cannot be given to an interface.")
            entry["ip"], entry["prefix"] = ip, prefix if ip else None
        result.append(entry)
    return result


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
    for item in device["interfaces"]:
        if item["ip"]:
            network = ipaddress.IPv4Network(f"{item['ip']}/{item['prefix']}", strict=False)
            for name, other in used:
                if network.overlaps(other):
                    raise TopologyError(f"{device['name']}: {item['name']} overlaps the network on {name}. "
                                        "A router needs a separate network on each interface.")
            used.append((item["name"], network))


def default_name(kind, names):
    number = 1
    while f"{kind.prefix}{number}".lower() in names:
        number += 1
    return f"{kind.prefix}{number}"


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
        device["interfaces"] = _interfaces(raw, device, kind, macs)
        if kind.is_host:
            device["gateway"] = address(raw.get("gateway"), f"{name} default gateway")
            device["dns"] = address(raw.get("dns"), f"{name} DNS server")
        if kind.routes:
            device["routes"] = _routes(raw, name)
            _router_overlap(device)
        devices.append(device)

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
    trimmed["devices"].sort(key=lambda d: d["id"])
    trimmed["links"] = sorted(sorted([link["a"], link["b"]]) for link in trimmed["links"])
    return hashlib.sha256(json.dumps([trimmed, extra], sort_keys=True).encode()).hexdigest()
