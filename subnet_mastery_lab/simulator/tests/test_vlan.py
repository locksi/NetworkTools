"""VLANs, access and trunk ports, 802.1Q tagging and broadcast containment."""

import unittest

from simulator.services import runtime, simulation, topology, vlan
from simulator.services.network import Network
from simulator.services.topology import TopologyError

from .builders import access, build, device, find, host, interface, ping, switch, trunk, two_vlans, vswitch


def tagged_on(events, port, device_id):
    return [e for e in events if e["device"] == device_id and e["egress"] == port and e["peer"]
            and e["pdu"]["tag"]]


class Configuration(unittest.TestCase):
    def test_vlan_ids_from_1_to_4094(self):
        for good in (1, 2, 1005, 4094, "4094"):
            self.assertIsNotNone(vlan.parse_id(good), good)
        for bad in (0, 4095, -1, "ten", "", 1.5, True, "1e3", "12345"):
            self.assertIsNone(vlan.parse_id(bad), bad)

    def test_invalid_vlan_is_rejected_everywhere(self):
        for raw in (vswitch("s1", [4095]), vswitch("s1", [], {"Port1": access(0)}),
                    vswitch("s1", [], {"Port1": trunk(native=5000)}),
                    device("r1", "router", subinterfaces=[{"parent": "Gi0/0", "number": 1, "vlan": 4096}]),
                    device("d1", "l3switch", svis=[{"vlan": 0}])):
            with self.assertRaises(TopologyError):
                build([raw])

    def test_allowed_lists_are_canonical(self):
        self.assertEqual(vlan.parse_list("30-32, 10,11,31"), "10-11,30-32")
        self.assertEqual(vlan.parse_list([20, 10]), "10,20")
        self.assertEqual(vlan.parse_list("all"), "all")
        self.assertEqual(vlan.parse_list(None), "all")
        self.assertEqual(vlan.parse_list("none"), "none")
        for bad in ("10-5", "a", "1,,2", "0", "4000-5000", "10-"):
            self.assertIsNone(vlan.parse_list(bad), bad)
        self.assertTrue(vlan.allows("10,20-30", 25))
        self.assertFalse(vlan.allows("10,20-30", 31))
        self.assertFalse(vlan.allows("none", 1))

    def test_default_vlan_always_exists_and_cannot_be_suspended(self):
        doc = build([switch("s1")])
        self.assertEqual(find(doc, "s1")["vlans"], [{"id": 1, "name": "default", "active": True, "color": ""}])
        doc = build([vswitch("s1", [{"id": 1, "name": "native", "active": False}])])
        self.assertTrue(find(doc, "s1")["vlans"][0]["active"])

    def test_create_name_and_delete_vlans(self):
        doc = build([vswitch("s1", [{"id": 20, "name": "Sales"}, {"id": 10}])])
        self.assertEqual([(v["id"], v["name"]) for v in find(doc, "s1")["vlans"]],
                         [(1, "default"), (10, "VLAN0010"), (20, "Sales")])
        find(doc, "s1")["vlans"] = [v for v in find(doc, "s1")["vlans"] if v["id"] != 20]
        self.assertEqual([v["id"] for v in find(topology.normalise(doc), "s1")["vlans"]], [1, 10])

    def test_duplicates_and_bad_settings_are_rejected(self):
        for raw in (vswitch("s1", [10, 10]), vswitch("s1", [{"id": 10, "name": "bad;name"}]),
                    vswitch("s1", [{"id": 10, "color": "red"}]), vswitch("s1", [], {"Port1": {"mode": "dynamic"}}),
                    vswitch("s1", [], {"Port1": {"cost": 0}}), vswitch("s1", priority=1000),
                    vswitch("s1", [], {"Port1": trunk(allowed="x")})):
            with self.assertRaises(TopologyError):
                build([raw])

    def test_milestone_5_switches_become_access_ports_in_vlan_1(self):
        doc = build([switch("s1")])
        port = interface(doc, "s1", "Port5")
        self.assertEqual((port["mode"], port["vlan"], port["native"], port["allowed"]), ("access", 1, 1, "all"))
        self.assertFalse(find(doc, "s1")["stp"]["enabled"])


class Forwarding(unittest.TestCase):
    def test_same_vlan_communicates_across_a_trunk(self):
        result, _ = ping(two_vlans(), "p1", "10.0.10.3")
        self.assertTrue(result["success"], result["results"])
        result, _ = ping(two_vlans(), "p2", "10.0.20.3")
        self.assertTrue(result["success"])

    def test_different_vlans_are_isolated_even_in_one_subnet(self):
        doc = two_vlans()
        interface(doc, "p2", "Eth0")["ip"] = "10.0.10.2"
        result, _ = ping(doc, "p1", "10.0.10.2")
        self.assertFalse(result["success"])
        self.assertIn("VLAN 10", result["results"][0]["explanation"])
        self.assertIn("VLAN 20", result["results"][0]["explanation"])

    def test_broadcasts_stay_in_their_vlan(self):
        result, _ = ping(two_vlans(), "p1", "10.0.10.3")
        reached = {e["peer"] for e in result["events"] if e["dst_mac"] == "ff:ff:ff:ff:ff:ff" and e["peer"]}
        self.assertIn("p3", reached)
        self.assertFalse(reached & {"p2", "p4"})

    def test_mac_tables_are_per_vlan(self):
        doc = two_vlans()
        _, state = ping(doc, "p1", "10.0.10.3")
        _, state = ping(doc, "p2", "10.0.20.3", state)
        rows = simulation.tables(Network(doc), state)["s1"]["mac"]
        self.assertEqual(sorted((r["vlan"], r["port"]) for r in rows),
                         [(10, "Port1"), (10, "Port24"), (20, "Port2"), (20, "Port24")])

    def test_one_address_can_be_learned_in_two_vlans(self):
        doc = two_vlans(native=10, native_b=20)
        ping_result, state = ping(doc, "p1", "10.0.10.3")
        keys = state["mac"]["s2"]
        self.assertIn(f"20/{interface(doc, 'p1', 'Eth0')['mac']}", keys)

    def test_trunk_tags_non_native_frames_only_on_the_trunk(self):
        result, _ = ping(two_vlans(), "p1", "10.0.10.3")
        self.assertTrue(tagged_on(result["events"], "Port24", "s1"))
        for event in result["events"]:
            if event["peer"] and event["peer"].startswith("p"):
                self.assertIsNone(event["pdu"]["tag"])
        tag = tagged_on(result["events"], "Port24", "s1")[0]["pdu"]["tag"]
        self.assertEqual(tag, {"tpid": "0x8100", "pcp": 0, "dei": 0, "vlan": 10})

    def test_tag_insertion_and_removal_show_before_and_after(self):
        result, _ = ping(two_vlans(), "p1", "10.0.10.3")
        inserted = next(e for e in result["events"] if e["action"] == "tag")
        removed = next(e for e in result["events"] if e["action"] == "untag")
        self.assertEqual((inserted["before"]["tag"], inserted["pdu"]["tag"]["vlan"]), (None, 10))
        self.assertEqual((removed["before"]["tag"]["vlan"], removed["pdu"]["tag"]), (10, None))

    def test_native_vlan_crosses_the_trunk_untagged(self):
        result, _ = ping(two_vlans(native=10), "p1", "10.0.10.3")
        self.assertTrue(result["success"])
        self.assertFalse(tagged_on(result["events"], "Port24", "s1"))

    def test_allowed_list_filters_a_vlan(self):
        doc = two_vlans(allowed="20")
        blocked, _ = ping(doc, "p1", "10.0.10.3")
        self.assertFalse(blocked["success"])
        self.assertIn("does not allow VLAN 10", blocked["results"][0]["explanation"])
        allowed, _ = ping(doc, "p2", "10.0.20.3")
        self.assertTrue(allowed["success"])

    def test_allowed_list_is_checked_on_the_receiving_end_too(self):
        doc = two_vlans(allowed="all", allowed_b="20")
        result, _ = ping(doc, "p1", "10.0.10.3")
        self.assertFalse(result["success"])
        self.assertTrue(any("does not allow VLAN 10" in e["text"] for e in result["events"] if e["device"] == "s2"))

    def test_native_mismatch_moves_frames_between_vlans(self):
        doc = two_vlans(native=10, native_b=20)
        result, _ = ping(doc, "p1", "10.0.10.3")
        self.assertFalse(result["success"])
        interface(doc, "p4", "Eth0")["ip"] = "10.0.10.4"
        leaked, _ = ping(doc, "p1", "10.0.10.4")
        self.assertTrue(leaked["success"], "untagged VLAN 10 frames arrive in the far side's native VLAN 20")

    def test_native_vlan_mismatch_is_diagnosed(self):
        texts = [d["text"] for d in simulation.analyse(two_vlans(native=10, native_b=20))["diagnostics"]]
        self.assertTrue(any("Native VLAN mismatch" in t for t in texts))

    def test_access_to_trunk_mismatch_fails_for_tagged_vlans(self):
        doc = two_vlans()
        interface(doc, "s2", "Port24").update(mode="access", vlan=10)
        doc = topology.normalise(doc)
        self.assertFalse(ping(doc, "p2", "10.0.20.3")[0]["success"])
        self.assertTrue(any("Mode mismatch" in d["text"] for d in simulation.analyse(doc)["diagnostics"]))

    def test_a_port_in_a_missing_vlan_forwards_nothing(self):
        doc = two_vlans()
        interface(doc, "s1", "Port1")["vlan"] = 30
        result, _ = ping(doc, "p1", "10.0.10.3")
        self.assertFalse(result["success"])
        self.assertTrue(any("VLAN 30 does not exist" in e["text"] for e in result["events"]))

    def test_a_suspended_vlan_forwards_nothing(self):
        doc = two_vlans()
        find(doc, "s1")["vlans"][1]["active"] = False
        result, _ = ping(doc, "p1", "10.0.10.3")
        self.assertFalse(result["success"])
        self.assertTrue(any("suspended" in e["text"] for e in result["events"]))

    def test_each_forwarding_decision_has_a_reason(self):
        result, _ = ping(two_vlans(), "p1", "10.0.10.3")
        for event in result["events"]:
            self.assertGreater(len(event["text"]), 15, event)
        actions = {e["action"] for e in result["events"]}
        self.assertTrue({"vlan", "learn", "tag", "untag", "flood", "forward", "filter"} <= actions, actions)

    def test_unknown_unicast_floods_only_within_the_vlan(self):
        doc = two_vlans()
        _, state = ping(doc, "p1", "10.0.10.3")
        state["mac"]["s1"], state["mac"]["s2"] = {}, {}
        result, _ = ping(doc, "p1", "10.0.10.3", state)
        flooded = [e for e in result["events"] if e["action"] == "flood"]
        self.assertTrue(flooded)
        self.assertFalse({e["peer"] for e in flooded} & {"p2", "p4"})

    def test_mac_entries_age_out_per_vlan(self):
        doc = two_vlans()
        _, state = ping(doc, "p1", "10.0.10.3")
        state["time"] += runtime.MAC_AGE
        runtime.expire(state)
        self.assertEqual(state["mac"]["s1"], {})

    def test_changing_a_ports_vlan_forgets_what_was_learned_there(self):
        doc = two_vlans()
        _, state = ping(doc, "p1", "10.0.10.3")
        interface(doc, "s1", "Port1")["vlan"] = 20
        net = Network(doc)
        state = runtime.reconcile(state, net)
        self.assertNotIn("Port1", [e["port"] for e in state["mac"]["s1"].values()])

    def test_broadcast_domains(self):
        domains = simulation.analyse(two_vlans())["domains"]
        members = sorted(sorted(d for d, _ in dom["members"]) for dom in domains)
        self.assertEqual(members, [["p1", "p3"], ["p2", "p4"]])
        self.assertEqual(sorted(tuple(d["vlans"]) for d in domains), [(10,), (20,)])

    def test_flooding_stays_bounded_on_a_large_vlan(self):
        doc = build([vswitch("s1")] + [host(f"h{i}", f"10.1.0.{i + 1}/24") for i in range(20)],
                    *[(f"h{i}", "s1") for i in range(20)])
        result, _ = ping(doc, "h0", "10.1.0.200")
        self.assertLess(len(result["events"]), 100)


if __name__ == "__main__":
    unittest.main()
