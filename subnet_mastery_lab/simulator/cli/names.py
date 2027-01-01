"""Interface names. The document keeps one name; each command line writes it its own way.

    stored       IOS long               IOS short   Linux     Windows
    Port7        FastEthernet0/7        Fa0/7
    Gi0/1        GigabitEthernet0/1     Gi0/1
    Gi0/0.10     GigabitEthernet0/0.10  Gi0/0.10
    Vlan10       Vlan10                 Vl10
    Po1          Port-channel1          Po1
    Eth0                                            eth0      Ethernet0

Switch ports are Fast Ethernet because the simulator gives them the spanning tree
cost (19) and nominal bandwidth of 100 Mb/s.
"""

import re

from ..services.devices import DEVICE_TYPES

LONG = {"Port": "FastEthernet0/", "Gi": "GigabitEthernet", "Po": "Port-channel", "Vlan": "Vlan"}
SHORT = {"Port": "Fa0/", "Gi": "Gi", "Po": "Po", "Vlan": "Vl"}
SPLIT = re.compile(r"^(Port|Gi|Po|Vlan)([\d/.]+)$")


def _styled(name, table):
    parts = SPLIT.match(name)
    return f"{table[parts[1]]}{parts[2]}" if parts else name


def long(name):
    return _styled(name, LONG)


def short(name):
    return _styled(name, SHORT)


def linux(name):
    return name.lower()


def windows(name):
    return name.replace("Eth", "Ethernet")


def shown(name, profile):
    """The name a profile uses, for interface lists and labels outside the terminal."""
    return {"ios": short, "linux": linux, "windows": windows}[profile](name)


def hostname(device):
    """Names on the canvas may contain spaces; a hostname cannot."""
    return device["name"].replace(" ", "-")


def types(device):
    """Interface types of a network device: {name in full: what ? says}."""
    kind = DEVICE_TYPES[device["type"]]
    if kind.bridges:
        return {"FastEthernet": "Fast Ethernet switch ports, 0/1 to 0/24", "Port-channel": "EtherChannel interfaces",
                "Vlan": "VLAN interfaces (SVIs)"}
    return {"GigabitEthernet": "Gigabit Ethernet router ports, 0/0 to 0/3"}


def split(texts):
    """The type and number of an interface written as one word or two: (type, number, words used)."""
    first = re.match(r"^([A-Za-z][A-Za-z-]*?)(\d[\d/.]*)?$", texts[0])
    if not first:
        return None, "", 1
    if first[2]:
        return first[1], first[2], 1
    if len(texts) > 1 and re.match(r"^\d[\d/.]*$", texts[1]):
        return first[1], texts[1], 2
    return first[1], "", 1


def family(device, text):
    """The stored prefix for a typed interface type, or a list of candidates."""
    text = text.lower()
    if text == "port" and DEVICE_TYPES[device["type"]].bridges:
        return "Port"           # the name shown in the editor
    found = [t for t in types(device) if t.lower().startswith(text)]
    if len(found) != 1:
        return found
    return {"FastEthernet": "Port", "GigabitEthernet": "Gi", "Port-channel": "Po", "Vlan": "Vlan"}[found[0]]


def stored(device, prefix, number):
    """The stored name of an interface, or None if this device cannot have it."""
    kind = DEVICE_TYPES[device["type"]]
    if prefix == "Port":
        number = number.removeprefix("0/")
        name = f"Port{int(number)}" if number.isdigit() else ""
        return name if name in kind.ports else None
    if prefix == "Gi":
        parent, dot, sub = number.partition(".")
        name = f"Gi{parent}"
        if name not in kind.ports or dot and not (sub.isdigit() and 1 <= int(sub) <= 4094):
            return None
        return f"{name}.{int(sub)}" if dot else name
    if prefix in ("Vlan", "Po") and number.isdigit():
        top = 4094 if prefix == "Vlan" else 48
        return f"{prefix}{int(number)}" if 1 <= int(number) <= top else None
    return None
