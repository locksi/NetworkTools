"""A read-only view of a topology: what is up, what carries which VLAN, what is routed.

The switching rules (how a port classifies, tags and accepts frames) live here so
that forwarding, broadcast domains and diagnosis cannot disagree. A switch
interface may be a port ("Port1") or a port-channel ("Po1"); every method takes both.
"""

import hashlib
import ipaddress

from . import channels, stp, vlan
from .devices import DEVICE_TYPES

UP, DISABLED, OFF, DISCONNECTED, PEER_DOWN = "up", "disabled", "off", "disconnected", "peer-down"
SUSPENDED, ERR_DISABLED, UNBUNDLED = "suspended", "err-disabled", "unbundled"
STATE_TEXT = {
    UP: "up", DISABLED: "administratively down", OFF: "powered off",
    DISCONNECTED: "no cable", PEER_DOWN: "down (the other end is off or disabled)",
    SUSPENDED: "suspended by its EtherChannel", ERR_DISABLED: "err-disabled by EtherChannel guard",
    UNBUNDLED: "down (none of its ports is bundled)",
}


def svi_mac(device_id):
    digest = hashlib.sha256(f"{device_id}/svi".encode()).hexdigest()
    return "02:" + ":".join(digest[i:i + 2] for i in range(0, 10, 2))


class Network:
    def __init__(self, document):
        self.document = document
        self.devices = {d["id"]: d for d in document["devices"]}
        self.interfaces = {(d["id"], i["name"]): i for d in document["devices"] for i in d["interfaces"]}
        self.peers, self.link_of = {}, {}
        for index, link in enumerate(document["links"]):
            a, b = tuple(link["a"]), tuple(link["b"])
            self.peers[a], self.peers[b] = b, a
            self.link_of[a] = self.link_of[b] = index
        # A Network reads one unchanging document, so these are worked out once.
        self._l3, self._states, self._names, self._live = {}, {}, {}, {}
        self.channels, self._logical, self._bundled, states = channels.compute(self)
        self._states.update(states)
        self.stp = stp.compute(self)
        self.phases = {}    # ports not (yet) forwarding under STP; empty means converged
        self.set_phases({})

    # --- devices and ports ---------------------------------------------------------
    def kind(self, device_id):
        return DEVICE_TYPES[self.devices[device_id]["type"]]

    def name(self, device_id):
        return self.devices[device_id]["name"]

    def is_switch(self, device_id):
        return self.kind(device_id).bridges

    def routes_ip(self, device_id):
        """Whether this device forwards packets between its interfaces."""
        kind = self.kind(device_id)
        return kind.routes and self.devices[device_id].get("ip_routing", not kind.bridges)

    def switchport(self, device_id, port):
        return self.is_switch(device_id) and not self.settings(device_id, port).get("routed")

    def _local_state(self, key):
        if not self.devices[key[0]]["power"]:
            return OFF
        return UP if self.interfaces[key]["enabled"] else DISABLED

    def state(self, device_id, port):
        key = (device_id, port)
        found = self._states.get(key)
        if found is None:
            found = self._states[key] = self._state(key)
        return found

    def _state(self, key):
        local = self._local_state(key)
        if local != UP:
            return local
        if key not in self.peers:
            return DISCONNECTED
        return UP if self._local_state(self.peers[key]) == UP else PEER_DOWN

    def up(self, device_id, port):
        return self.state(device_id, port) == UP

    # --- port-channels -------------------------------------------------------------
    def settings(self, device_id, name):
        """The switchport settings of a port or a port-channel."""
        return self.interfaces.get((device_id, name)) or self._logical[(device_id, name)]

    def logical(self, device_id, port):
        """The interface a frame on this port belongs to: its port-channel once bundled, else the port."""
        return self._bundled.get((device_id, port), port)

    def ports(self, device_id, name):
        """The bundled ports behind a port-channel; a port stands for itself."""
        channel = self.channels.get((device_id, name))
        return list(channel["active"]) if channel else [name]

    def peer(self, device_id, name):
        """(device, interface) at the other end of a port or port-channel, or None."""
        channel = self.channels.get((device_id, name))
        if channel:
            return tuple(channel["peer"]) if channel["peer"] else None
        return self.peers.get((device_id, name))

    def cables(self, device_id, name):
        """The cables (positions in the document) a port or port-channel uses."""
        return [self.link_of[(device_id, port)] for port in self.ports(device_id, name)
                if (device_id, port) in self.link_of]

    def pick(self, device_id, name, src_mac, dst_mac):
        """The port one flow always uses."""
        channel = self.channels.get((device_id, name))
        return channels.pick(channel["active"], src_mac, dst_mac) if channel else name

    def switch_interfaces(self, device_id):
        """The names a frame can be forwarded on: ports outside a bundle, then port-channels."""
        if device_id not in self._names:
            loose = [i["name"] for i in self.devices[device_id]["interfaces"]
                     if (device_id, i["name"]) not in self._bundled and self.switchport(device_id, i["name"])]
            self._names[device_id] = loose + [name for device, name in self.channels if device == device_id]
        return self._names[device_id]

    def live(self, device_id):
        """The switch interfaces that are up."""
        if device_id not in self._live:
            self._live[device_id] = [n for n in self.switch_interfaces(device_id) if self.up(device_id, n)]
        return self._live[device_id]

    # --- spanning tree -------------------------------------------------------------
    def set_phases(self, timed):
        """``timed`` maps (switch, port) to blocking, listening or learning."""
        self.phases = {key: "blocking" for key, role in self.stp["roles"].items() if role == stp.BLOCKED}
        self.phases.update(timed)
        self._problems, self._plans, self._landings = {}, {}, {}      # these depend on the port states

    def phase(self, device_id, port):
        return self.phases.get((device_id, port), "forwarding")

    def forwarding(self, device_id, port):
        return self.up(device_id, port) and self.phase(device_id, port) == "forwarding"

    # --- VLANs ---------------------------------------------------------------------
    def vlan_info(self, device_id, number):
        return next((v for v in self.devices[device_id].get("vlans", []) if v["id"] == number), None)

    def vlan_problem(self, device_id, number):
        info = self.vlan_info(device_id, number)
        if info is None:
            return f"VLAN {number} does not exist on {self.name(device_id)}"
        if not info["active"]:
            return f"VLAN {number} is suspended (inactive) on {self.name(device_id)}"
        return ""

    def classify(self, device_id, port, tag):
        """(VLAN, "") for a frame arriving on a switch port, or (None, why it is dropped)."""
        item, where = self.settings(device_id, port), f"{self.name(device_id)} {port}"
        if item["mode"] == "access":
            if tag is not None and tag != item["vlan"]:
                return None, f"{where} is an access port and discards a frame tagged for VLAN {tag}"
            number = item["vlan"]
        else:
            number = item["native"] if tag is None else tag
            if not vlan.allows(item["allowed"], number):
                return None, f"the trunk {where} does not allow VLAN {number}"
        problem = self.vlan_problem(device_id, number)
        return (None, problem) if problem else (number, "")

    def egress(self, device_id, port, number):
        """(True, tag or None) if a frame of this VLAN may leave the port, else (False, why)."""
        item, where = self.settings(device_id, port), f"{self.name(device_id)} {port}"
        if item["mode"] == "access":
            if item["vlan"] != number:
                return False, f"{where} belongs to VLAN {item['vlan']}"
            tag = None
        else:
            if not vlan.allows(item["allowed"], number):
                return False, f"the trunk {where} does not allow VLAN {number}"
            tag = None if item["native"] == number else number
        problem = self.vlan_problem(device_id, number)
        return (False, problem) if problem else (True, tag)

    def uses_vlans(self):
        return any(len(d.get("vlans", [])) > 1 or any(i.get("mode") == "trunk" for i in d["interfaces"])
                   or d.get("subinterfaces") or d.get("svis")
                   for d in self.document["devices"])

    # --- layer 3 interfaces --------------------------------------------------------
    def l3(self, device_id):
        """Every interface that can hold an address: physical, subinterface or SVI."""
        if device_id in self._l3:
            return self._l3[device_id]
        device, kind, out = self.devices[device_id], self.kind(device_id), {}
        for item in device["interfaces"]:
            if not kind.bridges or item.get("routed"):
                out[item["name"]] = {"name": item["name"], "kind": "phys", "port": item["name"], "vlan": None,
                                     "ip": item.get("ip", ""), "prefix": item.get("prefix"), "mac": item["mac"]}
        for sub in device.get("subinterfaces", []):
            name = f"{sub['parent']}.{sub['number']}"
            out[name] = {"name": name, "kind": "sub", "port": sub["parent"], "vlan": sub["vlan"],
                         "native": sub["native"], "enabled": sub["enabled"], "ip": sub["ip"],
                         "prefix": sub["prefix"], "mac": self.interfaces[(device_id, sub["parent"])]["mac"]}
        for svi in device.get("svis", []):
            name = f"Vlan{svi['vlan']}"
            out[name] = {"name": name, "kind": "svi", "port": "", "vlan": svi["vlan"],
                         "enabled": svi["enabled"], "ip": svi["ip"], "prefix": svi["prefix"],
                         "mac": svi_mac(device_id)}
        self._l3[device_id] = out
        return out

    def l3_problem(self, device_id, name):
        """Why a layer 3 interface is down, or "" when it is up."""
        key = (device_id, name)
        if key not in self._problems:
            self._problems[key] = self._l3_problem(device_id, name)
        return self._problems[key]

    def _l3_problem(self, device_id, name):
        item = self.l3(device_id).get(name)
        if item is None:
            return f"{self.name(device_id)} has no interface {name}"
        if item["kind"] == "phys":
            state = self.state(device_id, item["port"])
            return "" if state == UP else f"{name} is {STATE_TEXT[state]}"
        if not self.devices[device_id]["power"]:
            return f"{self.name(device_id)} is powered off"
        if not item["enabled"]:
            return f"{name} is administratively down"
        if item["kind"] == "sub":
            state = self.state(device_id, item["port"])
            if state != UP:
                return f"its parent {item['port']} is {STATE_TEXT[state]}"
            if item["vlan"] is None:
                return f"{name} has no 802.1Q encapsulation configured"
            return ""
        problem = self.vlan_problem(device_id, item["vlan"])
        if problem:
            return problem
        carrying = [n for n in self.live(device_id) if self.egress(device_id, n, item["vlan"])[0]]
        if any(self.forwarding(device_id, n) for n in carrying):
            return ""
        waiting = [n for n in carrying if self.phase(device_id, n) in ("listening", "learning")]
        note = (f". Temporary: Spanning Tree is still converging on {', '.join(waiting)}; "
                "let simulated time pass") if waiting else ""
        return f"no port carrying VLAN {item['vlan']} is up and forwarding{note}"

    def l3_up(self, device_id, name):
        return not self.l3_problem(device_id, name)

    def accept(self, device_id, port, tag):
        """The layer 3 interface of a host or router that takes a frame with this tag."""
        interfaces = self.l3(device_id)
        for item in interfaces.values():
            if item["kind"] == "sub" and item["port"] == port and item["vlan"] is not None:
                if (tag is None and item["native"]) or (tag == item["vlan"] and not item["native"]):
                    return item["name"]
        return port if tag is None and port in interfaces else None

    def addresses(self, device_id):
        """Addresses that answer: those on interfaces that are up."""
        return {i["ip"]: n for n, i in self.l3(device_id).items() if i["ip"] and self.l3_up(device_id, n)}

    def connected(self, device_id):
        for name, item in self.l3(device_id).items():
            if item["ip"] and self.l3_up(device_id, name):
                yield name, ipaddress.IPv4Network(f"{item['ip']}/{item['prefix']}", strict=False)

    def routes(self, device_id):
        """The routing table. Inactive entries are listed with the reason."""
        device, kind = self.devices[device_id], self.kind(device_id)
        connected = list(self.connected(device_id))
        own = self.addresses(device_id)
        table = [{"prefix": str(n), "source": "connected", "iface": port, "next_hop": "",
                  "active": True, "why": ""} for port, n in connected]
        static = [(r["prefix"], r["next_hop"], "static") for r in device.get("routes", [])]
        if not kind.routes and device.get("gateway"):
            static.append(("0.0.0.0/0", device["gateway"], "gateway"))
        for prefix, hop, source in static:
            port = next((p for p, n in connected if ipaddress.IPv4Address(hop) in n and hop not in own), None)
            why = "" if port else f"next hop {hop} is not on a connected network"
            if kind.routes and not self.routes_ip(device_id):
                port, why = None, "IP routing is disabled"
            table.append({"prefix": prefix, "next_hop": hop, "iface": port or "",
                          "source": "default" if prefix == "0.0.0.0/0" else source,
                          "active": port is not None, "why": why})
        return table

    def lookup(self, device_id, destination, only_iface=None):
        """Longest prefix wins; a connected route beats a static one of equal length."""
        target = ipaddress.IPv4Address(destination)
        matches = [r for r in self.routes(device_id)
                   if r["active"] and target in ipaddress.IPv4Network(r["prefix"])
                   and only_iface in (None, r["iface"])]
        return max(matches, key=lambda r: (int(r["prefix"].split("/")[1]), r["source"] == "connected"),
                   default=None)

    def owners(self, ip):
        return [(d["id"], n) for d in self.document["devices"] for n, i in self.l3(d["id"]).items()
                if i["ip"] == ip]

    # --- broadcast reach -------------------------------------------------------------
    def reach(self, device_id, name):
        """Where a broadcast sent from a layer 3 interface goes.

        Returns (endpoints, links used, reasons it was stopped, switch VLANs entered).
        """
        endpoints, links, blocked, visited = set(), set(), [], set()
        waiting = []        # (switch, VLAN, port it came in on)
        item = self.l3(device_id).get(name)
        if item is None or (item["kind"] != "svi" and not self.up(device_id, item["port"])):
            return endpoints, links, blocked, visited

        def arrive(key, tag):
            used, endpoint, stopped, entered = self._landing(key, tag)
            links.update(used)
            if endpoint:
                endpoints.add(endpoint)
            if stopped:
                blocked.append(stopped)
            if entered:
                waiting.append(entered)

        if item["kind"] == "svi":
            waiting.append((device_id, item["vlan"], ""))
        else:
            arrive((device_id, item["port"]),
                   item["vlan"] if item["kind"] == "sub" and not item["native"] else None)
        while waiting:
            switch, number, ingress = waiting.pop()
            if (switch, number) in visited:
                continue
            visited.add((switch, number))
            svi = f"Vlan{number}"
            if (switch, svi) != (device_id, name) and svi in self.l3(switch) and self.l3_up(switch, svi):
                endpoints.add((switch, svi))
            for port, tag, held in self._plan(switch, number):
                if port == ingress:
                    continue
                if held:
                    blocked.append(held)
                else:
                    arrive((switch, port), tag)
        endpoints.discard((device_id, name))
        return endpoints, links, blocked, visited

    def _plan(self, switch, number):
        """What a switch does with a broadcast in a VLAN: [(interface, tag, why it is held back)]."""
        if (switch, number) not in self._plans:
            plan = self._plans[(switch, number)] = []
            for name in self.live(switch):
                ok, result = self.egress(switch, name, number)
                if ok and self.forwarding(switch, name):
                    plan.append((name, result, ""))
                elif ok:
                    plan.append((name, None, f"{self.name(switch)} {name} is {self.phase(switch, name)} (spanning tree)"))
                elif self.settings(switch, name)["mode"] == "trunk":
                    plan.append((name, None, result))
        return self._plans[(switch, number)]

    def _landing(self, key, tag):
        """What a broadcast leaving an interface meets: (cables, endpoint, why it stops, switch VLAN entered)."""
        found = self._landings.get((key, tag))
        if found:
            return found
        other, endpoint, stopped, entered = self.peer(*key), None, "", None
        if not self.is_switch(other[0]):
            taken = self.accept(other[0], other[1], tag)
            endpoint = (other[0], taken) if taken else None
        elif not self.switchport(*other):
            endpoint = other if tag is None else None
        elif not self.forwarding(*other):
            stopped = f"{self.name(other[0])} {other[1]} is {self.phase(*other)} (spanning tree)"
        else:
            number, stopped = self.classify(other[0], other[1], tag)
            entered = (other[0], number, other[1]) if number is not None else None
        found = self._landings[(key, tag)] = (self.cables(*key), endpoint, stopped, entered)
        return found

    def domains(self):
        """Broadcast domains as seen by the layer 3 interfaces in the network."""
        found = {}
        for device in self.document["devices"]:
            for name, item in self.l3(device["id"]).items():
                if not self.l3_up(device["id"], name):
                    continue
                endpoints, links, _, entered = self.reach(device["id"], name)
                members = frozenset(endpoints | {(device["id"], name)})
                if len(members) > 1:
                    domain = found.setdefault(members, {"links": set(), "vlans": set()})
                    domain["links"] |= links
                    domain["vlans"] |= {number for _, number in entered}
        return [{"members": sorted([d, n] for d, n in members), "links": sorted(v["links"]),
                 "vlans": sorted(v["vlans"])} for members, v in sorted(found.items(), key=lambda kv: sorted(kv[0]))]

    def vlan_of(self, device_id, name):
        """The VLAN a layer 3 interface's frames are placed in, or None without a switch."""
        item = self.l3(device_id).get(name)
        if item is None:
            return None
        if item["kind"] in ("sub", "svi"):
            return item["vlan"]
        other = self.peers.get((device_id, item["port"]))
        if other and self.switchport(*other):
            return self.classify(other[0], other[1], None)[0]
        return None

    def layer2_loop_links(self):
        """Cables that close a forwarding loop in some VLAN (nothing is blocking it)."""
        parent = {}

        def root(node):
            while parent.setdefault(node, node) != node:
                parent[node] = parent[parent[node]]
                node = parent[node]
            return node

        closing, seen = [], set()
        for link in self.document["links"]:
            a, b = ((device, self.logical(device, port)) for device, port in (link["a"], link["b"]))
            if a in seen:       # another cable of a port-channel already followed
                continue
            seen |= {a, b}
            if not (self.switchport(*a) and self.switchport(*b) and self.forwarding(*a) and self.forwarding(*b)):
                continue
            edges = set()
            for here, there, flip in ((a, b, False), (b, a, True)):
                for info in self.devices[here[0]]["vlans"]:
                    ok, tag = self.egress(here[0], here[1], info["id"])
                    if ok:
                        number = self.classify(there[0], there[1], tag)[0]
                        if number is not None:
                            ends = ((here[0], info["id"]), (there[0], number))
                            edges.add(ends[::-1] if flip else ends)
            for left, right in edges:
                if root(left) == root(right):
                    closing += [index for index in self.cables(*a) if index not in closing]
                else:
                    parent[root(left)] = root(right)
        return closing
