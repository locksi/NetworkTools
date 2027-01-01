"""Router-on-a-stick and multilayer switching."""

import unittest

from simulator.services import simulation, topology
from simulator.services.network import Network
from simulator.services.topology import TopologyError

from .builders import (access, build, device, find, host, interface, multilayer, ping, router, stick, sub,
                       svi, trunk, vswitch)


def explain(doc, source, destination):
    result, _ = ping(doc, source, destination)
    return result["success"], result["results"][0]["explanation"]


class RouterOnAStick(unittest.TestCase):
    def test_routing_between_three_vlans(self):
        doc = stick()
        for a, b in ((10, 20), (20, 30), (30, 10)):
            ok, why = explain(doc, f"p{a}", f"192.168.{b}.10")
            self.assertTrue(ok, why)

    def test_connected_routes_per_subinterface(self):
        routes = {(r["prefix"], r["iface"]) for r in Network(stick()).routes("r1")}
        self.assertEqual(routes, {("192.168.10.0/24", "Gi0/0.10"), ("192.168.20.0/24", "Gi0/0.20"),
                                  ("192.168.30.0/24", "Gi0/0.30")})

    def test_the_frame_is_retagged_and_rewritten_by_the_router(self):
        result, _ = ping(stick(), "p10", "192.168.20.10")
        arrived = next(e for e in result["events"] if e["action"] == "untag" and e["device"] == "r1"
                       and e["protocol"] == "ICMP")
        self.assertEqual(arrived["before"]["tag"]["vlan"], 10)
        routed = next(e for e in result["events"] if e["device"] == "r1" and e["before"] and e["peer"]
                      and e["protocol"] == "ICMP")
        self.assertEqual(routed["pdu"]["tag"]["vlan"], 20)
        self.assertNotEqual(routed["pdu"]["src_mac"], routed["before"]["src_mac"])
        self.assertEqual(routed["pdu"]["ip"]["ttl"], routed["before"]["ip"]["ttl"] - 1)
        self.assertEqual(routed["pdu"]["ip"]["src"], routed["before"]["ip"]["src"])

    def test_arp_is_resolved_separately_in_each_vlan(self):
        _, state = ping(stick(), "p10", "192.168.20.10")
        cache = state["arp"]["r1"]
        self.assertEqual(cache["192.168.10.10"]["port"], "Gi0/0.10")
        self.assertEqual(cache["192.168.20.10"]["port"], "Gi0/0.20")

    def test_native_vlan_subinterface_uses_untagged_frames(self):
        doc = stick(native_vlan=10)
        ok, why = explain(doc, "p10", "192.168.20.10")
        self.assertTrue(ok, why)
        interface(doc, "s1", "Port24")["native"] = 1
        ok, _ = explain(doc, "p10", "192.168.20.10")
        self.assertFalse(ok, "the switch now tags VLAN 10 but the router expects it untagged")

    def test_missing_subinterface(self):
        doc = stick()
        find(doc, "r1")["subinterfaces"] = find(doc, "r1")["subinterfaces"][:1]
        ok, why = explain(doc, "p10", "192.168.20.10")
        self.assertFalse(ok)
        self.assertIn("no route", why)

    def test_wrong_encapsulation(self):
        doc = stick()
        find(doc, "r1")["subinterfaces"][1]["vlan"] = 25
        self.assertFalse(explain(doc, "p10", "192.168.20.10")[0])

    def test_no_encapsulation_keeps_the_subinterface_down(self):
        doc = stick()
        find(doc, "r1")["subinterfaces"][1]["vlan"] = None
        problem = simulation.analyse(doc)["l3"]["r1"]["Gi0/0.20"]["problem"]
        self.assertIn("no 802.1Q encapsulation", problem)
        self.assertFalse(explain(doc, "p10", "192.168.20.10")[0])

    def test_switch_port_left_in_access_mode(self):
        doc = stick()
        interface(doc, "s1", "Port24")["mode"] = "access"
        self.assertFalse(explain(doc, "p10", "192.168.20.10")[0])

    def test_parent_down_takes_every_subinterface_down(self):
        doc = stick()
        interface(doc, "r1", "Gi0/0")["enabled"] = False
        problems = [i["problem"] for n, i in simulation.analyse(doc)["l3"]["r1"].items() if "." in n]
        self.assertTrue(all("parent" in p for p in problems))

    def test_subinterfaces_need_distinct_vlans_and_subnets(self):
        for subs in ([sub("Gi0/0", 10), sub("Gi0/0", 11, vlan=10)],
                     [sub("Gi0/0", 10, "10.0.0.1/24"), sub("Gi0/0", 20, "10.0.0.2/24")],
                     [sub("Gi0/0", 10, native=True), sub("Gi0/0", 20, native=True)],
                     [sub("Gi9/9", 10)], [sub("Gi0/0", 10), sub("Gi0/0", 10)]):
            with self.assertRaises(TopologyError):
                build([router("r1", subinterfaces=subs)])

    def test_static_route_beyond_a_stick(self):
        doc = stick()
        doc["devices"] += [router("r2", "10.9.0.2/30", "172.16.0.1/24", routes=[("192.168.0.0/16", "10.9.0.1")]),
                           host("far", "172.16.0.10/24", "172.16.0.1")]
        interface(doc, "r1", "Gi0/1").update(ip="10.9.0.1", prefix=30)
        find(doc, "r1")["routes"] = [{"prefix": "0.0.0.0/0", "next_hop": "10.9.0.2"}]
        doc["links"] += [{"a": ["r1", "Gi0/1"], "b": ["r2", "Gi0/0"]}, {"a": ["r2", "Gi0/1"], "b": ["far", "Eth0"]}]
        doc = topology.normalise(doc)
        ok, why = explain(doc, "p30", "172.16.0.10")
        self.assertTrue(ok, why)


class Multilayer(unittest.TestCase):
    def test_routing_between_svis(self):
        ok, why = explain(multilayer(), "p10", "192.168.20.10")
        self.assertTrue(ok, why)

    def test_disabled_ip_routing(self):
        doc = multilayer(routing=False)
        ok, why = explain(doc, "p10", "192.168.20.10")
        self.assertFalse(ok)
        self.assertIn("IP routing is disabled", why)
        self.assertTrue(explain(doc, "p10", "192.168.10.1")[0], "the SVI itself still answers")
        self.assertTrue(any("IP routing is disabled" in d["text"] for d in simulation.analyse(doc)["diagnostics"]))

    def test_svi_needs_the_vlan_to_exist(self):
        doc = multilayer()
        find(doc, "d1")["vlans"] = [{"id": 10}]
        self.assertIn("does not exist", simulation.analyse(topology.normalise(doc))["l3"]["d1"]["Vlan20"]["problem"])

    def test_svi_needs_an_active_vlan(self):
        doc = multilayer()
        find(doc, "d1")["vlans"][2]["active"] = False
        self.assertIn("suspended", simulation.analyse(doc)["l3"]["d1"]["Vlan20"]["problem"])

    def test_svi_needs_an_up_forwarding_port(self):
        doc = multilayer()
        interface(doc, "p20", "Eth0")["enabled"] = False
        self.assertIn("no port carrying VLAN 20", simulation.analyse(doc)["l3"]["d1"]["Vlan20"]["problem"])
        ok, _ = explain(doc, "p10", "192.168.20.10")
        self.assertFalse(ok)

    def test_an_svi_waiting_for_spanning_tree_is_described_as_temporary(self):
        net = Network(multilayer())
        ports = [(d, p) for d, p in net.interfaces if d == "d1"]
        net.set_phases({port: "listening" for port in ports})
        self.assertIn("Temporary: Spanning Tree is still converging", net.l3_problem("d1", "Vlan20"))
        net.set_phases({port: "blocking" for port in ports})
        self.assertNotIn("Temporary", net.l3_problem("d1", "Vlan20"))
        net.set_phases({})
        self.assertEqual(net.l3_problem("d1", "Vlan20"), "")

    def test_svi_can_be_shut_down(self):
        doc = multilayer(svis=[svi(10, "192.168.10.1/24"), svi(20, "192.168.20.1/24", enabled=False)])
        self.assertIn("administratively down", simulation.analyse(doc)["l3"]["d1"]["Vlan20"]["problem"])

    def test_a_trunk_keeps_an_svi_up(self):
        doc = build([vswitch("d1", (30,), {"Port24": trunk()}, kind="l3switch", svis=[svi(30, "10.3.0.1/24")]),
                     vswitch("s1", (30,), {"Port24": trunk(), "Port1": access(30)}),
                     host("p", "10.3.0.10/24")], ("d1:Port24", "s1:Port24"), ("p", "s1:Port1"))
        self.assertEqual(simulation.analyse(doc)["l3"]["d1"]["Vlan30"]["problem"], "")
        self.assertTrue(explain(doc, "p", "10.3.0.1")[0])

    def test_routed_port_and_default_route(self):
        doc = multilayer(extra_ports={"Port24": {"routed": True, "ip": "10.9.0.1", "prefix": 30}},
                         routes=[("0.0.0.0/0", "10.9.0.2")])
        doc["devices"] += [router("r1", "10.9.0.2/30", "172.16.0.1/24", routes=[("192.168.0.0/16", "10.9.0.1")]),
                           host("far", "172.16.0.10/24", "172.16.0.1")]
        doc["links"] += [{"a": ["d1", "Port24"], "b": ["r1", "Gi0/0"]}, {"a": ["r1", "Gi0/1"], "b": ["far", "Eth0"]}]
        doc = topology.normalise(doc)
        ok, why = explain(doc, "p20", "172.16.0.10")
        self.assertTrue(ok, why)
        sources = {r["source"] for r in Network(doc).routes("d1") if r["active"]}
        self.assertEqual(sources, {"connected", "default"})

    def test_a_routed_port_does_not_switch(self):
        doc = build([vswitch("d1", (), {"Port1": {"routed": True, "ip": "10.0.0.1", "prefix": 24}},
                             kind="l3switch", ip_routing=True),
                     host("a", "10.0.0.2/24"), host("b", "10.0.0.3/24")], ("a", "d1:Port1"), ("b", "d1:Port2"))
        self.assertFalse(explain(doc, "a", "10.0.0.3")[0])

    def test_the_switch_can_ping_and_a_plain_switch_cannot(self):
        self.assertTrue(ping(multilayer(), "d1", "192.168.20.10")[0]["success"])
        with self.assertRaises(TopologyError):
            ping(stick(), "s1", "192.168.10.10")

    def test_svi_and_routed_port_subnets_must_differ(self):
        with self.assertRaises(TopologyError):
            multilayer(svis=[svi(10, "192.168.10.1/24"), svi(20, "192.168.10.2/24")])

    def test_events_show_the_routing_decision_and_ttl(self):
        result, _ = ping(multilayer(), "p10", "192.168.20.10")
        route = next(e for e in result["events"] if e["device"] == "d1" and e["action"] == "route")
        self.assertEqual(route["ttl"], 63)


if __name__ == "__main__":
    unittest.main()
