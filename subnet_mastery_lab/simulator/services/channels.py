"""EtherChannel: which cables form one logical link, and the LACP exchange that leads to it.

To everything above it a port-channel is one interface. Spanning tree, MAC learning, flooding and
filtering see "Po1", never its members. A bundle joins exactly one group on one switch to exactly one
group on another. Anything else is refused, because frames would loop or vanish.
"""

from . import stp

PORT_SPEED = 100            # nominal Mb/s of every port here
COSTS = {1: 19, 2: 12, 3: 9, 4: 8, 5: 7, 6: 6, 7: 5, 8: 5}      # STP cost by bundled members
BUNDLED, STANDALONE, SUSPENDED, ERR_DISABLED, DOWN = "bundled", "standalone", "suspended", "err-disabled", "down"
COMPARED = (("mode", "mode"), ("vlan", "access VLAN"), ("native", "native VLAN"), ("allowed", "allowed VLAN list"))
LACP_PRIORITY = 32768


def name_of(group):
    return f"Po{group}"


def _groups(net):
    """{(device, "Po1"): (port-channel settings, its member interfaces)}, in device and group order."""
    found = {}
    for device_id, device in net.devices.items():
        if not net.is_switch(device_id):
            continue
        members = {}
        for item in device["interfaces"]:
            if "channel" in item and not item.get("routed"):
                members.setdefault(item["channel"]["group"], []).append(item)
        listed = {c["id"]: c for c in device.get("port_channels", ())}
        for number in sorted({*listed, *members}):
            settings = listed.get(number)
            if settings is None:    # as when a document is validated: made from the first member
                settings = {"id": number, "enabled": True,
                            **{k: members[number][0][k] for k in ("mode", "vlan", "native", "allowed", "cost")}}
            found[(device_id, name_of(number))] = (settings, members.get(number, []))
    return found


class _Formation:
    """Works out what becomes of every member, from the surest reason to the last.

    ``verdict`` holds the members that are not bundled, with the reason; ``links`` the port states
    that differ from what cabling and settings alone would give.
    """

    def __init__(self, net):
        from . import network       # the port states; network.py builds on this module

        self.states, self.net, self.groups = network, net, _groups(net)
        self.verdict, self.links, self.partner = {}, {}, {}
        self.ends = {(key[0], item["name"]): (key, item["channel"]["mode"])
                     for key, (_, members) in self.groups.items() for item in members}

    def where(self, key):
        return f"{self.net.name(key[0])} {key[1]}"

    def alive(self, key):
        return key not in self.verdict and key not in self.links and self.net.up(*key)

    def live(self, group):
        return [(group[0], item["name"]) for item in self.groups[group][1] if self.alive((group[0], item["name"]))]

    def stop(self, stopped):
        """Take ports out of use, which the far end sees as a link that is down."""
        for key, state, why, link in stopped:
            self.verdict[key], self.links[key] = (state, why), link
        for key, *_ in stopped:
            far = self.net.peers.get(key)
            if far and far not in self.links and self.net.up(*far):
                self.links[far] = self.states.PEER_DOWN

    def settle(self):
        self.shut()
        self.compare()
        self.guard()
        self.negotiate()

    def shut(self):
        self.stop([((device, item["name"]), DOWN, f"{name} is administratively down", self.states.DISABLED)
                   for (device, name), (settings, members) in self.groups.items() for item in members
                   if not settings["enabled"] and self.net.devices[device]["power"]])

    def compare(self):
        """A member must be set like its port-channel."""
        stopped = []
        for (device, name), (settings, members) in self.groups.items():
            for item in members:
                wrong = "; ".join(f"its {label} is {item[key]} but {name} uses {settings[key]}"
                                  for key, label in COMPARED if item[key] != settings[key])
                if wrong and self.alive((device, item["name"])):
                    stopped.append(((device, item["name"]), SUSPENDED, wrong, self.states.SUSPENDED))
        self.stop(stopped)

    def guard(self):
        """EtherChannel guard: a static channel asks nobody, so a wrong far end shuts it down whole."""
        stopped = []
        for group in self.groups:
            live = [key for key in self.live(group) if self.ends[key][1] == "on"]
            wrong = self._misconfigured(live)
            if wrong:
                stopped += [(key, ERR_DISABLED, f"{wrong} (EtherChannel guard)", self.states.ERR_DISABLED)
                            for key in live]
        self.stop(stopped)

    def _misconfigured(self, live):
        found = {}
        for key in live:
            far = self.net.peers[key]
            if not self.net.switchport(*far):
                return f"{key[1]} is set to on, but {self.where(far)} is not a switch port"
            if far not in self.ends:
                return f"{key[1]} is set to on, but {self.where(far)} is not in a channel"
            group, mode = self.ends[far]
            if mode != "on":
                return f"{key[1]} is set to on, but {self.where(far)} runs LACP ({mode})"
            found[group] = None
        if len(found) > 1:
            return f"its ports end in different channels: {' and '.join(self.where(g) for g in found)}"
        return ""

    def negotiate(self):
        """LACP: a port bundles with the partner of the lowest-numbered port that found one."""
        stopped = []
        for group in self.groups:
            first = None
            for key in self.live(group):
                if self.ends[key][1] == "on":
                    continue
                alone = self._unanswered(key)
                if alone:
                    self.verdict[key] = (STANDALONE, alone)
                    continue
                self.partner[key] = self.net.peers[key]
                partner = self.ends[self.net.peers[key]][0]
                first = first or (key[1], partner)
                if partner != first[1]:
                    stopped.append((key, SUSPENDED, f"its partner is {self.where(partner)}, but {first[0]} "
                                                    f"negotiated with {self.where(first[1])}", self.states.SUSPENDED))
        self.stop(stopped)

    def _unanswered(self, key):
        """Why no LACP partner is heard on a working port, or ""."""
        far = self.net.peers[key]
        if not self.net.switchport(*far):
            return f"{self.where(far)} does not run LACP"
        if far not in self.ends:
            return f"{self.where(far)} is not in a channel, so it sends no LACPDUs"
        if "active" not in (self.ends[key][1], self.ends[far][1]):
            return f"both ends are passive, so neither {self.where(key)} nor {self.where(far)} starts"
        return ""

    def outcome(self, key):
        """(state, why) of one member."""
        if key in self.verdict:
            return self.verdict[key]
        if self.alive(key):
            return BUNDLED, ""
        far = self.net.peers.get(key)
        if key in self.links:
            state = self.links.get(far)
            what = {self.states.SUSPENDED: "suspended", self.states.ERR_DISABLED: "err-disabled"}.get(state, "shut down")
            return DOWN, f"the other end, {self.where(far)}, is {what}"
        return DOWN, self.states.STATE_TEXT[self.net.state(*key)]


def compute(net):
    """(channels, settings of each port-channel, {bundled port: port-channel}, port states that follow)."""
    formation = _Formation(net)
    if not formation.groups:
        return {}, {}, {}, {}
    formation.settle()
    channels, bundled, states, network = {}, {}, formation.links, formation.states
    for (device, name), (settings, items) in formation.groups.items():
        members = []
        for item in items:
            key = (device, item["name"])
            state, why = formation.outcome(key)
            partner = formation.partner.get(key)
            members.append({"port": item["name"], "mode": item["channel"]["mode"], "state": state, "why": why,
                            "partner": list(partner) if partner else None})
        active = [m["port"] for m in members if m["state"] == BUNDLED]
        bundled.update({(device, port): name for port in active})
        peer = formation.ends[net.peers[(device, active[0])]][0] if active else None
        channels[(device, name)] = {
            "group": settings["id"], "name": name,
            "protocol": "" if not members else "static" if members[0]["mode"] == "on" else "lacp",
            "enabled": settings["enabled"], "up": bool(active), "members": members, "active": active,
            "peer": list(peer) if peer else None, "bandwidth": PORT_SPEED * len(active),
            "cost": settings["cost"] or COSTS[min(8, max(1, len(active)))]}
        states[(device, name)] = (
            network.UP if active else network.OFF if not net.devices[device]["power"]
            else network.UNBUNDLED if settings["enabled"] else network.DISABLED)
    return channels, {key: settings for key, (settings, _) in formation.groups.items()}, bundled, states


def pick(active, src_mac, dst_mac):
    """The member one flow uses: the last bytes of its two MAC addresses, XORed, modulo the member count.

    The same pair always takes the same cable, so its frames stay in order.
    """
    return active[(int(src_mac[-2:], 16) ^ int(dst_mac[-2:], 16)) % len(active)]


# --- the LACP exchange --------------------------------------------------------------

UNKNOWN = {"system": "0.00:00:00:00:00:00", "key": 0, "port": "0.0", "state": []}


def _actor(net, key, channel, mode, state):
    return {"system": f"{LACP_PRIORITY}.{stp.bridge_mac(net, key[0])}", "key": channel["group"],
            "port": f"{LACP_PRIORITY}.{stp.port_number(key[1])}",
            "state": (["activity"] if mode == "active" else []) + ["aggregation"] + state}


def exchange(net):
    """Let every LACP port talk until nobody has anything new to say.

    Returns (rounds, heard): each round is a list of (sender, LACPDU), and ``heard`` maps a port to
    the last LACPDU it received. Active ports speak unasked; passive ones only once spoken to.
    """
    ports = {}
    for (device, _), channel in net.channels.items():
        for member in channel["members"]:
            if member["mode"] != "on" and (member["partner"] or member["state"] == STANDALONE):
                ports[(device, member["port"])] = (channel, member)
    heard, said, rounds = {}, {}, []
    while True:
        sent = []
        for key, (channel, member) in ports.items():
            if member["mode"] != "active" and key not in heard:
                continue
            state = []
            if key not in heard:
                state = ["defaulted"]
            elif member["state"] != SUSPENDED:
                state = ["synchronization"]
                if "synchronization" in heard[key]["actor"]["state"]:
                    state += ["collecting", "distributing"]
            actor = _actor(net, key, channel, member["mode"], state)
            if said.get(key) != actor:
                said[key] = actor
                sent.append((key, {"actor": actor, "partner": heard[key]["actor"] if key in heard else UNKNOWN}))
        if not sent:
            return rounds, heard
        rounds.append(sent)
        for key, pdu in sent:
            if net.peers[key] in ports:
                heard[net.peers[key]] = pdu
