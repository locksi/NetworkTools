"""Argument types shared by the profiles. Each says why a value is wrong, not only that it is."""

import ipaddress
import re
from dataclasses import replace

from ..services import topology, vlan
from . import names
from .grammar import Arg, BadValue


def word(show="WORD", help="", pattern=None, reason="", length=64, name=""):
    def read(texts, device):
        if len(texts[0]) > length or pattern and not re.fullmatch(pattern, texts[0]):
            raise BadValue(reason)
        return 1, texts[0]
    return Arg(show, help, read, name=name)


def line(help, length, name="", reason=""):
    """Everything to the end of the line."""
    def read(texts, device):
        if len(texts[0]) > length or not topology.DESCRIPTION_RE.match(texts[0]):
            raise BadValue(reason or f"At most {length} plain characters.")
        return 1, texts[0]
    return Arg("LINE", help, read, name=name, rest=True)


def number(low, high, help, name="", code="range", step=1):
    def read(texts, device):
        text = texts[0]
        if not (text.isascii() and text.isdigit() and len(text) < 11) or not low <= int(text) <= high:
            raise BadValue(f"Use a whole number from {low} to {high}.", code)
        if int(text) % step:
            raise BadValue(f"Use a multiple of {step}: {', '.join(str(n) for n in range(low, low + 4 * step, step))}"
                           f" ... {high}.", code)
        return 1, int(text)
    return Arg(f"<{low}-{high}>", help, read, name=name)


def _quad(text):
    try:
        return ipaddress.IPv4Address(text)
    except ValueError:
        return None


def address(help="IP address", name="address", usable=True):
    """A dotted IPv4 address. ``usable`` refuses multicast, loopback and the like."""
    def read(texts, device):
        text = texts[0]
        if "/" in text:
            raise BadValue("This command takes the address and the mask separately, for example "
                           "192.168.1.1 255.255.255.0.", "mask-style")
        ip = _quad(text)
        if ip is None:
            parts = text.split(".")
            if len(parts) < 4 and all(p.isdigit() for p in parts if p):
                raise BadValue("An IPv4 address has four numbers from 0 to 255.", "address", incomplete=False)
            raise BadValue("That is not an IPv4 address: four numbers from 0 to 255, separated by dots.", "address")
        if usable and (ip.is_multicast or ip.is_loopback or ip.is_reserved or int(ip) >> 24 == 0):
            raise BadValue(f"{ip} cannot be given to an interface or used as a destination here.", "address")
        return 1, str(ip)
    return Arg("A.B.C.D", help, read, name=name)


def destination(help="Destination IPv4 address", name="address"):
    """An address to send traffic to. A name is a fair thing to type, so it gets an answer of its own."""
    plain = address(help, name)

    def read(texts, device):
        if re.fullmatch(r"(?=.*[A-Za-z])[A-Za-z0-9._-]+", texts[0]):
            raise BadValue("Names are not looked up in this simulator. Give the IPv4 address.", "address")
        return plain.read(texts, device)
    return Arg("A.B.C.D", help, read, name=name)


def quiet(kind):
    """The same argument, understood but not offered by ? or Tab."""
    return replace(kind, offers=lambda partial, device: [])


def mask(help="IP subnet mask", name="mask"):
    """A dotted mask, returned as a prefix length."""
    def read(texts, device):
        text = texts[0]
        if text.startswith("/") or text.isdigit():
            raise BadValue("IOS wants the mask in dotted form here, such as 255.255.255.0 for /24.", "mask-style")
        ip = _quad(text)
        if ip is None:
            raise BadValue("That is not a subnet mask. A mask looks like 255.255.255.0.", "mask")
        bits = f"{int(ip):032b}"
        if "01" in bits:
            inverse = f"{int(ip) ^ 0xFFFFFFFF:032b}"
            if "01" not in inverse:
                right = ipaddress.IPv4Address(int(ip) ^ 0xFFFFFFFF)
                raise BadValue("That is a wildcard mask, the inverse of a subnet mask. The subnet mask with the same "
                               f"meaning is {right}.", "wildcard")
            raise BadValue("A subnet mask is a run of ones followed by zeros; this one has a gap.", "mask")
        return 1, bits.count("1")
    return Arg("A.B.C.D", help, read, name=name)


def vlan_id(help="VLAN ID", name="vlan"):
    def read(texts, device):
        found = vlan.parse_id(texts[0])
        if found is None:
            raise BadValue("A VLAN ID is a number from 1 to 4094.", "vlan-range")
        return 1, found
    return Arg("<1-4094>", help, read, name=name)


def vlan_list(help, name="vlans"):
    """Canonical text such as 10,20,30-40."""
    def read(texts, device):
        found = vlan.parse_list(texts[0])
        if found in (None, "all", "none"):
            raise BadValue("Write VLANs like 10,20,30-40, without spaces.", "vlan-list")
        return 1, found
    return Arg("WORD", help, read, name=name)


def _offer_interfaces(allowed):
    def offers(partial, device):
        kinds = {t: h for t, h in names.types(device).items() if t in allowed}
        typed, number, _ = names.split([partial]) if partial else ("", "", 1)
        if partial and number:
            return [("<number>", "Interface number")]
        return [(t, h) for t, h in kinds.items() if t.lower().startswith((typed or partial).lower())]
    return offers


def interface(help="Interface", name="interface", allowed=("FastEthernet", "GigabitEthernet", "Port-channel", "Vlan"),
              subinterfaces=True):
    """An interface in any accepted spelling: Fa0/1, fastethernet 0/1, gi0/0.10, vlan 10."""
    def read(texts, device):
        typed, number_text, used = names.split(texts)
        kinds = [t for t in names.types(device) if t in allowed]
        if typed is None:
            raise BadValue("Name an interface, such as " + _example(device) + ".", "interface")
        prefix = names.family(device, typed)
        if isinstance(prefix, list):
            if len(prefix) > 1:
                raise BadValue(f"“{typed}” could be {' or '.join(prefix)}.", "interface")
            raise BadValue(f"This device has {', '.join(kinds)} interfaces, for example {_example(device)}.",
                           "interface")
        full = names.LONG[prefix].rstrip("0/")
        if full not in allowed:
            raise BadValue(f"A {full} interface cannot be used here.", "interface")
        if not number_text:
            raise BadValue("The interface number is missing.", "interface", incomplete=True)
        found = names.stored(device, prefix, number_text)
        if found is None or "." in found and not subinterfaces:
            raise BadValue(f"{full}{number_text} does not exist on this device. {_range(device, prefix)}",
                           "interface", token=used - 1)
        return used, found
    return Arg("INTERFACE", help, read, _offer_interfaces(allowed), name=name)


def _example(device):
    return names.long("Gi0/0" if "GigabitEthernet" in names.types(device) else "Port1")


def _range(device, prefix):
    return {"Port": "Its ports are FastEthernet0/1 to 0/24.", "Gi": "Its ports are GigabitEthernet0/0 to 0/3.",
            "Vlan": "VLAN interfaces run from 1 to 4094.", "Po": "Port-channels run from 1 to 48."}[prefix]


def interface_range(help="Interfaces, such as fa0/1 - 4 , fa0/10", name="interfaces"):
    """A list of ports in IOS range syntax, with or without spaces around - and the comma."""
    def read(texts, device):
        found = []
        for group in texts[0].split(","):
            low, dash, high = group.partition("-") if "port-channel" not in group.lower() else _channel_range(group)
            words = low.split()
            if not words:
                raise BadValue("Separate ranges with a comma, such as fa0/1 - 4 , fa0/10.", "interface")
            used, first = one.read(words, device)
            if used != len(words):
                raise BadValue("Separate ranges with a comma, such as fa0/1 - 4 , fa0/10.", "interface")
            if first.startswith("Vlan") or "." in first:
                raise BadValue("Give ports or port-channels in a range.", "interface")
            last = first
            if dash:
                end = high.strip()
                if not end:
                    raise BadValue("The end of the range is missing.", "interface", incomplete=True)
                stem = re.match(r"^[A-Za-z]+", first)[0]
                if re.fullmatch(r"\d+", end):
                    base = first.rsplit("/", 1)[0] + "/" if "/" in first else stem
                    last = f"{base}{int(end)}"
                else:
                    _, last = one.read(end.split(), device)
            found += _between(first, last, device)
        return 1, list(dict.fromkeys(found))

    one = interface(allowed=("FastEthernet", "GigabitEthernet", "Port-channel"), subinterfaces=False)
    return Arg("INTERFACES", help, read, _offer_interfaces(("FastEthernet", "GigabitEthernet", "Port-channel")),
               name=name, rest=True)


def _channel_range(group):
    """The type name itself contains a hyphen."""
    parts = re.match(r"(?i)^(\s*port-channel\s*\d*\s*)(-?)(.*)$", group)
    return parts.groups()


def _between(first, last, device):
    def key(name):
        return re.match(r"^(.*?)(\d+)$", name).groups()
    (stem, low), (other, high) = key(first), key(last)
    if stem != other or int(high) < int(low):
        raise BadValue("A range goes from a lower to a higher port of the same type, such as fa0/1 - 4.", "interface")
    found = [f"{stem}{n}" for n in range(int(low), int(high) + 1)]
    ports = {i["name"] for i in device["interfaces"]}
    missing = next((n for n in found if stem != "Po" and n not in ports), None)
    if missing:
        raise BadValue(f"{names.long(missing)} does not exist on this device. "
                       f"{_range(device, 'Port' if stem == 'Port' else 'Gi')}", "interface")
    return found


def mac(help="MAC address", name="mac"):
    """Any usual spelling, returned as aa:bb:cc:dd:ee:ff."""
    def read(texts, device):
        digits = re.sub(r"[.:-]", "", texts[0]).lower()
        if not re.fullmatch(r"[0-9a-f]{12}", digits):
            raise BadValue("A MAC address has 12 hexadecimal digits.", "address")
        return 1, ":".join(digits[i:i + 2] for i in range(0, 12, 2))
    return Arg("H.H.H", help, read, name=name)
