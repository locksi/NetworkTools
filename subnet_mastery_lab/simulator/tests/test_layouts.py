"""The enterprise layouts: every one works, survives what it claims to, and is drawn readably."""

import copy
import ipaddress
import math
from collections import Counter

from django.test import SimpleTestCase

from simulator.services import configuration, grading, layouts, simulation, topology
from simulator.services.network import Network

SEEDS = (1, 2, 3)


def networks():
    for slug, layout in layouts.LAYOUTS.items():
        for seed in SEEDS:
            yield slug, seed, layout.build(seed)


def connectivity(goals):
    """The plain reach and apart objectives, also those inside a combined one."""
    for goal in goals:
        if goal["type"] == "every":
            yield from connectivity(goal["goals"])
        elif goal["type"] in ("reach", "apart"):
            yield goal


def structure(document):
    """What a layout is made of, without names, numbers or addresses."""
    devices = document["devices"]

    def count(key):
        return sum(len(d.get(key, [])) for d in devices)

    groups = {d["id"]: d["id"] for d in devices}
    for link in document["links"]:
        old, new = groups[link["a"][0]], groups[link["b"][0]]
        groups = {d: new if g == old else g for d, g in groups.items()}
    return (tuple(sorted(Counter(d["type"] for d in devices).items())), len(document["links"]),
            len(set(groups.values())), count("routes"), count("subinterfaces"), count("svis"), count("port_channels"))


def segment_distance(p, a, b):
    length = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2
    along = ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / length
    along = max(0, min(1, along))
    return math.dist(p, (a[0] + along * (b[0] - a[0]), a[1] + along * (b[1] - a[1])))


class Layouts(SimpleTestCase):
    def test_documents_are_valid_stable_and_saved(self):
        for slug, seed, network in networks():
            with self.subTest(slug=slug, seed=seed):
                document = network["document"]
                self.assertEqual(topology.normalise(copy.deepcopy(document)), document)
                for device in document["devices"]:
                    if configuration.has_startup(device):
                        self.assertEqual(configuration.status(device), configuration.SAVED)

    def test_every_goal_holds_from_a_cold_start(self):
        for slug, seed, network in networks():
            report = grading.grade(network["document"], network["goals"])
            for goal in report["objectives"]:
                with self.subTest(slug=slug, seed=seed, goal=goal["text"]):
                    self.assertTrue(goal["passed"], goal["why"])

    def test_no_loop_and_nothing_to_report(self):
        for slug, seed, network in networks():
            with self.subTest(slug=slug, seed=seed):
                seen = simulation.analyse(network["document"])
                self.assertEqual((seen["warnings"], seen["diagnostics"]), ([], []))

    def test_what_is_redundant_may_fail(self):
        for slug, layout in layouts.LAYOUTS.items():
            network = layout.build(1)
            for failure in network["failures"]:
                for document in failed(network["document"], failure):
                    net = Network(document)
                    self.assertEqual(net.layer2_loop_links(), [])
                    for goal in connectivity(network["goals"]):
                        if {goal["a"], goal["b"]} & set(failure["lost"]):
                            continue
                        with self.subTest(slug=slug, failure=failure["text"], goal=goal["text"]):
                            self.assertEqual(grading.evaluate(document, goal, {}, frozenset(), net), (True, ""))

    def test_structures_differ_between_layouts_and_not_between_seeds(self):
        found = {}
        for slug, _, network in networks():
            found.setdefault(slug, set()).add(structure(network["document"]))
        self.assertEqual({slug: len(kinds) for slug, kinds in found.items()}, dict.fromkeys(found, 1))
        self.assertEqual(len(set.union(*found.values())), len(layouts.LAYOUTS))

    def test_seeds_vary_the_addressing_and_repeat_exactly(self):
        for slug, layout in layouts.LAYOUTS.items():
            with self.subTest(slug=slug):
                self.assertEqual(layout.build(7), layout.build(7))
                self.assertGreater(len({str(layout.build(seed)["plan"]) for seed in range(6)}), 3)

    def test_the_plan_covers_every_address(self):
        for slug, seed, network in networks():
            planned = [ipaddress.IPv4Network(row["network"]) for row in network["plan"]]
            net = Network(network["document"])
            for device in net.devices:
                for name, item in net.l3(device).items():
                    if item["ip"]:
                        with self.subTest(slug=slug, seed=seed, device=device, interface=name):
                            self.assertIn(ipaddress.IPv4Interface(f"{item['ip']}/{item['prefix']}").network, planned)

    def test_drawings_are_readable(self):
        for slug, layout in layouts.LAYOUTS.items():
            document = layout.build(1)["document"]
            self.assertTrue(len(document["devices"]) <= topology.MAX_DEVICES)
            self.assertTrue(len(document["links"]) <= topology.MAX_LINKS)
            at = {d["id"]: (d["x"], d["y"]) for d in document["devices"]}
            for one in at:
                for other in at:
                    if one < other:
                        with self.subTest(slug=slug, devices=(one, other)):
                            self.assertGreaterEqual(math.dist(at[one], at[other]), 150)
            for link in document["links"]:
                ends = link["a"][0], link["b"][0]
                for device in set(at) - set(ends):
                    with self.subTest(slug=slug, cable=ends, device=device):
                        self.assertGreater(segment_distance(at[device], at[ends[0]], at[ends[1]]), 50)


def failed(document, failure):
    """The document after each single failure: one cable of ``cut`` gone, or the devices in ``off`` without power."""
    for cable in failure["cut"]:
        links = [link for link in document["links"] if sorted([link["a"], link["b"]]) != sorted(cable)]
        assert len(links) == len(document["links"]) - 1
        yield {**document, "links": links}
    if failure["off"]:
        yield {**document, "devices": [{**d, "power": d["power"] and d["id"] not in failure["off"]}
                                       for d in document["devices"]]}
