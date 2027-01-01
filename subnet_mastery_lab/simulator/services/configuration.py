"""Running and startup configurations, whatever syntax they are written in.

The running configuration is the device as it stands in the topology document.
The startup configuration is a copy kept on the device (``device["startup"]``)
and read when it reloads. Saving the topology stores both, independently.
"""

import copy

from . import topology
from .devices import DEVICE_TYPES

SAVED, MODIFIED, NEVER, DEFAULT = "saved", "modified", "never", "default"


def has_startup(device):
    """Hosts keep their settings in the operating system; only network devices have the two files."""
    return not DEVICE_TYPES[device["type"]].is_host


def running(device):
    return topology.snapshot(device)


def factory(device):
    """The configuration a device of this type leaves the factory with, as a snapshot."""
    kind = DEVICE_TYPES[device["type"]]
    blank = {"id": device["id"], "type": device["type"], "name": kind.label.split()[-1].capitalize()}
    if kind.bridges:
        blank["stp"] = {"enabled": True}
    return topology.snapshot(topology.normalise({"devices": [blank], "links": []})["devices"][0])


def status(device):
    """How the running configuration compares with what the device would start with."""
    saved = device.get("startup")
    if saved is not None:
        return SAVED if saved == running(device) else MODIFIED
    fresh = factory(device)
    return DEFAULT if {**running(device), "name": ""} == {**fresh, "name": ""} else NEVER


def save(device):
    """copy running-config startup-config."""
    device["startup"] = running(device)


def erase(device):
    device.pop("startup", None)


def restored(device, config):
    """A copy of the device running ``config``. Position, power, MAC addresses and the
    startup configuration are the device's own and do not change."""
    kept = {key: copy.deepcopy(device[key]) for key in topology.IDENTITY if key in device}
    macs = {i["name"]: i["mac"] for i in device["interfaces"]}
    fresh = {**copy.deepcopy(config), **kept}
    for item in fresh["interfaces"]:
        item["mac"] = macs[item["name"]]
    return fresh


def reloaded(document, device):
    """The device after a reload: what was saved, or the factory configuration."""
    config = device.get("startup") or factory(device)
    taken = {d["name"].lower() for d in document["devices"] if d["id"] != device["id"]}
    if config["name"].lower() in taken:     # names stay unique in a topology
        config = dict(config, name=device["name"])
    return restored(device, config)


def saved_everywhere(document):
    """The document with every network device's configuration also saved, unless it has one already."""
    document = copy.deepcopy(document)
    for device in document["devices"]:
        if has_startup(device) and "startup" not in device:
            save(device)
    return document
