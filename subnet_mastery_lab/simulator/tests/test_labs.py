"""Every lab, for many seeds: the start fails and a reference solution passes."""

import unittest

from simulator.services import grading, labs, topology

from .builders import find, interface


def answers(lab):
    return {o["id"]: o["answer"] for o in lab["objectives"] if o["type"] == "question"}


def history(lab):
    return {(o["a"], o["b"]) for o in lab["objectives"] if o["type"] == "ran"}


def grade(lab, document):
    return grading.grade(document, lab["objectives"], answers(lab), history(lab))


class LabTests(unittest.TestCase):
    def test_there_are_eight(self):
        self.assertEqual(len(labs.LABS), 8)

    def test_every_variant_is_solvable_and_reproducible(self):
        for slug, lab in labs.LABS.items():
            for seed in range(60):
                built = lab.build(seed)
                self.assertEqual(built["start"], lab.build(seed)["start"])
                report = grade(built, built["solution"])
                self.assertTrue(report["passed"], (slug, seed, report))
                self.assertGreaterEqual(len(built["hints"]), 3)

    def test_the_starting_point_does_not_already_pass(self):
        for slug, lab in labs.LABS.items():
            for seed in range(60):
                built = lab.build(seed)
                # Nothing answered and nothing run yet.
                self.assertFalse(grading.grade(built["start"], built["objectives"])["passed"], (slug, seed))
                if slug != "arp":  # an observation lab: the network itself already works
                    self.assertFalse(grade(built, built["start"])["passed"], (slug, seed))

    def test_variants_differ(self):
        for lab in labs.LABS.values():
            variants = {(topology.fingerprint(lab.build(s)["start"]), lab.build(s)["brief"]) for s in range(8)}
            self.assertGreater(len(variants), 4, lab.slug)

    def test_other_valid_addresses_are_accepted(self):
        built = labs.LABS["direct"].build(3)
        doc = topology.normalise(built["solution"])
        base = interface(doc, "pc1", "Eth0")["ip"].rsplit(".", 1)[0]
        interface(doc, "pc1", "Eth0")["ip"], interface(doc, "pc2", "Eth0")["ip"] = f"{base}.3", f"{base}.4"
        self.assertTrue(grade(built, doc)["passed"])

    def test_default_routes_are_an_accepted_alternative(self):
        for seed in range(6):
            built = labs.LABS["static"].build(seed)
            doc = topology.normalise(built["solution"])
            for router in ("r1", "r2"):
                find(doc, router)["routes"][0]["prefix"] = "0.0.0.0/0"
            self.assertTrue(grade(built, doc)["passed"], seed)

    def test_router_ports_may_be_swapped(self):
        built = labs.LABS["routing"].build(1)
        doc = topology.normalise(built["solution"])
        first, second = interface(doc, "r1", "Gi0/0"), interface(doc, "r1", "Gi0/1")
        third = interface(doc, "r1", "Gi0/2")
        third["ip"], third["prefix"] = second["ip"], second["prefix"]
        second["ip"], second["prefix"] = "", None
        next(l for l in doc["links"] if l["a"] == ["r1", "Gi0/1"])["a"] = ["r1", "Gi0/2"]
        self.assertTrue(first["ip"])
        self.assertTrue(grade(built, doc)["passed"])

    def test_failures_are_explained_per_objective(self):
        built = labs.LABS["routing"].build(2)
        report = grade(built, built["start"])
        self.assertFalse(report["passed"])
        self.assertTrue(all(o["why"] for o in report["objectives"] if not o["passed"]))

    def test_deleting_a_device_fails_cleanly(self):
        built = labs.LABS["gateway"].build(2)
        doc = topology.normalise(built["solution"])
        doc["devices"] = [d for d in doc["devices"] if d["id"] != "pc3"]
        doc["links"] = [l for l in doc["links"] if "pc3" not in (l["a"][0], l["b"][0])]
        self.assertIn("deleted", str(grade(built, doc)))
