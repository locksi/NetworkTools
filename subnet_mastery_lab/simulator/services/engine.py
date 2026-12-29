"""The event queue and the record of what happened.

Protocol behaviour lives in ethernet.py, arp.py and ipv4.py. Everything is
synchronous and deterministic: frames are delivered first in, first out.
"""

from collections import deque

from . import arp, ethernet, ipv4

MAX_EVENTS = 1500


class LimitReached(Exception):
    pass


class Simulation:
    def __init__(self, net, state):
        self.net, self.state = net, state
        self.queue, self.events, self.pending = deque(), [], {}
        self.request = 0        # which echo request is being processed
        self.failure = None     # first thing that went wrong for this request
        self.error = None       # ICMP error that actually reached the source
        self.answered = False
        self.source = None
        self.last_hop = None    # (device, port, next hop) of the latest IPv4 frame sent

    def emit(self, device, action, text, *, frame=None, peer=None, egress="", ingress="", learn=None):
        if len(self.events) >= MAX_EVENTS:
            raise LimitReached
        event = {
            "n": len(self.events) + 1, "request": self.request, "device": device, "peer": peer,
            "egress": egress, "ingress": ingress, "action": action, "text": text, "learn": learn,
            "protocol": "", "src_mac": "", "dst_mac": "", "src_ip": "", "dst_ip": "", "ttl": None,
        }
        if frame:
            body = frame["body"]
            event.update(src_mac=frame["src"], dst_mac=frame["dst"],
                         protocol="ARP" if frame["type"] == "arp" else "ICMP")
            if frame["type"] == "arp":
                event.update(src_ip=body["sender_ip"], dst_ip=body["target_ip"])
            else:
                event.update(src_ip=body["src"], dst_ip=body["dst"], ttl=body["ttl"])
        self.events.append(event)

    def fail(self, device, code, text, packet):
        """Note why an echo request or reply went no further. The first cause wins."""
        kind = packet["icmp"]["type"]
        if self.failure or kind not in ("echo-request", "echo-reply"):
            return
        self.failure = {"code": code, "device": device, "text": text,
                        "leg": "reply" if kind == "echo-reply" else "request"}

    def transmit(self, device, port, frame, text, action="send"):
        if not self.net.up(device, port):
            self.emit(device, "drop", f"{self.net.name(device)} {port} is not up, so the frame is discarded.",
                      frame=frame, egress=port)
            return
        peer, ingress = self.net.peers[(device, port)]
        self.emit(device, action, text, frame=frame, peer=peer, egress=port, ingress=ingress)
        self.queue.append((peer, ingress, frame))

    def run(self):
        """Deliver frames until the network is quiet, then give up on unanswered ARP."""
        while True:
            while self.queue:
                device, port, frame = self.queue.popleft()
                if self.net.kind(device).bridges:
                    ethernet.receive(self, device, port, frame)
                elif frame["dst"] not in (ethernet.BROADCAST, self.net.interfaces[(device, port)]["mac"]):
                    self.emit(device, "ignore", f"{self.net.name(device)} ignores a frame addressed to "
                                                "another MAC address.", frame=frame, ingress=port)
                elif frame["type"] == "arp":
                    arp.receive(self, device, port, frame)
                else:
                    ipv4.receive(self, device, port, frame)
            if not self.pending:
                return
            key = next(iter(self.pending))
            arp.give_up(self, key, self.pending.pop(key))
