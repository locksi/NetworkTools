from django.test import TestCase

from learning.models import LearnerProfile

from ..services import lab_runs
from ..services.topology import TopologyError
from learning.tests.base import SignedInTestCase as TestCase  # noqa: F811


class LiveChecklistAndSummary(TestCase):
    def setUp(self):
        self.learner = LearnerProfile.local()

    def start(self, mode="guided", slug="direct"):
        return lab_runs.start(self.learner, slug, mode, seed=5)

    def pass_lab(self, attempt):
        attempt.topology.refresh_from_db()
        lab = lab_runs.built(attempt)
        answers = {o["id"]: o["answer"] for o in lab["objectives"] if o["type"] == "question"}
        return lab_runs.verify(attempt, lab["solution"], answers)

    def test_the_live_checklist_records_no_check_and_leaves_out_questions(self):
        attempt = self.start()
        report = lab_runs.preview(attempt, lab_runs.built(attempt)["start"])
        questions = [o for o in lab_runs.built(attempt)["objectives"] if o["type"] == "question"]
        self.assertEqual(len(report), len(lab_runs.built(attempt)["objectives"]) - len(questions))
        self.assertFalse(any(r["passed"] for r in report))
        self.assertEqual(set(report[0]), {"text", "passed"})
        self.assertEqual(attempt.submissions.count(), 0)

    def test_a_pass_after_the_live_checklist_counts_as_assisted(self):
        attempt = self.start()
        lab_runs.preview(attempt, lab_runs.built(attempt)["start"])
        self.assertTrue(self.pass_lab(attempt)[0].passed)
        attempt.refresh_from_db()
        self.assertEqual(attempt.success, "assisted")

    def test_independent_labs_have_no_live_checklist(self):
        attempt = self.start("independent")
        with self.assertRaises(TopologyError):
            lab_runs.preview(attempt, lab_runs.built(attempt)["start"])
        self.assertFalse(lab_runs.state(attempt)["live_allowed"])

    def test_the_summary_appears_only_after_passing(self):
        attempt = self.start()
        lab_runs.verify(attempt, lab_runs.built(attempt)["start"], {})
        self.assertIsNone(lab_runs.state(attempt)["summary"])
        lab_runs.hint(attempt)
        attempt.refresh_from_db()
        self.pass_lab(attempt)
        attempt.refresh_from_db()
        summary = lab_runs.state(attempt)["summary"]
        self.assertEqual((summary["incorrect"], summary["hints"]), (1, 1))
        self.assertTrue(summary["missed"] and summary["concepts"] and summary["revision"])
        self.assertNotEqual(summary["next"]["slug"], "direct")
