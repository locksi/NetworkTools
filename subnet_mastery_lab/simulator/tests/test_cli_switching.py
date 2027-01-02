"""VLAN, trunk and EtherChannel commands, judged by what the network then does."""

from django.test import SimpleTestCase

from simulator.services import simulation

from .builders import build, host, vswitch
from .test_cli_core import Terminal


def pair():
    return build([vswitch("s1", (), {}, stp=True), vswitch("s2", (), {}, stp=True),
                  host("p1", "10.0.0.1/24"), host("p2", "10.0.0.2/24")],
                 ("p1", "s1:Port1"), ("p2", "s2:Port1"), ("s1:Port23", "s2:Port23"), ("s1:Port24", "s2:Port24"))


def configured(*extra, mode="active", far="active", allowed=None):
    """Both switches set up with VLAN 10 on Fa0/1 and a trunk channel, from their command lines."""
    document = pair()
    for device, channel in (("s1", mode), ("s2", far)):
        lines = ["enable", "configure terminal", "vlan 10", "name SALES", "interface fa0/1", "switchport mode access",
                 "switchport access vlan 10", "interface range fa0/23 - 24", "switchport mode trunk",
                 f"channel-group 1 mode {channel}", "end"]
        terminal = Terminal(document, device)
        terminal.enter(*lines)
        document = terminal.document
    return document


def reaches(document):
    result, _ = simulation.ping(document, None, "p1", "10.0.0.2")
    return result["success"]


def show(document, device, command):
    terminal = Terminal(document, device)
    terminal.enter("enable")
    return terminal.output(command)


class Vlans(SimpleTestCase):
    def test_commands_configure_a_working_path(self):
        self.assertTrue(reaches(configured()))
        self.assertIn("SALES", show(configured(), "s1", "show vlan brief"))
        self.assertIn("switchport access vlan 10", show(configured(), "s1", "show running-config"))

    def test_a_missing_vlan_is_created_and_said_so(self):
        terminal = Terminal(pair(), "s1")
        terminal.enter("enable", "configure terminal", "interface fa0/2")
        self.assertIn("Creating vlan 20", terminal.output("switchport access vlan 20"))

    def test_vlan_mode_is_kept_and_no_vlan_removes(self):
        terminal = Terminal(pair(), "s1")
        terminal.enter("enable", "configure terminal", "vlan 30")
        self.assertEqual(terminal.prompt, "S1(config-vlan)#")
        terminal.enter("name LAB", "exit", "no vlan 30")
        self.assertNotIn("LAB", show(terminal.document, "s1", "show vlan brief"))
        self.assertEqual(terminal.enter("no vlan 1")["outcome"], "refused")

    def test_allowed_list_is_replaced_added_and_removed(self):
        terminal = Terminal(configured(), "s1")
        terminal.enter("enable", "configure terminal", "interface port-channel 1", "switchport trunk allowed vlan 20")
        self.assertFalse(reaches(terminal.document))
        terminal.enter("switchport trunk allowed vlan add 10")
        self.assertIn("allowed vlan 10,20", show(terminal.document, "s1", "show running-config"))
        self.assertTrue(reaches(terminal.document))
        terminal.enter("switchport trunk allowed vlan remove 10")
        self.assertFalse(reaches(terminal.document))


class Bundles(SimpleTestCase):
    def test_lacp_forms_and_shows_its_partner(self):
        document = configured()
        self.assertIn("Po1(SU)", show(document, "s1", "show etherchannel summary"))
        self.assertIn("Fa0/23(P)", show(document, "s1", "show etherchannel summary"))
        self.assertIn("S2", show(document, "s1", "show lacp neighbor"))

    def test_two_passive_ends_form_nothing(self):
        self.assertIn("Po1(SD)", show(configured(mode="passive", far="passive"), "s1", "show etherchannel summary"))

    def test_static_against_lacp_does_not_bundle(self):
        self.assertIn("Po1(SD)", show(configured(mode="on", far="active"), "s1", "show etherchannel summary"))

    def test_a_routed_command_does_not_apply_to_a_layer_two_switch(self):
        terminal = Terminal(pair(), "s1")
        terminal.enter("enable", "configure terminal", "interface fa0/3")
        self.assertNotEqual(terminal.enter("no switchport")["outcome"], "ok")
