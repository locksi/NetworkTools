"""A read-only view of a topology: what is up, what is routed, what hears what."""

import ipaddress

from .devices import DEVICE_TYPES

UP, DISABLED, OFF, DISCONNECTED, PEER_DOWN = "up", "disabled", "off", "disconnected", "peer-down"
STATE_TEXT = {
    UP: "up", DISABLED: "administratively down", OFF: "powered off",
    DISCONNECTED: "no cable", PEER_DOWN: "down (the other end is off or disabled)",
}


class Network:
    def __init__(self, document):
        self.document = document
        self.devices = {d["id"]: d for d in document["devices"]}
        self.interfaces = {(d["id"], i["name"]): i for d in document["devices"] for i in d["interfaces"]}
        self.peers = {}
        for link in document["links"]:
            a, b = tuple(link["a"]), tuple(link["b"])
            self.peers[a], self.peers[b] = b, a

    def kind(self, device_id):
        return DEVICE_TYPES[self.devices[device_id]["type"]]

    def name(self, device_id):
        return self.devices[device_id]["name"]

    def _local_state(self, key):
        if not self.devices[key[0]]["power"]:
            return OFF
        return UP if self.interfaces[key]["enabled"] else DISABLED

    def state(self, device_id, port):
        key = (device_id, port)
        local = self._local_state(key)
        if local != UP:
            return local
        if key not in self.peers:
            return DISCONNECTED
        return UP if self._local_state(self.peers[key]) == UP else PEER_DOWN

    def up(self, device_id, port):
        return self.state(device_id, port) == UP

    def addresses(self, device_id):
        """Addresses that answer: those on interfaces that are up."""
        return {i["ip"]: i["name"] for i in self.devices[device_id]["interfaces"]
                if i.get("ip") and self.up(device_id, i["name"])}

    def connected(self, device_id):
        for item in self.devices[device_id]["interfaces"]:
            if item.get("ip") and self.up(device_id, item["name"]):
                yield item["name"], ipaddress.IPv4Network(f"{item['ip']}/{item['prefix']}", strict=False)

    def routes(self, device_id):
        """The routing table. Inactive entries are listed with the reason."""
        device, kind = self.devices[device_id], self.kind(device_id)
        connected = list(self.connected(device_id))
        table = [{"prefix": str(n), "source": "connected", "iface": port, "next_hop": "",
                  "active": True, "why": ""} for port, n in connected]
        static = [(r["prefix"], r["next_hop"], "static") for r in device.get("routes", [])]
        if kind.is_host and device.get("gateway"):
            static.append(("0.0.0.0/0", device["gateway"], "gateway"))
        for prefix, hop, source in static:
            port = next((p for p, n in connected if ipaddress.IPv4Address(hop) in n
                         and hop not in self.addresses(device_id)), None)
            table.append({
                "prefix": prefix, "next_hop": hop, "iface": port or "",
                "source": "default" if prefix == "0.0.0.0/0" else source,
                "active": port is not None,
                "why": "" if port else f"next hop {hop} is not on a connected network",
            })
        return table

    def lookup(self, device_id, destination, only_iface=None):
        """Longest prefix wins; a connected route beats a static one of equal length."""
        target = ipaddress.IPv4Address(destination)
        matches = [r for r in self.routes(device_id)
                   if r["active"] and target in ipaddress.IPv4Network(r["prefix"])
                   and only_iface in (None, r["iface"])]
        return max(matches, key=lambda r: (int(r["prefix"].split("/")[1]), r["source"] == "connected"),
                   default=None)

    def domain(self, device_id, port):
        """Interfaces a broadcast sent out of this one would reach."""
        reached, waiting, seen = [], [(device_id, port)], set()
        while waiting:
            key = waiting.pop()
            if not self.up(*key):
                continue
            other = self.peers[key]
            if self.kind(other[0]).bridges:
                if other[0] not in seen:
                    seen.add(other[0])
                    waiting.extend((other[0], i["name"]) for i in self.devices[other[0]]["interfaces"]
                                   if i["name"] != other[1])
            else:
                reached.append(other)
        return reached

    def layer2_loop_links(self):
        """Indexes of working switch-to-switch cables that close a loop (no STP here)."""
        parent = {}

        def root(node):
            while parent.setdefault(node, node) != node:
                parent[node] = parent[parent[node]]
                node = parent[node]
            return node

        closing = []
        for index, link in enumerate(self.document["links"]):
            a, b = link["a"], link["b"]
            if not (self.kind(a[0]).bridges and self.kind(b[0]).bridges and self.up(*a)):
                continue
            if root(a[0]) == root(b[0]):
                closing.append(index)
            else:
                parent[root(a[0])] = root(b[0])
        return closing

    def owners(self, ip):
        return [(d["id"], i["name"]) for d in self.document["devices"] for i in d["interfaces"]
                if i.get("ip") == ip]
