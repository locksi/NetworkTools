"""Troubleshooting scenarios: every fault is real, repairable and recorded."""

from django.test import TestCase

from learning.models import LearnerProfile
from simulator.services import fault_runs, faults, grading, store, topology
from learning.tests.base import SignedInTestCase as TestCase  # noqa: F811

LEVEL_RANGE = {"beginner": (1, 1), "intermediate": (2, 3), "advanced": (4, 6)}


def passes(doc, goals):
    return grading.grade(topology.normalise(doc), goals)["passed"]


class Generation(TestCase):
    def test_both_working_networks_meet_every_requirement(self):
        for doc, goals, _ in (faults.campus(10, 20, 30), faults.branch(40, 50)):
            self.assertTrue(passes(doc, goals))

    def test_all_fourteen_fault_types_exist(self):
        self.assertEqual(len(faults.FAULTS), 14)
        self.assertEqual(set(faults.FAULTS), set(faults.SUITS["campus"]) | set(faults.SUITS["branch"]))

    def test_every_fault_alone_breaks_the_network_and_is_repairable(self):
        for code in faults.FAULTS:
            with self.subTest(code=code):
                scenario = faults.generate("beginner", 5, must_include=code)
                self.assertEqual([f["code"] for f in scenario["faults"]], [code])
                self.assertFalse(passes(scenario["start"], scenario["objectives"]))
                self.assertTrue(passes(scenario["solution"], scenario["objectives"]))

    def test_fault_counts_follow_the_level(self):
        for level, (low, high) in LEVEL_RANGE.items():
            for seed in range(1, 13):
                with self.subTest(level=level, seed=seed):
                    scenario = faults.generate(level, seed)
                    self.assertTrue(low <= len(scenario["faults"]) <= high)
                    self.assertFalse(passes(scenario["start"], scenario["objectives"]))
                    self.assertTrue(passes(scenario["solution"], scenario["objectives"]))

    def test_generation_is_deterministic(self):
        self.assertEqual(faults.generate("advanced", 99), faults.generate("advanced", 99))


class Attempts(TestCase):
    def setUp(self):
        self.learner = LearnerProfile.local()
        self.attempt = fault_runs.start(self.learner, "intermediate", seed=3)
        self.scenario = fault_runs.built(self.attempt)

    def post(self, **body):
        if body.get("action") == "check":
            self.attempt.topology.refresh_from_db()
            body["revision"] = self.attempt.topology.revision
        return self.client.post(f"/simulator/{self.attempt.topology_id}/lab/", body,
                                content_type="application/json").json()

    def test_open_exercise_is_resumed_not_duplicated(self):
        self.assertEqual(fault_runs.start(self.learner, "intermediate").pk, self.attempt.pk)

    def test_faults_are_hidden_while_open(self):
        state = fault_runs.state(self.attempt)
        self.assertEqual((state["worked"], state["hints"]), ([], []))
        page = self.client.get(f"/simulator/{self.attempt.topology_id}/")
        for fault in self.scenario["faults"]:
            self.assertNotContains(page, fault["what"])

    def test_workspace_shows_the_exercise_panel(self):
        page = self.client.get(f"/simulator/{self.attempt.topology_id}/")
        self.assertContains(page, 'data-area="lab"')
        self.assertContains(page, 'data-panel="lab"')
        self.assertEqual(page.context["config"]["lab"]["mode"], "troubleshooting")

    def test_diagnostics_are_withheld(self):
        reply = self.client.post(f"/simulator/{self.attempt.topology_id}/analyse/",
                                 {"document": self.scenario["start"]}, content_type="application/json").json()
        self.assertIsNone(reply["state"]["diagnostics"])

    def test_hints_are_counted(self):
        reply = self.post(action="hint")
        self.assertEqual(len(reply["lab"]["hints"]), 1)
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.hints_used, 1)

    def test_failed_then_solved_is_assisted_and_timed(self):
        self.assertFalse(self.post(action="check", document=self.scenario["start"])["lab"]["passed"])
        self.assertTrue(self.post(action="check", document=self.scenario["solution"])["lab"]["passed"])
        self.attempt.refresh_from_db()
        self.assertEqual((self.attempt.checks, self.attempt.failed_checks), (2, 1))
        self.assertIsNotNone(self.attempt.seconds)
        self.assertEqual(fault_runs.state(self.attempt)["success"], "assisted")
        row = fault_runs.summary(self.learner)["rows"][1]
        self.assertEqual((row["solved"], row["accuracy"], row["checks"]), (1, 100, 2))
        self.assertTrue(self.learner.review_schedules.filter(topic="net18").exists())

    def test_identical_recheck_is_not_counted(self):
        for _ in range(3):
            self.post(action="check", document=self.scenario["start"])
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.checks, 1)

    def test_giving_up_reveals_and_counts_as_unsolved(self):
        reply = self.post(action="reveal")
        self.assertEqual(reply["lab"]["worked"], [f["what"] for f in self.scenario["faults"]])
        self.assertEqual(fault_runs.summary(self.learner)["accuracy"], 0)
        self.assertNotEqual(fault_runs.start(self.learner, "intermediate").pk, self.attempt.pk)

    def test_reset_restores_the_faulty_network(self):
        store.save(self.attempt.topology, self.scenario["solution"])
        self.post(action="reset")
        self.attempt.topology.refresh_from_db()
        self.assertEqual(store.load(self.attempt.topology), self.scenario["start"])

    def test_menu_page_and_start(self):
        self.assertContains(self.client.get("/simulator/troubleshoot/"), "Four to six faults")
        response = self.client.post("/simulator/troubleshoot/start/", {"level": "advanced"})
        self.assertContains(self.client.get(response.url), "Troubleshooting")
        self.assertEqual(self.client.post("/simulator/troubleshoot/start/", {"level": "x"}).status_code, 302)
