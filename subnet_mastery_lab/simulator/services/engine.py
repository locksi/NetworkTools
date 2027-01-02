"""The event queue and the record of what happened.

Protocol behaviour lives in ethernet.py, arp.py and ipv4.py. Everything is
synchronous and deterministic: frames are delivered first in, first out.
"""

from collections import deque

from . import arp, ethernet, ipv4

MAX_EVENTS = 1500

ICMP_TYPES = {"echo-request": (8, 0), "echo-reply": (0, 0), "time-exceeded": (11, 0)}


class LimitReached(Exception):
    pass


def snapshot(frame):
    """What is actually on the wire, for the packet inspector."""
    body = frame["body"]
    pdu = {"src_mac": frame["src"], "dst_mac": frame["dst"],
           "ethertype": "0x0806" if frame["type"] == "arp" else "0x0800", "tag": None}
    if frame.get("tag") is not None:
        pdu["tag"] = {"tpid": "0x8100", "pcp": 0, "dei": 0, "vlan": frame["tag"]}
    if frame["type"] == "arp":
        pdu["arp"] = dict(body)
    else:
        icmp = body["icmp"]
        kind, code = ICMP_TYPES.get(icmp["type"], (3, 1 if icmp["code"] == "host" else 0))
        pdu["ip"] = {"src": body["src"], "dst": body["dst"], "ttl": body["ttl"], "protocol": "ICMP (1)"}
        pdu["icmp"] = {"type": kind, "code": code, "seq": icmp["seq"], "name": icmp["type"]}
    return pdu


class Simulation:
    def __init__(self, net, state):
        self.net, self.state = net, state
        self.queue, self.events, self.pending = deque(), [], {}
        self.request = 0        # which echo request is being processed
        self.failure = None     # first thing that went wrong for this request
        self.error = None       # ICMP error that actually reached the source
        self.answered = False
        self.source = None
        self.last_hop = None    # (device, interface, next hop) of the latest IPv4 frame sent
        self.vlan_aware = net.uses_vlans()

    def emit(self, device, action, text, *, frame=None, peer=None, egress="", ingress="", learn=None,
             before=None, vlan=None, channel=""):
        if len(self.events) >= MAX_EVENTS:
            raise LimitReached
        event = {
            "n": len(self.events) + 1, "request": self.request, "device": device, "peer": peer,
            "egress": egress, "ingress": ingress, "action": action, "text": text, "learn": learn,
            "protocol": "", "src_mac": "", "dst_mac": "", "src_ip": "", "dst_ip": "", "ttl": None,
            "vlan": vlan, "pdu": None, "before": None, "channel": channel,
        }
        if frame:
            body = frame["body"]
            event.update(src_mac=frame["src"], dst_mac=frame["dst"], pdu=snapshot(frame),
                         protocol="ARP" if frame["type"] == "arp" else "ICMP")
            if vlan is None:
                event["vlan"] = frame.get("vlan")
            if frame["type"] == "arp":
                event.update(src_ip=body["sender_ip"], dst_ip=body["target_ip"])
            else:
                event.update(src_ip=body["src"], dst_ip=body["dst"], ttl=body["ttl"])
        if before:
            event["before"] = snapshot(before)
        self.events.append(event)

    def fail(self, device, code, text, packet):
        """Note why an echo request or reply went no further. The first cause wins."""
        kind = packet["icmp"]["type"]
        if self.failure or kind not in ("echo-request", "echo-reply"):
            return
        self.failure = {"code": code, "device": device, "text": text,
                        "leg": "reply" if kind == "echo-reply" else "request"}

    def transmit(self, device, port, frame, text, action="send", before=None):
        if not self.net.up(device, port):
            self.emit(device, "drop", f"{self.net.name(device)} {port} is not up, so the frame is discarded.",
                      frame=frame, egress=port)
            return
        wire = self.net.pick(device, port, frame["src"], frame["dst"])
        peer, ingress = self.net.peers[(device, wire)]
        channel = port if wire != port else ""
        if channel:
            text += f" This flow uses {wire}, one of the ports of {port}."
        self.emit(device, action, text, frame=frame, peer=peer, egress=wire, ingress=ingress, before=before,
                  channel=channel)
        self.queue.append((peer, ingress, frame))

    def send_frame(self, device, iface, frame, text, action="send", before=None):
        """Send from a layer 3 interface: a port, a tagged subinterface or an SVI."""
        item = self.net.l3(device)[iface]
        if item["kind"] == "svi":
            ethernet.from_svi(self, device, item["vlan"], frame, text, action, before)
            return
        if item["kind"] == "sub" and not item["native"]:
            tagged = dict(frame, tag=item["vlan"])
            self.emit(device, "tag", f"{self.net.name(device)} {iface} adds the 802.1Q tag for VLAN "
                                     f"{item['vlan']}.", frame=tagged, before=frame, egress=item["port"])
            frame = tagged
        self.transmit(device, item["port"], frame, text, action, before)

    def _arrive(self, device, port, frame):
        net = self.net
        if net.is_switch(device) and net.switchport(device, port):
            ethernet.receive(self, device, net.logical(device, port), frame)
            return
        tag = frame.get("tag")
        iface = net.accept(device, port, tag) if not net.is_switch(device) else (port if tag is None else None)
        if iface is None:
            what = (f"a frame tagged for VLAN {tag}: no interface is configured for that VLAN" if tag is not None
                    else "an untagged frame: no interface is configured to receive it")
            self.emit(device, "drop", f"{net.name(device)} {port} discards {what}.", frame=frame, ingress=port)
            return
        if tag is not None:
            plain = dict(frame, tag=None, vlan=tag)
            self.emit(device, "untag", f"{net.name(device)} {iface} removes the tag and takes the VLAN {tag} "
                                       "frame.", frame=plain, before=frame, ingress=port, vlan=tag)
            frame = plain
        self.deliver_to(device, iface, frame)

    def deliver_to(self, device, iface, frame):
        """A frame has reached a layer 3 interface."""
        mine = self.net.l3(device)[iface]["mac"]
        if frame["dst"] not in (ethernet.BROADCAST, mine):
            self.emit(device, "ignore", f"{self.net.name(device)} ignores a frame addressed to another MAC "
                                        "address.", frame=frame, ingress=iface)
        elif frame["type"] == "arp":
            arp.receive(self, device, iface, frame)
        else:
            ipv4.receive(self, device, iface, frame)

    def run(self):
        """Deliver frames until the network is quiet, then give up on unanswered ARP."""
        while True:
            while self.queue:
                self._arrive(*self.queue.popleft())
            if not self.pending:
                return
            key = next(iter(self.pending))
            arp.give_up(self, key, self.pending.pop(key))
