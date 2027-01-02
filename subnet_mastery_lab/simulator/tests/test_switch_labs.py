"""All twenty switching labs: solvable, not already solved, and graded on behaviour."""

from django.test import TestCase

from learning.models import LearnerProfile
from simulator.services import grading, lab_runs, store, topology
from simulator.services.catalogue import ALL_LABS, SWITCH_LABS

from .builders import find, interface
from learning.tests.base import SignedInTestCase as TestCase  # noqa: F811

SEEDS = (1, 2, 3, 11, 42)


def grade(content, document, answers=True):
    given = {o["id"]: o["answer"] for o in content["objectives"] if o["type"] == "question"} if answers else {}
    history = {(o["a"], o["b"]) for o in content["objectives"] if o["type"] == "ran"} if answers else set()
    return grading.grade(document, content["objectives"], given, history)


def failures(report):
    return [(o["text"], o["why"]) for o in report["objectives"] if not o["passed"]]


class Catalogue(TestCase):
    def test_twenty_labs_with_difficulty_and_content(self):
        self.assertEqual(len(SWITCH_LABS), 20)
        self.assertEqual(len([l for l in ALL_LABS.values() if not getattr(l, "cli_only", False)]), 28)
        self.assertEqual({l.difficulty for l in SWITCH_LABS.values()}, {"Beginner", "Intermediate", "Advanced"})
        for lab in SWITCH_LABS.values():
            content = lab.build(5)
            for key in ("brief", "steps", "hints", "objectives", "explanation"):
                self.assertTrue(content[key], f"{lab.slug} {key}")

    def test_every_reference_solution_passes(self):
        for slug, lab in SWITCH_LABS.items():
            for seed in SEEDS:
                with self.subTest(slug=slug, seed=seed):
                    content = lab.build(seed)
                    self.assertEqual(failures(grade(content, content["solution"])), [])

    def test_no_lab_is_complete_at_the_start(self):
        for slug, lab in SWITCH_LABS.items():
            for seed in SEEDS:
                with self.subTest(slug=slug, seed=seed):
                    content = lab.build(seed)
                    self.assertFalse(grade(content, content["start"], answers=False)["passed"])

    def test_builds_are_deterministic_and_valid(self):
        for slug, lab in SWITCH_LABS.items():
            with self.subTest(slug=slug):
                self.assertEqual(lab.build(7), lab.build(7))
                content = lab.build(7)
                self.assertEqual(topology.normalise(content["start"]), content["start"])


class Alternatives(TestCase):
    def test_trunk_on_a_different_port_is_accepted(self):
        content = SWITCH_LABS["sw-trunk"].build(3)
        doc = topology.normalise(content["start"])
        for switch in ("sw1", "sw2"):
            interface(doc, switch, "Port20")["mode"] = "trunk"
        doc["links"].append({"a": ["sw1", "Port20"], "b": ["sw2", "Port20"]})
        self.assertEqual(failures(grade(content, topology.normalise(doc))), [])

    def test_stick_with_another_subinterface_number_and_native_vlan_is_accepted(self):
        content = SWITCH_LABS["sw-stick"].build(3)
        doc = topology.normalise(content["solution"])
        first = find(doc, "r1")["subinterfaces"][0]
        first.update(number=900, native=True)
        interface(doc, "sw1", "Port24")["native"] = first["vlan"]
        self.assertEqual(failures(grade(content, topology.normalise(doc))), [])

    def test_path_cost_solved_from_the_other_side_is_accepted(self):
        content = SWITCH_LABS["sw-costs"].build(2)
        leaf = content["objectives"][1]["a"]
        doc = topology.normalise(content["start"])
        interface(doc, leaf, "Port3" if leaf == "sw3" else "Port1")["cost"] = 39
        self.assertEqual(failures(grade(content, topology.normalise(doc))), [])

    def test_removing_redundancy_fails_the_failover_lab(self):
        content = SWITCH_LABS["sw-failover"].build(2)
        doc = topology.normalise(content["solution"])
        doc["links"] = doc["links"][:-1]
        self.assertFalse(grade(content, topology.normalise(doc))["passed"])

    def test_loop_without_stp_fails(self):
        content = SWITCH_LABS["sw-failover"].build(2)
        doc = topology.normalise(content["solution"])
        for switch in ("sw1", "sw2"):
            find(doc, switch)["stp"]["enabled"] = False
        self.assertFalse(grade(content, topology.normalise(doc))["passed"])


class Runs(TestCase):
    def setUp(self):
        self.learner = LearnerProfile.local()

    def test_a_switching_lab_is_stored_graded_and_schedules_review(self):
        attempt = lab_runs.start(self.learner, "sw-trunk", "independent", seed=4)
        content = lab_runs.built(attempt)
        self.assertEqual(store.load(attempt.topology), lab_runs.handed_out(ALL_LABS[attempt.slug], attempt.seed))
        submission, _ = lab_runs.verify(attempt, content["solution"], {})
        self.assertTrue(submission.passed)
        attempt.refresh_from_db()
        self.assertEqual(attempt.success, "independent")
        self.assertTrue(self.learner.review_schedules.filter(topic="net08").exists())

    def test_reset_restores_the_start(self):
        attempt = lab_runs.start(self.learner, "sw-svi", "guided", seed=4)
        content = lab_runs.built(attempt)
        store.save(attempt.topology, content["solution"])
        lab_runs.reset(attempt)
        self.assertEqual(store.load(attempt.topology), lab_runs.handed_out(ALL_LABS[attempt.slug], attempt.seed))

    def test_lab_page_lists_all_and_starts_one(self):
        page = self.client.get("/simulator/labs/")
        for lab in ALL_LABS.values():
            self.assertContains(page, f'id="lab-{lab.slug}"')
        response = self.client.post("/simulator/labs/sw-enterprise/start/", {"mode": "guided"})
        self.assertContains(self.client.get(response.url), "Enterprise departmental network")

    def test_independent_workspace_hides_diagnostics(self):
        self.client.post("/simulator/labs/sw-trouble/start/", {"mode": "independent"})
        attempt = self.learner.lab_attempts.get()
        content = lab_runs.built(attempt)
        reply = self.client.post(f"/simulator/{attempt.topology_id}/analyse/", {"document": content["start"]},
                                 content_type="application/json").json()
        self.assertIsNone(reply["state"]["diagnostics"])
