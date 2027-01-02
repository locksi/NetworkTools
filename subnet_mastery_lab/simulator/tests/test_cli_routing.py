"""IOS-style routing and diagnostic commands, checked against what real devices do and what the engine says."""

from django.test import SimpleTestCase

from simulator.cli import executor, outcomes
from simulator.services import simulation, topology
from simulator.services.network import Network

from .builders import (access, build, find, host, interface, multilayer, router, stick, sub, svi, trunk, two_routers,
                       vswitch)
from .test_cli_core import Terminal


def console(document, device, *lines):
    """A terminal in privileged mode, after ``lines``."""
    t = Terminal(document, device)
    t.enter("enable", *lines)
    return t


def configuring(document, device):
    return console(document, device, "configure terminal")


def edited(document, device, **settings):
    """The same network with settings made the way the editor makes them."""
    find(document, device).update(settings)
    return topology.normalise(document)


def loop():
    return build([host("p1", "10.1.0.10/24", "10.1.0.1"),
                  router("r1", "10.1.0.1/24", "10.9.0.1/30", routes=[("0.0.0.0/0", "10.9.0.2")]),
                  router("r2", "10.9.0.2/30", routes=[("0.0.0.0/0", "10.9.0.1")])],
                 ("p1", "r1:Gi0/0"), ("r1:Gi0/1", "r2:Gi0/0"))


class StaticRoutes(SimpleTestCase):
    def setUp(self):
        self.doc = two_routers()
        find(self.doc, "r1")["routes"] = []
        self.t = configuring(self.doc, "r1")

    def refused(self, line, *expected):
        before = self.t.document
        entry = self.t.enter(line)
        self.assertNotEqual(entry["outcome"], outcomes.OK, line)
        self.assertEqual(self.t.document, before)
        text = "\n".join(entry["output"] + entry["explain"]["points"])
        for part in expected:
            self.assertIn(part, text)
        return entry

    def test_a_route_gives_the_document_the_editor_gives(self):
        entry = self.t.enter("ip route 10.2.0.0 255.255.255.0 10.9.0.2")
        self.assertEqual((entry["outcome"], entry["output"]), ("ok", []))
        self.assertEqual(self.t.document, edited(two_routers(), "r1"))

    def test_the_route_makes_traffic_work(self):
        self.assertIn("(0/5)", self.t.output("do ping 10.2.0.10"))
        self.assertIn("!!!!!\nSuccess rate is 100 percent (5/5)",
                      self.t.output("ip route 10.2.0.0 255.255.255.0 10.9.0.2", "do ping 10.2.0.10"))

    def test_host_bits_get_the_ios_message_and_the_right_network(self):
        entry = self.refused("ip route 10.2.0.10 255.255.255.0 10.9.0.2", "%Inconsistent address and mask",
                             "10.2.0.0 255.255.255.0")
        self.assertEqual(entry["outcome"], outcomes.VALUE)
        self.refused("ip route 10.2.0.0 0.0.0.0 10.9.0.2", "%Inconsistent address and mask", "default route")

    def test_wildcard_masks_and_slashes_are_recognised(self):
        self.refused("ip route 10.2.0.0 0.0.0.255 10.9.0.2", "wildcard mask", "255.255.255.0")
        self.refused("ip route 10.2.0.0 /24 10.9.0.2", "dotted form")
        self.refused("ip route 10.2.0.0/24 10.9.0.2", "separately")
        self.refused("ip route 10.2.0.0 255.0.255.0 10.9.0.2", "gap")

    def test_the_next_hop_must_be_another_device(self):
        self.refused("ip route 10.2.0.0 255.255.255.0 10.9.0.1", "%Invalid next hop address (it's this router)")

    def test_destinations_that_are_never_routed(self):
        for line in ("ip route 224.0.0.0 240.0.0.0 10.9.0.2", "ip route 127.0.0.0 255.0.0.0 10.9.0.2"):
            self.refused(line, "%Invalid destination prefix")

    def test_incomplete(self):
        self.assertEqual(self.refused("ip route 10.2.0.0 255.255.255.0")["outcome"], outcomes.INCOMPLETE)

    def test_removing_one_next_hop_or_all_of_them(self):
        two = ("ip route 10.2.0.0 255.255.255.0 10.9.0.2", "ip route 10.2.0.0 255.255.255.0 10.1.0.7")
        self.t.enter(*two, "no ip route 10.2.0.0 255.255.255.0 10.1.0.7")
        self.assertEqual(self.t.device()["routes"], [{"prefix": "10.2.0.0/24", "next_hop": "10.9.0.2"}])
        self.t.enter(two[1], "no ip route 10.2.0.0 255.255.255.0")
        self.assertEqual(self.t.device()["routes"], [])
        self.refused("no ip route 10.2.0.0 255.255.255.0 10.9.0.2", "%No matching route to delete")

    def test_entering_a_route_twice_keeps_one(self):
        self.t.enter(*["ip route 0.0.0.0 0.0.0.0 10.9.0.2"] * 2)
        self.assertEqual(self.t.device()["routes"], [{"prefix": "0.0.0.0/0", "next_hop": "10.9.0.2"}])

    def test_forms_the_simulator_does_not_have_say_so(self):
        for line in ("ip route 10.2.0.0 255.255.255.0 gi0/1", "ip route 10.2.0.0 255.255.255.0 10.9.0.2 200"):
            self.assertEqual(self.refused(line, "not available in this simulator")["outcome"], outcomes.UNMODELLED)
        rows = "\n".join(executor.helped(self.t.session, self.t.document, "ip route 10.2.0.0 255.255.255.0 "))
        self.assertIn("A.B.C.D", rows)
        self.assertNotIn("GigabitEthernet", rows)

    def test_an_unusable_route_is_kept_and_explained(self):
        entry = self.t.enter("ip route 10.2.0.0 255.255.255.0 172.16.0.1")
        self.assertEqual(entry["outcome"], "ok")
        self.assertIn("not on a connected network", " ".join(entry["explain"]["points"]))
        self.assertEqual(entry["note"], "")

    def test_routing_commands_belong_to_devices_that_route(self):
        t = configuring(build([vswitch("s1")]), "s1")
        for line in ("ip route 10.0.0.0 255.0.0.0 10.9.0.2", "ip routing"):
            self.assertEqual(t.enter(line)["outcome"], outcomes.DEVICE)


class RoutingSwitch(SimpleTestCase):
    def test_ip_routing_connects_the_vlans_of_a_layer_3_switch(self):
        doc = multilayer(routing=False)
        t = configuring(doc, "d1")
        self.assertFalse(simulation.ping(t.document, None, "p10", "192.168.20.10")[0]["success"])
        t.enter("ip routing")
        self.assertEqual(t.document, multilayer(routing=True))
        self.assertTrue(simulation.ping(t.document, None, "p10", "192.168.20.10")[0]["success"])
        t.enter("no ip routing")
        self.assertEqual(t.document, doc)

    def test_a_router_records_only_that_routing_is_off(self):
        t = configuring(two_routers(), "r1")
        t.enter("no ip routing")
        self.assertIs(t.device()["ip_routing"], False)
        self.assertIn("no ip routing", t.output("do show running-config"))
        t.enter("ip routing")
        self.assertEqual(t.document, two_routers())

    def test_default_gateway_of_a_layer_2_switch(self):
        doc = build([vswitch("s1", svis=[svi(1, "10.0.0.2/24")])])
        t = configuring(doc, "s1")
        t.enter("ip default-gateway 10.0.0.1")
        self.assertEqual(t.document, edited(doc, "s1", gateway="10.0.0.1"))
        self.assertIn("Default gateway is 10.0.0.1", t.output("do show ip route"))
        self.assertEqual(t.enter("no ip default-gateway 10.0.0.9")["outcome"], outcomes.REFUSED)
        t.enter("no ip default-gateway")
        self.assertNotIn("gateway", t.device())

    def test_a_router_is_told_to_use_a_default_route(self):
        entry = configuring(two_routers(), "r1").enter("ip default-gateway 10.9.0.2")
        self.assertEqual(entry["outcome"], outcomes.DEVICE)
        self.assertIn("ip route 0.0.0.0 0.0.0.0 10.9.0.2", entry["explain"]["points"][0])


class Encapsulation(SimpleTestCase):
    def on(self, document, name):
        t = configuring(document, "r1")
        t.session.enter("config-subif", name)
        return t

    def test_it_connects_the_subinterface_to_its_vlan(self):
        doc = stick(subs=[sub("Gi0/0", 10, "192.168.10.1/24"), sub("Gi0/0", 20, "192.168.20.1/24", vlan=None),
                          sub("Gi0/0", 30, "192.168.30.1/24")])
        t = self.on(doc, "Gi0/0.20")
        entry = t.enter("encapsulation dot1Q 20")
        self.assertEqual(t.document, stick())
        self.assertIn("Interface GigabitEthernet0/0.20, changed state to up", "\n".join(entry["log"]))
        self.assertTrue(simulation.ping(t.document, None, "p10", "192.168.20.10")[0]["success"])

    def test_native_and_no(self):
        t = self.on(stick(), "Gi0/0.10")
        t.enter("encapsulation dot1q 10 native")
        self.assertEqual(t.document, stick(subs=[sub("Gi0/0", v, f"192.168.{v}.1/24", native=v == 10)
                                                 for v in (10, 20, 30)]))
        self.assertEqual(t.enter("no encapsulation dot1Q 11")["outcome"], outcomes.REFUSED)
        t.enter("no encapsulation dot1Q")
        item = t.device()["subinterfaces"][0]
        self.assertEqual((item["vlan"], item["native"], item["ip"]), (None, False, "192.168.10.1"))

    def test_a_vlan_can_be_used_once_per_port(self):
        entry = self.on(stick(), "Gi0/0.10").enter("encapsulation dot1Q 20")
        self.assertEqual(entry["outcome"], outcomes.REFUSED)
        self.assertIn("GigabitEthernet0/0.20", "\n".join(entry["output"]))
        entry = self.on(stick(native_vlan=20), "Gi0/0.10").enter("encapsulation dot1Q 10 native")
        self.assertEqual(entry["outcome"], outcomes.REFUSED)

    def test_only_on_a_subinterface_and_only_valid_vlans(self):
        self.assertEqual(configuring(stick(), "r1").enter("encapsulation dot1Q 10")["outcome"], outcomes.MODE)
        self.assertEqual(self.on(stick(), "Gi0/0.10").enter("encapsulation dot1Q 4095")["outcome"], outcomes.VALUE)


class RoutingTable(SimpleTestCase):
    def test_the_ios_layout(self):
        doc = edited(two_routers(), "r1", routes=[{"prefix": p, "next_hop": "10.9.0.2"} for p in
                                                  ("0.0.0.0/0", "10.2.0.0/24", "172.16.4.0/24", "192.168.0.0/16",
                                                   "192.168.7.0/24")])
        self.assertEqual(console(doc, "r1").output("show ip route").split("\n"), [
            "Codes: L - local, C - connected, S - static, * - candidate default", "",
            "Gateway of last resort is 10.9.0.2 to network 0.0.0.0", "",
            "S*    0.0.0.0/0 [1/0] via 10.9.0.2",
            "      10.0.0.0/8 is variably subnetted, 5 subnets, 3 masks",
            "C        10.1.0.0/24 is directly connected, GigabitEthernet0/0",
            "L        10.1.0.1/32 is directly connected, GigabitEthernet0/0",
            "S        10.2.0.0/24 [1/0] via 10.9.0.2",
            "C        10.9.0.0/30 is directly connected, GigabitEthernet0/1",
            "L        10.9.0.1/32 is directly connected, GigabitEthernet0/1",
            "      172.16.0.0/24 is subnetted, 1 subnets",
            "S        172.16.4.0 [1/0] via 10.9.0.2",
            "S     192.168.0.0/16 [1/0] via 10.9.0.2",
            "S     192.168.7.0/24 [1/0] via 10.9.0.2"])

    def test_filters(self):
        t = console(two_routers(), "r1")
        self.assertNotIn("directly connected", t.output("show ip route static"))
        self.assertIn("10.2.0.0/24", t.output("show ip route static"))
        self.assertNotIn(" via ", t.output("show ip route connected"))

    def test_unusable_routes_are_left_out_and_counted_without_a_diagnosis(self):
        doc = two_routers()
        interface(doc, "r1", "Gi0/1")["enabled"] = False
        entry = console(doc, "r1").enter("show ip route")
        text = "\n".join(entry["output"])
        self.assertNotIn("10.2.0.0", text)
        self.assertNotIn("10.9.0.0", text)
        self.assertIn("1 configured route is not in use", entry["note"])
        self.assertNotIn("10.9.0.2", entry["note"])
        self.assertIn("10.9.0.2", " ".join(entry["explain"]["points"]))

    def test_the_route_to_one_address(self):
        t = console(two_routers(), "r1")
        self.assertIn('Routing entry for 10.2.0.0/24\n  Known via "static", distance 1, metric 0',
                      t.output("show ip route 10.2.0.10"))
        self.assertIn("* directly connected, via GigabitEthernet0/0", t.output("show ip route 10.1.0.77"))
        self.assertIn("Routing entry for 10.1.0.1/32", t.output("show ip route 10.1.0.1"))

    def test_the_default_route_is_not_reported_for_an_address_as_on_ios(self):
        t = console(edited(two_routers(), "r1", routes=[{"prefix": "0.0.0.0/0", "next_hop": "10.9.0.2"}]), "r1")
        entry = t.enter("show ip route 8.8.8.8")
        self.assertEqual(entry["output"], ["% Network not in table"])
        self.assertIn("show ip route 0.0.0.0", entry["note"])
        self.assertEqual(t.enter("show ip route 10.77.0.1")["output"], ["% Subnet not in table"])
        self.assertIn("candidate default path", t.output("show ip route 0.0.0.0"))

    def test_the_longest_match_is_the_one_the_engine_uses(self):
        doc = edited(two_routers(), "r1", routes=[
            {"prefix": "10.0.0.0/8", "next_hop": "10.1.0.5"}, {"prefix": "10.2.0.0/16", "next_hop": "10.1.0.6"},
            {"prefix": "10.2.0.0/24", "next_hop": "10.9.0.2"}])
        for address in ("10.2.0.10", "10.2.9.1", "10.200.0.1"):
            hop = Network(doc).lookup("r1", address)["next_hop"]
            self.assertIn(f"* {hop}\n", console(doc, "r1").output(f"show ip route {address}"))

    def test_two_next_hops_are_listed_under_one_network(self):
        doc = edited(two_routers(), "r1", routes=[{"prefix": "10.2.0.0/24", "next_hop": h}
                                                  for h in ("10.9.0.2", "10.1.0.9")])
        entry = console(doc, "r1").enter("show ip route")
        self.assertIn("S        10.2.0.0/24 [1/0] via 10.9.0.2\n                     [1/0] via 10.1.0.9",
                      "\n".join(entry["output"]))
        self.assertIn("uses the first", entry["note"])

    def test_a_connected_network_hides_a_static_route_to_it(self):
        doc = edited(two_routers(), "r1", routes=[{"prefix": "10.1.0.0/24", "next_hop": "10.9.0.2"}])
        self.assertNotIn("10.1.0.0/24 [1/0]", console(doc, "r1").output("show ip route"))

    def test_a_device_that_does_not_route_has_no_table(self):
        text = console(multilayer(routing=False), "d1").output("show ip route")
        self.assertIn("Default gateway is not set", text)
        self.assertNotIn("Codes", text)


class Ping(SimpleTestCase):
    def test_the_ios_wording(self):
        self.assertEqual(console(two_routers(), "r1").output("ping 10.2.0.10").split("\n"), [
            "Type escape sequence to abort.",
            "Sending 5, 100-byte ICMP Echos to 10.2.0.10, timeout is 2 seconds:", "!!!!!",
            "Success rate is 100 percent (5/5)"])

    def test_repeat_is_bounded_and_every_request_is_really_sent(self):
        t = console(two_routers(), "r1")
        self.assertIn("!" * 12 + "\nSuccess rate is 100 percent (12/12)", t.output("ping 10.2.0.10 repeat 12"))
        run = t.last.runs[0]
        self.assertEqual((len(t.last.runs), run["result"]["sent"], run["destination"]), (1, 12, "10.2.0.10"))
        events = run["result"]["events"]
        self.assertEqual([e["n"] for e in events], list(range(1, len(events) + 1)))
        self.assertEqual({e["request"] for e in events}, set(range(1, 13)))
        self.assertEqual(t.enter("ping 10.2.0.10 repeat 21")["outcome"], outcomes.VALUE)

    def test_unreachable_timeout_and_expiry_have_their_own_symbols(self):
        lost = two_routers()
        find(lost, "r2")["interfaces"][1].update(ip="", prefix=None)
        self.assertIn("UUUUU", console(topology.normalise(lost), "r1").output("ping 10.2.0.10"))
        self.assertIn(".....", console(two_routers(), "r1").output("ping 10.1.0.99"))
        self.assertIn("&&&&&", console(loop(), "r1").output("ping 172.16.0.1"))

    def test_no_route_at_all(self):
        entry = console(two_routers(), "r1").enter("ping 8.8.8.8")
        self.assertIn("Success rate is 0 percent (0/5)", entry["output"])
        self.assertIn("no route to 8.8.8.8", " ".join(entry["explain"]["points"]))
        self.assertEqual(entry["note"], "")

    def test_a_source_interface(self):
        t = console(two_routers(), "r1")
        for source in ("gi0/1", "10.9.0.1"):
            self.assertIn("Packet sent with a source address of 10.9.0.1 \n!!!!!",
                          t.output(f"ping 10.2.0.10 source {source}"))
        self.assertIn("(2/2)", t.output("ping 10.2.0.10 source gi0/1 repeat 2"))
        self.assertIn("IP not enabled or interface is down", t.output("ping 10.2.0.10 source gi0/3"))
        self.assertEqual(t.enter("ping 10.2.0.10 source 10.5.5.5")["outcome"], outcomes.VALUE)

    def test_a_loop_of_switches_is_not_reported_as_an_answer(self):
        doc = build([router("r1", "10.0.0.1/24"), vswitch("s1"), vswitch("s2")],
                    ("r1", "s1"), ("s1", "s2"), ("s1", "s2"))
        entry = console(doc, "r1").enter("ping 10.0.0.2")
        self.assertNotIn("Success", "\n".join(entry["output"]))
        self.assertIn("did not send", entry["note"])

    def test_names_are_not_looked_up(self):
        entry = console(two_routers(), "r1").enter("ping server1")
        self.assertEqual(entry["outcome"], outcomes.VALUE)
        self.assertIn("Names are not looked up", entry["explain"]["points"][0])

    def test_pinging_does_not_change_the_configuration(self):
        t = console(two_routers(), "r1")
        t.enter("ping 10.2.0.10")
        self.assertEqual((t.last.changed, t.last.learned, t.document), (False, True, two_routers()))
