"""Traceroute and the Spanning Tree settings commands."""

from django.test import SimpleTestCase

from simulator.services.topology import normalise

from .builders import build, host, router
from .test_cli_core import Terminal
from .test_cli_switching import configured


def routed():
    return build([host("p1", "10.1.0.10/24", "10.1.0.1"), router("r1", "10.1.0.1/24", "10.9.0.1/30"),
                  router("r2", "10.9.0.2/30", "10.2.0.1/24"), host("p2", "10.2.0.10/24", "10.2.0.1")],
                 ("p1", "r1:Gi0/0"), ("r1:Gi0/1", "r2:Gi0/0"), ("r2:Gi0/1", "p2"))


class Trace(SimpleTestCase):
    def test_each_router_on_the_way_is_listed(self):
        terminal = Terminal(routed(), "r1")
        terminal.enter("enable", "configure terminal", "ip route 10.2.0.0 255.255.255.0 10.9.0.2", "end")
        second = Terminal(terminal.document, "r2")
        second.enter("enable", "configure terminal", "ip route 10.1.0.0 255.255.255.0 10.9.0.1", "end")
        client = Terminal(second.document, "p1")
        output = client.output("tracert 10.2.0.10")
        for address in ("10.1.0.1", "10.9.0.2", "10.2.0.10"):
            self.assertIn(address, output)
        self.assertEqual([h["ttl"] for h in client.last.runs[0]["result"]["hops"]], [1, 2, 3])


class SpanningSettings(SimpleTestCase):
    def test_priority_moves_the_root(self):
        terminal = Terminal(configured(), "s2")
        terminal.enter("enable", "configure terminal", "spanning-tree vlan 1-4094 priority 4096")
        self.assertIn("This bridge is the root", terminal.output("do show spanning-tree"))
        self.assertEqual(terminal.enter("spanning-tree vlan 1 priority 5000")["outcome"], "value")
        normalise(terminal.document)
