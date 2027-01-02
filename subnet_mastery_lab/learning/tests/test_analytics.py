from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from ..models import LearnerProfile, QuestionAttempt
from ..services import analytics, modules
from .test_networking import answer
from learning.tests.base import SignedInTestCase as TestCase  # noqa: F811


class Figures(TestCase):
    def setUp(self):
        self.learner = LearnerProfile.local()

    def test_a_new_learner_has_empty_figures_and_a_welcome(self):
        rows = analytics.activity(self.learner)
        self.assertEqual((len(rows), sum(r["total"] for r in rows)), (28, 0))
        self.assertIsNone(analytics.accuracy_trend(rows))
        page = self.client.get(reverse("dashboard"))
        self.assertTrue(page.context["fresh"])
        self.assertContains(page, "Three good places to start")

    def test_activity_and_accuracy_count_only_answered_questions_on_their_day(self):
        session = modules.start_assessment(self.learner, "net01", seed=1)
        attempts = list(session.attempts.all())
        for attempt in attempts[:4]:
            answer(attempt)
        two_days_ago = timezone.now() - timedelta(days=2)
        QuestionAttempt.objects.filter(pk=attempts[0].pk).update(answered_at=two_days_ago)
        QuestionAttempt.objects.filter(pk=attempts[1].pk).update(answered_at=two_days_ago, is_correct=False)
        rows = analytics.activity(self.learner)
        self.assertEqual([rows[-1]["questions"], rows[-3]["questions"]], [2, 2])
        self.assertEqual([rows[-1]["accuracy"], rows[-3]["accuracy"]], [100, 50])
        self.assertEqual(analytics.week(rows)["days"], 2)
        trend = analytics.accuracy_trend(rows)
        self.assertEqual([p["value"] for p in trend["points"]], [50, 100])
        self.assertTrue(trend["line"])

    def test_lab_completion_covers_all_28_labs(self):
        groups = analytics.lab_completion(self.learner)
        self.assertEqual((sum(g["total"] for g in groups), sum(g["passed"] for g in groups)), (28, 0))

    def test_the_weekly_goal_is_saved_and_bounded(self):
        self.client.post(reverse("set_goal"), {"goal": "5"})
        self.assertEqual(LearnerProfile.local().weekly_goal, 5)
        for bad in ("0", "8", "x", ""):
            self.client.post(reverse("set_goal"), {"goal": bad})
        self.assertEqual(LearnerProfile.local().weekly_goal, 5)
