"""IEEE 802.1D: election, tie-breaking, port roles, convergence and recovery."""

import unittest

from simulator.services import runtime, simulation, stp, topology
from simulator.services.network import Network

from .builders import build, find, host, interface, ping, triangle, vswitch


def roles(doc):
    return {f"{d}/{p}": r for (d, p), r in Network(doc).stp["roles"].items() if r != stp.EDGE}


def root(doc):
    return next(d for d, info in Network(doc).stp["bridges"].items() if info["is_root"])


def lowest_mac(doc, ids):
    net = Network(doc)
    return min(ids, key=lambda d: stp.bridge_mac(net, d))


def converge(doc, state, seconds):
    state = dict(state, time=state["time"] + seconds)
    net = Network(doc)
    state = runtime.reconcile(state, net)
    return state, net


class Election(unittest.TestCase):
    def test_lowest_priority_wins(self):
        for winner in (0, 1, 2):
            priorities = [32768] * 3
            priorities[winner] = 4096
            self.assertEqual(root(triangle(tuple(priorities))), f"s{winner + 1}")

    def test_equal_priority_lowest_mac_wins(self):
        doc = triangle()
        self.assertEqual(root(doc), lowest_mac(doc, ["s1", "s2", "s3"]))

    def test_root_ports_are_all_designated(self):
        doc = triangle((4096, 32768, 32768))
        self.assertEqual({v for k, v in roles(doc).items() if k.startswith("s1/")}, {stp.DESIGNATED})

    def test_each_other_switch_has_one_root_port_towards_the_root(self):
        result = roles(triangle((4096, 32768, 32768)))
        self.assertEqual(result["s2/Port1"], stp.ROOT)
        self.assertEqual(result["s3/Port3"], stp.ROOT)

    def test_one_port_of_the_triangle_blocks_by_bridge_id(self):
        doc = triangle((4096, 8192, 12288))
        result = roles(doc)
        self.assertEqual((result["s2/Port2"], result["s3/Port2"]), (stp.DESIGNATED, stp.BLOCKED))
        self.assertEqual(list(result.values()).count(stp.BLOCKED), 1)

    def test_port_cost_changes_the_root_port(self):
        doc = triangle((4096, 8192, 12288), costs={("s3", "Port3"): 100})
        result = roles(doc)
        self.assertEqual((result["s3/Port2"], result["s3/Port3"]), (stp.ROOT, stp.BLOCKED))
        self.assertEqual(Network(doc).stp["bridges"]["s3"]["cost"], 38)

    def test_sender_port_id_breaks_the_last_tie(self):
        doc = build([vswitch("a", stp=True, priority=4096), vswitch("b", stp=True)],
                    ("a:Port1", "b:Port5"), ("a:Port2", "b:Port4"))
        result = roles(doc)
        self.assertEqual((result["b/Port5"], result["b/Port4"]), (stp.ROOT, stp.BLOCKED))

    def test_a_cable_looped_to_the_same_switch_is_impossible_but_a_loop_through_a_dumb_switch_blocks(self):
        doc = build([vswitch("a", stp=True), vswitch("b", stp=False)], ("a:Port1", "b:Port1"), ("a:Port2", "b:Port2"))
        result = roles(doc)
        self.assertEqual(sorted(result.values()), [stp.BLOCKED, stp.DESIGNATED])
        self.assertEqual(Network(doc).layer2_loop_links(), [])

    def test_bpdus_start_with_each_switch_claiming_to_be_root_and_agree_at_the_end(self):
        doc = triangle((4096, 32768, 32768))
        log = Network(doc).stp["bpdus"]
        self.assertEqual(len({b["root"] for b in log if b["round"] == 1}), 3)
        last = max(b["round"] for b in log)
        self.assertEqual(len({b["root"] for b in log if b["round"] == last}), 1)
        events = simulation.bpdus(doc)
        self.assertEqual(events[0]["protocol"], "BPDU")
        self.assertEqual(events[0]["pdu"]["dst_mac"], "01:80:c2:00:00:00")

    def test_disabled_switch_does_not_take_part(self):
        doc = triangle((0, 32768, 32768))
        find(doc, "s1")["power"] = False
        self.assertNotEqual(root(doc), "s1")


class LoopPrevention(unittest.TestCase):
    def test_pings_work_across_a_redundant_triangle(self):
        doc = triangle()
        for a, b in (("p1", "10.0.0.2"), ("p2", "10.0.0.3"), ("p3", "10.0.0.1")):
            result, _ = ping(doc, a, b)
            self.assertTrue(result["success"], result["results"])
            self.assertEqual(result["warning"], "")
            self.assertLess(len(result["events"]), 60)

    def test_a_blocked_port_discards_frames(self):
        result, _ = ping(triangle((4096, 8192, 12288)), "p1", "10.0.0.2")
        self.assertTrue(any("blocking" in e["text"] for e in result["events"] if e["device"] == "s3"))

    def test_without_stp_the_loop_is_detected_and_bounded(self):
        result, _ = ping(triangle(stp=False), "p1", "10.0.0.2")
        self.assertIn("Spanning Tree", result["warning"])
        self.assertEqual(result["events"], [])

    def test_a_blocked_link_is_marked(self):
        analysis = simulation.analyse(triangle((4096, 8192, 12288)))
        self.assertEqual([l["status"] for l in analysis["links"]][:3], ["up", "blocked", "up"])
        port = analysis["stp"]["s3"]["ports"]["Port2"]
        self.assertEqual((port["role"], port["state"]), ("blocked", "blocking"))
        self.assertIn("designated", port["why"])


class Convergence(unittest.TestCase):
    def setUp(self):
        self.doc = triangle((4096, 8192, 12288))
        _, self.state = ping(self.doc, "p1", "10.0.0.3")

    def test_a_new_network_is_already_converged(self):
        self.assertTrue(self.state["mac"])
        self.assertEqual(simulation.analyse(self.doc)["stp"]["s2"]["ports"]["Port1"]["state"], "forwarding")

    def test_listening_learning_forwarding_after_a_direct_failure(self):
        doc = topology.normalise(self.doc)
        doc["links"] = [l for l in doc["links"] if l["a"] != ["s3", "Port3"]]
        state, net = converge(doc, self.state, 0)
        self.assertEqual(net.phase("s3", "Port2"), "listening")
        state, net = converge(doc, state, stp.FORWARD_DELAY)
        self.assertEqual(net.phase("s3", "Port2"), "learning")
        state, net = converge(doc, state, stp.FORWARD_DELAY)
        self.assertEqual(net.phase("s3", "Port2"), "forwarding")

    def test_connectivity_is_lost_then_recovers_over_the_backup_path(self):
        doc = topology.normalise(self.doc)
        doc["links"] = [l for l in doc["links"] if l["a"] != ["s3", "Port3"]]
        early, state = ping(doc, "p1", "10.0.0.3", self.state)
        self.assertFalse(early["success"])
        state["time"] += 2 * stp.FORWARD_DELAY
        later, _ = ping(doc, "p1", "10.0.0.3", state)
        self.assertTrue(later["success"], later["results"])

    def test_indirect_failure_waits_for_max_age_first(self):
        doc = topology.normalise(self.doc)
        doc["links"] = [l for l in doc["links"] if l["a"] != ["s1", "Port1"]]
        state, net = converge(doc, self.state, 0)
        self.assertEqual(net.phase("s3", "Port2"), "blocking")
        state, net = converge(doc, state, stp.MAX_AGE)
        self.assertEqual(net.phase("s3", "Port2"), "listening")

    def test_a_topology_change_flushes_mac_tables(self):
        doc = topology.normalise(self.doc)
        doc["links"] = [l for l in doc["links"] if l["a"] != ["s3", "Port3"]]
        state, _ = converge(doc, self.state, 0)
        self.assertEqual(state["mac"], {})

    def test_ports_to_hosts_never_wait(self):
        doc = triangle()
        doc["links"] = doc["links"][:3]
        doc = topology.normalise(doc)
        state = runtime.reconcile({}, Network(doc))
        full = triangle()
        net = Network(full)
        runtime.reconcile(state, net)
        self.assertEqual(net.phase("s1", "Port10"), "forwarding")

    def test_changing_priority_moves_the_root_and_reconverges(self):
        doc = topology.normalise(self.doc)
        find(doc, "s3")["stp"]["priority"] = 0
        self.assertEqual(root(doc), "s3")
        state, net = converge(doc, self.state, 0)
        self.assertIn("listening", net.phases.values())

    def test_remaining_time_is_reported(self):
        doc = topology.normalise(self.doc)
        doc["links"] = [l for l in doc["links"] if l["a"] != ["s3", "Port3"]]
        ports = simulation.analyse(doc, self.state)["stp"]["s3"]["ports"]
        self.assertEqual(ports["Port2"]["remaining"], 30)


if __name__ == "__main__":
    unittest.main()
