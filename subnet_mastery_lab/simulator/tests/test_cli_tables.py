"""Learned tables, and the command lines of the simulated computers."""

from django.test import SimpleTestCase

from .test_cli_core import Terminal
from .test_cli_switching import configured, pair


class Tables(SimpleTestCase):
    def setUp(self):
        self.switch = Terminal(configured(), "s1")
        self.switch.enter("enable")

    def test_spanning_tree_names_the_root_and_the_ports(self):
        output = self.switch.output("show spanning-tree")
        self.assertIn("Root ID", output)
        self.assertIn("Po1", output)

    def test_mac_table_fills_from_traffic_and_clears(self):
        host = Terminal(self.switch.document, "p1")
        self.assertIn("0% loss", host.output("ping 10.0.0.2"))
        switch = Terminal(self.switch.document, "s1")
        switch.state = host.state
        switch.enter("enable")
        self.assertIn("DYNAMIC", switch.output("show mac address-table"))
        switch.enter("clear mac address-table dynamic")
        self.assertIn("criterion: 0", switch.output("show mac address-table"))


class Computers(SimpleTestCase):
    def test_windows_commands(self):
        host = Terminal(configured(), "p1")
        self.assertIn("10.0.0.1", host.output("ipconfig /all"))
        self.assertIn("Lost = 0", host.output("ping 10.0.0.2"))
        self.assertIn("10.0.0.2", host.output("arp -a"))
        self.assertIn("On-link", host.output("route print"))
        host.enter("arp -d *")
        self.assertIn("No ARP Entries", host.output("arp -a"))
        self.assertIn("ipconfig", host.output("help"))

    def test_linux_commands_change_the_address(self):
        document = pair()
        next(d for d in document["devices"] if d["id"] == "p1")["os"] = "linux"
        host = Terminal(document, "p1")
        self.assertIn("inet 10.0.0.1/24", host.output("ip addr"))
        self.assertEqual(host.enter("ip addr add 10.0.0.9/24 dev eth0")["outcome"], "refused")
        host.enter("ip addr del 10.0.0.1/24 dev eth0", "ip addr add 10.0.0.9/24 dev eth0",
                   "ip route add default via 10.0.0.254")
        self.assertIn("inet 10.0.0.9/24", host.output("ip addr"))
        self.assertIn("default via 10.0.0.254", host.output("ip route"))
        host.enter("ip link set eth0 down")
        self.assertIn("state DOWN", host.output("ip link"))
