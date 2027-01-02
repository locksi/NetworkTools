"""EtherChannel and LACP: what forms, what is refused, and how traffic uses it."""

import unittest

from simulator.services import runtime, simulation, stp, topology
from simulator.services.network import Network

from .builders import (access, build, channelled, find, host, interface, member, ping, router, svi, trunk, vswitch)

CUT = [["s1", "Port1"], ["s2", "Port1"]]


def states(doc, device="s1", name="Po1"):
    return {m["port"]: m["state"] for m in Network(doc).channels[(device, name)]["members"]}


def why(doc, device="s1", name="Po1"):
    return " / ".join(m["why"] for m in Network(doc).channels[(device, name)]["members"])


def crossings(result, a="s1", b="s2"):
    return [e for e in result["events"] if e["device"] == a and e["peer"] == b]


def unplug(doc, *ends):
    doc["links"] = [l for l in doc["links"] if sorted([l["a"], l["b"]]) != sorted(ends)]
    return doc


class Formation(unittest.TestCase):
    def test_modes_that_bundle(self):
        for near, far, protocol in (("on", "on", "static"), ("active", "active", "lacp"),
                                    ("active", "passive", "lacp"), ("passive", "active", "lacp")):
            channel = Network(channelled(near=near, far=far)).channels[("s1", "Po1")]
            self.assertEqual((channel["protocol"], channel["up"], channel["active"], channel["peer"]),
                             (protocol, True, ["Port1", "Port2"], ["s2", "Po1"]), (near, far))
            self.assertEqual((channel["bandwidth"], channel["cost"]), (200, 12))

    def test_group_numbers_may_differ_at_the_two_ends(self):
        doc = channelled(far=None, far_ports={"Port1": member(7, **trunk()), "Port2": member(7, **trunk())})
        self.assertEqual(Network(doc).channels[("s1", "Po1")]["peer"], ["s2", "Po7"])

    def test_passive_on_both_ends_stays_standalone_and_spanning_tree_blocks_one(self):
        doc = channelled(near="passive", far="passive")
        self.assertEqual(set(states(doc).values()), {"standalone"})
        self.assertIn("passive", why(doc))
        roles = Network(doc).stp["roles"]
        self.assertEqual([r for (d, p), r in roles.items() if p in ("Port1", "Port2")].count(stp.BLOCKED), 1)
        self.assertTrue(ping(doc, "a1", "10.0.0.101")[0]["success"])

    def test_lacp_towards_a_port_outside_a_channel_is_standalone(self):
        doc = channelled(far=None)
        self.assertEqual(set(states(doc).values()), {"standalone"})
        self.assertNotIn(("s2", "Po1"), Network(doc).channels)
        self.assertTrue(simulation.analyse(channelled(far=None, stp=False))["warnings"], "two loose cables are a loop")

    def test_static_against_lacp_is_err_disabled_and_the_far_end_goes_down(self):
        for far in ("active", "passive"):
            doc = channelled(near="on", far=far)
            self.assertEqual(set(states(doc).values()), {"err-disabled"})
            self.assertIn(f"LACP ({far})", why(doc))
            self.assertEqual(set(states(doc, "s2").values()), {"down"})
            links = simulation.analyse(doc)["links"][:2]
            self.assertEqual({(l["status"], l["member"], l["channel"]) for l in links}, {("down", "err-disabled", "Po1")})
            self.assertFalse(ping(doc, "a1", "10.0.0.101")[0]["success"])

    def test_static_towards_an_ordinary_port_a_host_or_a_router_is_err_disabled(self):
        self.assertEqual(set(states(channelled(near="on", far=None)).values()), {"err-disabled"})
        for end in (host("x", "10.0.0.1/24"), router("x", "10.0.0.1/24")):
            doc = build([vswitch("s1", ports={"Port1": member(1, "on")}), end], ("s1:Port1", "x"))
            self.assertEqual(states(doc), {"Port1": "err-disabled"})
            self.assertEqual(Network(doc).state("x", doc["links"][0]["b"][1]), "peer-down")

    def test_lacp_towards_a_host_is_standalone_and_works(self):
        doc = build([vswitch("s1", ports={"Port1": member(1)}), host("x", "10.0.0.1/24"), host("y", "10.0.0.2/24")],
                    ("s1:Port1", "x"), ("s1:Port2", "y"))
        self.assertEqual(states(doc), {"Port1": "standalone"})
        self.assertTrue(ping(doc, "x", "10.0.0.2")[0]["success"])

    def three(self, mode):
        pair = {"Port1": member(1, mode), "Port2": member(1, mode)}
        return build([vswitch("s1", ports=pair, stp=True), vswitch("s2", ports=pair, stp=True),
                      vswitch("s3", ports=pair, stp=True)], ("s1:Port1", "s2:Port1"), ("s1:Port2", "s3:Port1"))

    def test_cables_to_different_switches_are_never_aggregated(self):
        lacp = self.three("active")
        self.assertEqual(states(lacp), {"Port1": "bundled", "Port2": "suspended"})
        self.assertIn("S3 Po1", why(lacp))
        self.assertEqual(states(lacp, "s3"), {"Port1": "down", "Port2": "down"})
        static = self.three("on")
        self.assertEqual(set(states(static).values()), {"err-disabled"})
        self.assertFalse(Network(static).channels[("s1", "Po1")]["up"])

    def test_cables_to_two_groups_of_one_switch(self):
        ports = {"Port1": member(1, **trunk()), "Port2": member(2, **trunk())}
        doc = channelled(far=None, far_ports=ports)
        self.assertEqual(states(doc), {"Port1": "bundled", "Port2": "suspended"})
        self.assertEqual(states(doc, "s2", "Po2"), {"Port2": "down"})
        ports = {"Port1": member(1, "on", **trunk()), "Port2": member(2, "on", **trunk())}
        self.assertEqual(set(states(channelled(near="on", far=None, far_ports=ports)).values()), {"err-disabled"})

    def test_a_member_set_differently_is_suspended_and_the_reason_names_the_setting(self):
        for key, value, word in (("mode", "access", "mode"), ("native", 99, "native VLAN"),
                                 ("allowed", "10", "allowed VLAN"), ("vlan", 10, "access VLAN")):
            doc = channelled()
            interface(doc, "s1", "Port2")[key] = value
            self.assertEqual(states(doc), {"Port1": "bundled", "Port2": "suspended"}, key)
            self.assertIn(word, why(doc))
            self.assertEqual(states(doc, "s2"), {"Port1": "bundled", "Port2": "down"})
            link = simulation.analyse(doc)["links"][1]
            self.assertEqual((link["status"], link["member"]), ("down", "suspended"))
            self.assertTrue(ping(doc, "a1", "10.0.0.101")[0]["success"])

    def test_channels_with_different_settings_still_form(self):
        doc = channelled(far=None, far_ports={f"Port{n}": member(1, **trunk(native=10)) for n in (1, 2)})
        self.assertTrue(Network(doc).channels[("s1", "Po1")]["up"])
        self.assertIn("native mismatch", simulation.analyse(doc)["links"][0]["label"])

    def test_shutting_the_port_channel_takes_its_members_down(self):
        doc = channelled()
        find(doc, "s1")["port_channels"][0]["enabled"] = False
        net = Network(doc)
        self.assertEqual(set(states(doc).values()), {"down"})
        self.assertEqual((net.state("s1", "Port1"), net.state("s1", "Po1"), net.state("s2", "Port1")),
                         ("disabled", "disabled", "peer-down"))

    def test_an_empty_port_channel_and_an_unplugged_one(self):
        doc = build([vswitch("s1", port_channels=[{"id": 3}], ports={"Port1": member(4)})])
        net = Network(doc)
        self.assertEqual((net.channels[("s1", "Po3")]["protocol"], net.up("s1", "Po3")), ("", False))
        self.assertEqual(net.channels[("s1", "Po4")]["members"][0]["why"], "no cable")
        self.assertEqual(net.state("s1", "Po4"), "unbundled")


class Logical(unittest.TestCase):
    def test_names_and_ports(self):
        net = Network(channelled())
        self.assertEqual((net.logical("s1", "Port1"), net.logical("s1", "Port11")), ("Po1", "Port11"))
        self.assertEqual((net.ports("s1", "Po1"), net.ports("s1", "Port3")), (["Port1", "Port2"], ["Port3"]))
        names = net.switch_interfaces("s1")
        self.assertIn("Po1", names)
        self.assertNotIn("Port1", names)
        self.assertEqual(net.settings("s1", "Po1")["mode"], "trunk")

    def test_parallel_cables_of_a_channel_are_not_a_loop_even_when_listed_in_both_directions(self):
        doc = channelled(cables=3, stp=False)
        link = doc["links"][1]
        link["a"], link["b"] = link["b"], link["a"]
        self.assertEqual(Network(doc).layer2_loop_links(), [])
        self.assertTrue(ping(doc, "a1", "10.0.0.101")[0]["success"])

    def test_a_channel_closing_a_loop_marks_all_its_cables(self):
        doc = channelled(stp=False, near_ports={"Port5": trunk()}, far_ports={"Port5": trunk()})
        doc["links"].insert(0, {"a": ["s1", "Port5"], "b": ["s2", "Port5"]})
        self.assertEqual(sorted(Network(doc).layer2_loop_links()), [1, 2])

    def test_macs_are_learned_on_the_channel_and_broadcasts_leave_once(self):
        doc = channelled(cables=4)
        result, state = ping(doc, "a1", "10.0.0.101")
        ports = {e["port"] for e in state["mac"]["s2"].values()}
        self.assertEqual(ports, {"Po1", "Port11"})
        broadcast = [e for e in crossings(result) if e["action"] == "flood" and e["protocol"] == "ARP"]
        self.assertEqual(len(broadcast), 1)
        self.assertFalse([e for e in result["events"] if e["device"] == "s2" and e["peer"] == "s1"
                          and e["action"] == "flood"], "nothing comes back on another member")
        self.assertRegex(broadcast[0]["egress"], r"^Port[1-4]$")
        self.assertEqual(broadcast[0]["channel"], "Po1")

    def test_an_svi_stays_up_on_a_channel(self):
        doc = build([vswitch("d1", (30,), {f"Port{n}": member(1, **trunk()) for n in (1, 2)}, kind="l3switch",
                             svis=[svi(30, "10.3.0.1/24")]),
                     vswitch("s2", (30,), {**{f"Port{n}": member(1, **trunk()) for n in (1, 2)}, "Port9": access(30)}),
                     host("p", "10.3.0.10/24")],
                    ("d1:Port1", "s2:Port1"), ("d1:Port2", "s2:Port2"), ("p", "s2:Port9"))
        self.assertEqual(Network(doc).l3_problem("d1", "Vlan30"), "")
        self.assertTrue(ping(doc, "p", "10.3.0.1")[0]["success"])
        self.assertEqual(len(simulation.analyse(doc)["domains"]), 1)


class Flows(unittest.TestCase):
    def used(self, doc, state=None):
        """{(source, target): cables its requests used}, warm caches first."""
        out = {}
        for n in range(1, 7):
            for _ in range(2):
                result, state = ping(doc, f"a{n}", f"10.0.0.{100 + n}", state)
                self.assertTrue(result["success"])
            result, state = ping(doc, f"a{n}", f"10.0.0.{100 + n}", state, count=3)
            out[n] = {e["egress"] for e in crossings(result)}
        return out, state

    def test_one_flow_never_splits_and_several_spread(self):
        used, _ = self.used(channelled(cables=2))
        self.assertTrue(all(len(ports) == 1 for ports in used.values()), used)
        self.assertEqual(set.union(*used.values()), {"Port1", "Port2"})

    def test_the_documented_hash(self):
        net = Network(channelled(cables=3))
        self.assertEqual(net.pick("s1", "Po1", "02:00:00:00:00:05", "02:00:00:00:00:01"), "Port2")
        self.assertEqual(net.pick("s1", "Po1", "02:00:00:00:00:01", "02:00:00:00:00:05"), "Port2")

    def test_flows_move_when_a_member_fails_and_return_with_it(self):
        doc = channelled(cables=2)
        before, state = self.used(doc)
        broken = unplug(topology.normalise(doc), *CUT)
        tables = {k: e["port"] for k, e in runtime.reconcile(state, Network(broken))["mac"]["s1"].items()}
        self.assertIn("Po1", tables.values(), "what was learned on the channel stays")
        during, state = self.used(broken, state)
        self.assertEqual(set.union(*during.values()), {"Port2"})
        after, _ = self.used(doc, state)
        self.assertEqual(after, before)

    def test_an_address_learned_on_a_port_is_forgotten_when_the_port_joins_a_bundle(self):
        loose = channelled(near=None, far=None, cables=1, stp=False)
        _, state = ping(loose, "a1", "10.0.0.101")
        self.assertIn("Port1", [e["port"] for e in state["mac"]["s1"].values()])
        state = runtime.reconcile(state, Network(channelled(cables=1, stp=False)))
        self.assertNotIn("Port1", [e["port"] for e in state["mac"]["s1"].values()])


class SpanningTree(unittest.TestCase):
    def test_cost_by_bundled_members(self):
        for cables, cost in ((1, 19), (2, 12), (3, 9), (4, 8), (5, 7), (6, 6), (7, 5), (8, 5)):
            self.assertEqual(Network(channelled(cables=cables)).stp["costs"][("s1", "Po1")], cost)

    def test_an_explicit_cost_wins_and_suspended_members_do_not_count(self):
        doc = channelled(cables=3)
        interface(doc, "s1", "Port3")["native"] = 99
        self.assertEqual(Network(doc).channels[("s1", "Po1")]["cost"], 12)
        find(doc, "s1")["port_channels"][0]["cost"] = 3
        self.assertEqual(Network(doc).stp["costs"][("s1", "Po1")], 3)

    def test_the_channel_has_one_role_and_its_own_port_number(self):
        analysis = simulation.analyse(channelled())
        ports = analysis["stp"]["s1"]["ports"]
        self.assertEqual(ports["Po1"]["id"], "128.65")
        self.assertNotIn("Port1", ports)
        self.assertEqual({l["status"] for l in analysis["links"][:2]}, {"up"})

    def test_a_channel_is_preferred_to_a_single_cable(self):
        doc = channelled(near_ports={"Port5": trunk()}, far_ports={"Port5": trunk()})
        doc["links"].append({"a": ["s1", "Port5"], "b": ["s2", "Port5"]})
        roles = Network(doc).stp["roles"]
        other = "s2" if Network(doc).stp["bridges"]["s1"]["is_root"] else "s1"
        self.assertEqual((roles[(other, "Po1")], roles[(other, "Port5")]), (stp.ROOT, stp.BLOCKED))

    def test_losing_a_member_restarts_no_timer(self):
        doc = channelled()
        state = runtime.reconcile(None, Network(doc))
        net = Network(unplug(doc, *CUT))
        runtime.reconcile(state, net)
        self.assertTrue(net.forwarding("s1", "Po1"))

    def test_bpdus_cross_one_physical_cable(self):
        event = next(e for e in simulation.bpdus(channelled()) if e["channel"] == "Po1")
        self.assertEqual((event["egress"], event["ingress"]), ("Port1", "Port1"))


class Lacpdus(unittest.TestCase):
    def frames(self, doc):
        return [e for e in simulation.lacpdus(doc) if e["pdu"]]

    def test_active_speaks_first_and_passive_answers(self):
        frames = self.frames(channelled(cables=1, near="passive", far="active"))
        self.assertEqual([e["device"] for e in frames[:2]], ["s2", "s1"])
        self.assertEqual((frames[0]["dst_mac"], frames[0]["pdu"]["ethertype"], frames[0]["protocol"]),
                         ("01:80:c2:00:00:02", "0x8809", "LACP"))
        last = frames[-1]["pdu"]["lacp"]
        self.assertTrue({"synchronization", "collecting", "distributing"} <= set(last["actor"]["state"]))
        self.assertEqual({e["device"]: "activity" in e["pdu"]["lacp"]["actor"]["state"] for e in frames},
                         {"s2": True, "s1": False})

    def test_partner_details_are_those_the_partner_sent(self):
        frames = self.frames(channelled(cables=1))
        said = {e["device"]: e["pdu"]["lacp"]["actor"] for e in frames}
        self.assertEqual(frames[-1]["pdu"]["lacp"]["partner"]["system"],
                         said["s1" if frames[-1]["device"] == "s2" else "s2"]["system"])
        self.assertEqual(frames[0]["pdu"]["lacp"]["partner"]["key"], 0)

    def test_two_passive_ports_say_nothing(self):
        events = simulation.lacpdus(channelled(cables=1, near="passive", far="passive"))
        self.assertFalse([e for e in events if e["pdu"] or e["peer"]])
        self.assertTrue(any("passive" in e["text"] and e["action"] == "silent" for e in events))

    def test_every_port_ends_with_its_state(self):
        doc = channelled()
        interface(doc, "s1", "Port2")["native"] = 99
        ends = {(e["device"], e["egress"]): e["state"] for e in simulation.lacpdus(doc) if e["action"] == "lacp-state"}
        self.assertEqual(ends, {("s1", "Port1"): "bundled", ("s1", "Port2"): "suspended",
                                ("s2", "Port1"): "bundled", ("s2", "Port2"): "down"})

    def test_a_static_channel_sends_none(self):
        self.assertEqual(self.frames(channelled(near="on", far="on")), [])


if __name__ == "__main__":
    unittest.main()
