"""The simulation engine on its own: no database, no views."""

import unittest

from simulator.services import network, runtime, simulation, topology
from simulator.services.ethernet import BROADCAST
from simulator.services.topology import TopologyError

from .builders import (build, device, find, host, interface, ping, router, switch, two_routers)


def lan(a="192.168.1.10/24", b="192.168.1.20/24"):
    return build([host("p1", a), host("p2", b), host("p3", "192.168.1.30/24"), switch("s1")],
                 ("p1", "s1"), ("p2", "s1"), ("p3", "s1"))


def sends(result, protocol=None, action=None):
    return [e for e in result["events"] if e["peer"] and (protocol is None or e["protocol"] == protocol)
            and (action is None or e["action"] == action)]


class DirectAndSwitched(unittest.TestCase):
    def test_directly_connected_hosts(self):
        doc = build([host("p1", "10.0.0.1/24"), host("p2", "10.0.0.2/24")], ("p1", "p2"))
        result, _ = ping(doc, "p1", "10.0.0.2")
        self.assertTrue(result["success"])
        self.assertEqual([e["protocol"] for e in sends(result)], ["ARP", "ARP", "ICMP", "ICMP"])

    def test_hosts_through_a_switch(self):
        self.assertTrue(ping(lan(), "p1", "192.168.1.20")[0]["success"])

    def test_disconnected_cable(self):
        doc = lan()
        doc["links"] = doc["links"][1:]
        result, _ = ping(doc, "p1", "192.168.1.20")
        self.assertFalse(result["success"])
        self.assertEqual(result["results"][0]["code"], "interface_down")
        self.assertIn("no cable", result["results"][0]["explanation"])

    def test_disabled_interface_at_either_end(self):
        for device_id, code in (("p1", "interface_down"), ("p2", "arp_failed")):
            doc = lan()
            interface(doc, device_id, "Eth0")["enabled"] = False
            result, _ = ping(doc, "p1", "192.168.1.20")
            self.assertEqual(result["results"][0]["code"], code)
            self.assertIn("administratively down", result["results"][0]["explanation"])

    def test_powered_off_device(self):
        doc = lan()
        find(doc, "s1")["power"] = False
        self.assertFalse(ping(doc, "p1", "192.168.1.20")[0]["success"])
        find(doc, "p1")["power"] = False
        self.assertEqual(ping(doc, "p1", "192.168.1.20")[0]["results"][0]["code"], "power_off")

    def test_a_cable_path_alone_is_not_connectivity(self):
        doc = lan(b="192.168.2.20/24")
        result, _ = ping(doc, "p1", "192.168.2.20")
        self.assertEqual(result["results"][0]["code"], "no_gateway")
        self.assertEqual(sends(result), [])
        self.assertIn("no route", result["results"][0]["host_message"])


class Switching(unittest.TestCase):
    def test_learns_source_addresses_on_the_ingress_port(self):
        doc = lan()
        result, state = ping(doc, "p1", "192.168.1.20")
        self.assertEqual(result["before"]["s1"]["mac"], [])
        learned = {e["mac"]: e["port"] for e in result["after"]["s1"]["mac"]}
        self.assertEqual(learned, {interface(doc, "p1", "Eth0")["mac"]: "Port1",
                                   interface(doc, "p2", "Eth0")["mac"]: "Port2"})

    def test_broadcast_floods_everywhere_but_the_ingress_port(self):
        result, _ = ping(lan(), "p1", "192.168.1.20")
        flooded = [e["egress"] for e in sends(result, "ARP", "flood")]
        self.assertEqual(flooded, ["Port2", "Port3"])

    def test_known_unicast_uses_only_the_learned_port(self):
        result, _ = ping(lan(), "p1", "192.168.1.20")
        self.assertEqual(sends(result, "ICMP", "flood"), [])
        self.assertEqual([e["egress"] for e in sends(result, "ICMP", "forward")], ["Port2", "Port1"])

    def test_unknown_unicast_floods_and_excludes_the_ingress_port(self):
        doc = lan()
        _, state = ping(doc, "p1", "192.168.1.20")
        state["mac"]["s1"] = {}  # the switch forgets; the hosts still have each other in ARP
        result, _ = ping(doc, "p1", "192.168.1.20", state)
        first = [e for e in result["events"] if e["action"] == "flood"]
        self.assertEqual([(e["protocol"], e["egress"]) for e in first], [("ICMP", "Port2"), ("ICMP", "Port3")])
        self.assertTrue(result["success"])
        self.assertTrue(any(e["action"] == "ignore" and e["device"] == "p3" for e in result["events"]))

    def test_table_expires_in_simulated_time_and_can_move(self):
        doc = lan()
        _, state = ping(doc, "p1", "192.168.1.20")
        state["time"] += runtime.MAC_AGE
        runtime.expire(state)
        self.assertEqual(state["mac"]["s1"], {})
        _, state = ping(doc, "p1", "192.168.1.20", state)
        doc["links"][0]["b"] = ["s1", "Port9"]  # PC1 moves to another port
        moved = runtime.reconcile(state, network.Network(doc))
        self.assertNotIn("Port1", [e["port"] for e in moved["mac"]["s1"].values()])
        result, _ = ping(doc, "p1", "192.168.1.20", moved)
        self.assertIn("Port9", [e["port"] for e in result["after"]["s1"]["mac"]])


class Arp(unittest.TestCase):
    def test_first_ping_resolves_and_later_ones_use_the_cache(self):
        doc = lan()
        first, state = ping(doc, "p1", "192.168.1.20")
        second, _ = ping(doc, "p1", "192.168.1.20", state)
        self.assertTrue(sends(first, "ARP"))
        self.assertEqual(sends(second, "ARP"), [])

    def test_a_cached_address_that_is_no_longer_reachable_is_explained(self):
        doc = lan()
        _, state = ping(doc, "p1", "192.168.1.20")
        doc["links"] = [l for l in doc["links"] if l["a"][0] != "p2"]
        outcome = ping(doc, "p1", "192.168.1.20", state)[0]["results"][0]
        self.assertFalse(outcome["ok"])
        self.assertIn("cached ARP entry", outcome["explanation"])
        self.assertIn("no cable", outcome["explanation"])

    def test_request_is_a_broadcast_and_stays_in_its_domain(self):
        doc = two_routers()
        result, _ = ping(doc, "p1", "10.2.0.10")
        requests = sends(result, "ARP", "arp-request")
        self.assertTrue(all(e["dst_mac"] == BROADCAST for e in requests))
        self.assertEqual([(e["device"], e["peer"], e["dst_ip"]) for e in requests],
                         [("p1", "r1", "10.1.0.1"), ("r1", "r2", "10.9.0.2"), ("r2", "p2", "10.2.0.10")])

    def test_routers_do_not_forward_broadcasts(self):
        doc = build([host("p1", "10.1.0.10/16"), router("r1", "10.1.0.1/24", "10.1.1.1/24"),
                     host("p2", "10.1.1.10/16")], ("p1", "r1"), ("r1", "p2"))
        result, _ = ping(doc, "p1", "10.1.1.10")
        self.assertEqual(result["results"][0]["code"], "arp_failed")
        self.assertIn("same broadcast domain", result["results"][0]["explanation"])
        self.assertNotIn("p2", [e["peer"] for e in result["events"]])
        self.assertEqual(result["results"][0]["host_message"], "Destination host unreachable.")

    def test_a_remote_destination_is_reached_through_the_gateways_mac(self):
        doc = two_routers()
        result, _ = ping(doc, "p1", "10.2.0.10")
        first = sends(result, "ICMP")[0]
        self.assertEqual((first["dst_mac"], first["dst_ip"]),
                         (interface(doc, "r1", "Gi0/0")["mac"], "10.2.0.10"))


class Routing(unittest.TestCase):
    def test_gateways_and_static_routes_give_connectivity(self):
        result, _ = ping(two_routers(), "p1", "10.2.0.10", count=3)
        self.assertEqual((result["sent"], result["received"]), (3, 3))

    def test_each_hop_rewrites_macs_keeps_addresses_and_decrements_ttl(self):
        result, _ = ping(two_routers(), "p1", "10.2.0.10")
        requests = [e for e in sends(result, "ICMP") if e["dst_ip"] == "10.2.0.10"]
        self.assertEqual([e["ttl"] for e in requests], [64, 63, 62])
        self.assertEqual(len({(e["src_mac"], e["dst_mac"]) for e in requests}), 3)
        self.assertEqual({(e["src_ip"], e["dst_ip"]) for e in requests}, {("10.1.0.10", "10.2.0.10")})

    def test_missing_return_route(self):
        result, _ = ping(two_routers(back_route=False), "p1", "10.2.0.10")
        outcome = result["results"][0]
        self.assertEqual((outcome["code"], outcome["leg"]), ("no_route", "reply"))
        self.assertIn("return path", outcome["explanation"])
        self.assertEqual(outcome["host_message"], "Request timed out.")
        self.assertTrue(ping(two_routers(), "p1", "10.2.0.10")[0]["success"])

    def test_missing_forward_route_reports_unreachable(self):
        doc = two_routers()
        find(doc, "r1")["routes"] = []
        outcome = ping(doc, "p1", "10.2.0.10")[0]["results"][0]
        self.assertEqual((outcome["code"], outcome["leg"]), ("no_route", "request"))
        self.assertEqual(outcome["host_message"], "Reply from 10.1.0.1: destination net unreachable.")

    def test_wrong_or_missing_gateway(self):
        for gateway, code in (("", "no_gateway"), ("10.5.0.1", "gateway_not_local"), ("10.1.0.99", "arp_failed")):
            doc = two_routers()
            find(doc, "p1")["gateway"] = gateway
            self.assertEqual(ping(doc, "p1", "10.2.0.10")[0]["results"][0]["code"], code, gateway)

    def test_longest_prefix_wins(self):
        doc = build([router("r1", "10.0.1.1/24", "10.0.2.1/24", routes=[
            ("0.0.0.0/0", "10.0.1.2"), ("172.16.0.0/16", "10.0.1.3"), ("172.16.5.0/24", "10.0.2.2"),
            ("172.16.5.128/25", "10.0.1.4")]), switch("s1"), switch("s2")], ("r1", "s1"), ("r1", "s2"))
        net = network.Network(doc)
        for destination, hop in (("8.8.8.8", "10.0.1.2"), ("172.16.9.1", "10.0.1.3"),
                                 ("172.16.5.1", "10.0.2.2"), ("172.16.5.200", "10.0.1.4")):
            self.assertEqual(net.lookup("r1", destination)["next_hop"], hop, destination)
        self.assertEqual(net.lookup("r1", "10.0.2.9")["source"], "connected")

    def test_connected_and_static_routes_vanish_with_the_interface(self):
        doc = two_routers()
        interface(doc, "r1", "Gi0/1")["enabled"] = False
        routes = network.Network(doc).routes("r1")
        self.assertEqual([r["prefix"] for r in routes if r["source"] == "connected"], ["10.1.0.0/24"])
        self.assertFalse([r for r in routes if r["source"] == "static"][0]["active"])
        self.assertFalse(ping(doc, "p1", "10.2.0.10")[0]["success"])

    def test_routing_loop_ends_with_ttl_expiry(self):
        doc = build([host("p1", "10.1.0.10/24", "10.1.0.1"),
                     router("r1", "10.1.0.1/24", "10.9.0.1/30", routes=[("0.0.0.0/0", "10.9.0.2")]),
                     router("r2", "10.9.0.2/30", routes=[("0.0.0.0/0", "10.9.0.1")])],
                    ("p1", "r1:Gi0/0"), ("r1:Gi0/1", "r2:Gi0/0"))
        result, _ = ping(doc, "p1", "172.16.0.1")
        outcome = result["results"][0]
        self.assertEqual(outcome["code"], "ttl_expired")
        self.assertIn("TTL expired", outcome["host_message"])
        self.assertLess(len(result["events"]), 400)

    def test_asymmetric_failure_from_a_wrong_mask(self):
        doc = lan(a="192.168.1.10/24", b="192.168.1.200/25")
        outcome = ping(doc, "p1", "192.168.1.200")[0]["results"][0]
        self.assertEqual((outcome["code"], outcome["leg"]), ("no_gateway", "reply"))

    def test_server_source_interface_and_own_address(self):
        doc = build([device("s1", "server", interfaces=[
            {"name": "Eth0", "ip": "10.0.1.5", "prefix": 24}, {"name": "Eth1", "ip": "10.0.2.5", "prefix": 24}]),
            host("p1", "10.0.1.6/24"), host("p2", "10.0.2.6/24")], ("s1", "p1"), ("s1", "p2"))
        self.assertTrue(ping(doc, "s1", "10.0.2.6")[0]["success"])
        self.assertTrue(ping(doc, "s1", "10.0.2.6", iface="Eth1")[0]["success"])
        self.assertFalse(ping(doc, "s1", "10.0.2.6", iface="Eth0")[0]["success"])
        self.assertTrue(ping(doc, "s1", "10.0.1.5")[0]["success"])
        self.assertFalse(ping(doc, "p1", "10.0.2.6")[0]["success"])  # a server does not route


class Safety(unittest.TestCase):
    def test_switching_loop_is_refused_not_run(self):
        doc = build([host("p1", "10.0.0.1/24"), switch("s1"), switch("s2"), switch("s3")],
                    ("p1", "s1"), ("s1", "s2"), ("s2", "s3"), ("s3", "s1"))
        result, _ = ping(doc, "p1", "10.0.0.2")
        self.assertIn("Spanning Tree", result["warning"])
        self.assertEqual((result["events"], result["success"]), ([], False))
        self.assertEqual([l["status"] for l in simulation.analyse(doc)["links"]].count("warning"), 1)

    def test_parallel_cables_between_switches_are_a_loop(self):
        doc = build([switch("s1"), switch("s2")], ("s1", "s2"), ("s1", "s2"))
        self.assertTrue(simulation.analyse(doc)["warnings"])
        interface(doc, "s1", "Port2")["enabled"] = False
        self.assertFalse(simulation.analyse(doc)["warnings"])

    def test_event_limit(self):
        from simulator.services import engine
        original, engine.MAX_EVENTS = engine.MAX_EVENTS, 5
        try:
            result, _ = ping(lan(), "p1", "192.168.1.20", count=3)
        finally:
            engine.MAX_EVENTS = original
        self.assertIn("event limit", result["warning"])
        self.assertEqual(len(result["events"]), 5)

    def test_runs_are_deterministic(self):
        self.assertEqual(ping(two_routers(), "p1", "10.2.0.10"), ping(two_routers(), "p1", "10.2.0.10"))

    def test_bad_requests(self):
        for source, destination, extra in (("zz", "10.0.0.1", {}), ("s1", "192.168.1.10", {}),
                                           ("p1", "nonsense", {}), ("p1", "", {}), ("p1", "224.0.0.1", {}),
                                           ("p1", "192.168.1.20", {"count": 6}),
                                           ("p1", "192.168.1.20", {"iface": "Eth7"})):
            with self.assertRaises(TopologyError, msg=(source, destination, extra)):
                ping(lan(), source, destination, **extra)

    def test_broadcast_destination_is_not_supported(self):
        self.assertEqual(ping(lan(), "p1", "192.168.1.255")[0]["results"][0]["code"], "broadcast")


class Documents(unittest.TestCase):
    def test_malformed_is_rejected_but_misconfiguration_is_kept(self):
        for bad in (host("p1", "300.1.1.1/24"), host("p1", "10.0.0.1/33"), host("p1", "10.0.0.1/255.0.255.0"),
                    host("p1", "10.0.0.0/24"), host("p1", "10.0.0.255/24"), host("p1", "10.0.0.1"),
                    host("p1", "10.0.0.1/24", gateway="gw"), device("p1", "firewall"),
                    device("p1", "pc", name="<b>"), router("r1", "10.0.0.1/24", "10.0.0.2/25"),
                    router("r1", routes=[("10.0.0.5/24", "10.0.0.1")])):
            with self.assertRaises(TopologyError, msg=bad):
                topology.normalise({"devices": [bad]})
        kept = build([host("p1", "10.0.0.1/255.255.255.192", gateway="192.168.9.9")])
        self.assertEqual(find(kept, "p1")["interfaces"][0]["prefix"], 26)

    def test_cable_rules(self):
        two = [host("p1"), host("p2"), switch("s1")]
        for links in ([{"a": ["p1", "Eth0"], "b": ["p1", "Eth0"]}],
                      [{"a": ["p1", "Eth0"], "b": ["s1", "Port1"]}, {"a": ["p1", "Eth0"], "b": ["s1", "Port2"]}],
                      [{"a": ["p1", "Eth0"], "b": ["zz", "Port1"]}],
                      [{"a": ["p1", "Eth9"], "b": ["s1", "Port1"]}], [{"a": ["p1"], "b": ["s1", "Port1"]}]):
            with self.assertRaises(TopologyError, msg=links):
                topology.normalise({"devices": two, "links": links})

    def test_limits_names_and_macs(self):
        with self.assertRaises(TopologyError):
            topology.normalise({"devices": [host(f"p{i}") for i in range(topology.MAX_DEVICES + 1)]})
        with self.assertRaises(TopologyError):
            topology.normalise({"devices": [device("a", "pc", "X"), device("b", "pc", "x")]})
        doc = build([device("a", "pc", ""), device("b", "pc", "PC1")])
        self.assertEqual(sorted(d["name"] for d in doc["devices"]), ["PC1", "PC2"])
        copied = dict(find(doc, "a"), id="c", name="Copy")
        again = topology.normalise({"devices": doc["devices"] + [copied]})
        macs = [i["mac"] for d in again["devices"] for i in d["interfaces"]]
        self.assertEqual(len(macs), len(set(macs)))

    def test_position_does_not_change_the_fingerprint(self):
        doc = lan()
        before = topology.fingerprint(doc)
        doc["devices"][0]["x"] = 500
        self.assertEqual(topology.fingerprint(doc), before)
        find(doc, "p1")["gateway"] = "192.168.1.1"
        self.assertNotEqual(topology.fingerprint(doc), before)
