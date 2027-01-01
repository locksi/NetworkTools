"""Moving a topology document to and from the database."""

from django.db import transaction
from django.utils import timezone

from ..models import NetworkDevice, NetworkInterface, NetworkLink, NetworkTopology, StaticRoute
from . import topology

DEVICE_CONFIG = ("vlans", "stp", "ip_routing", "svis", "subinterfaces", "port_channels", "os")
PORT_CONFIG = ("mode", "vlan", "native", "allowed", "cost", "routed", "description", "channel", "edge")


class Conflict(Exception):
    """The topology was saved somewhere else since this copy was loaded."""


def load(row):
    devices, owner = [], {}
    for device in row.devices.prefetch_related("interfaces", "routes"):
        entry = {"id": device.uid, "type": device.type, "name": device.name, "x": device.x, "y": device.y,
                 "power": device.power, "gateway": device.gateway, "dns": device.dns,
                 "interfaces": [], "routes": [{"prefix": r.prefix, "next_hop": r.next_hop}
                                              for r in device.routes.all()], "startup": device.startup,
                 **{k: v for k, v in device.config.items() if k in DEVICE_CONFIG}}
        for item in device.interfaces.all():
            owner[item.pk] = [device.uid, item.name]
            entry["interfaces"].append({"name": item.name, "mac": item.mac, "enabled": item.enabled,
                                        "ip": item.ip, "prefix": item.prefix,
                                        **{k: v for k, v in item.config.items() if k in PORT_CONFIG}})
        devices.append(entry)
    links = [{"a": owner[link.a_id], "b": owner[link.b_id]} for link in row.links.all()]
    return topology.normalise({"devices": devices, "links": links})


@transaction.atomic
def save(row, document, revision=None):
    """Replace the stored configuration. ``revision`` guards against overwriting."""
    document = topology.normalise(document)
    current = NetworkTopology.objects.select_for_update().get(pk=row.pk)
    if revision is not None and revision != current.revision:
        raise Conflict
    current.links.all().delete()
    current.devices.all().delete()
    ports = {}
    for entry in document["devices"]:
        device = NetworkDevice.objects.create(
            topology=current, uid=entry["id"], type=entry["type"], name=entry["name"], x=entry["x"],
            y=entry["y"], power=entry["power"], gateway=entry.get("gateway", ""), dns=entry.get("dns", ""),
            config={k: entry[k] for k in DEVICE_CONFIG if k in entry}, startup=entry.get("startup"))
        created = NetworkInterface.objects.bulk_create([
            NetworkInterface(device=device, name=i["name"], mac=i["mac"], enabled=i["enabled"],
                             ip=i.get("ip", ""), prefix=i.get("prefix"),
                             config={k: i[k] for k in PORT_CONFIG if k in i})
            for i in entry["interfaces"]])
        ports.update({(entry["id"], item.name): item for item in created})
        StaticRoute.objects.bulk_create([StaticRoute(device=device, **r) for r in entry.get("routes", [])])
    NetworkLink.objects.bulk_create([
        NetworkLink(topology=current, a=ports[tuple(link["a"])], b=ports[tuple(link["b"])])
        for link in document["links"]])
    current.revision += 1
    current.updated_at = timezone.now()
    current.save(update_fields=["revision", "updated_at"])
    row.revision = current.revision
    return document


def create(learner, name, document=None, description="", kind=NetworkTopology.Kind.FREE):
    with transaction.atomic():
        row = NetworkTopology.objects.create(learner=learner, name=name[:80] or "Untitled network",
                                             description=description[:300], kind=kind)
        save(row, document or topology.empty())
    return row
