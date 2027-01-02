import json
from datetime import timedelta

from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from learning.models import (
    ConceptMistake, ConceptReviewSchedule, DiagnosticResult, LearnerProfile, LearningModule, PracticeSession, QuestionAttempt,
)
from learning.services import answer_validator as validator
from learning.services import progress_tracker as tracker
from learning.tests.base import SignedInTestCase as TestCase, fresh_browser, sign_in  # noqa: F811


def answer_of(attempt):
    return validator.correct_answer(attempt)


class Base(TestCase):
    def setUp(self):
        self.learner = LearnerProfile.local()

    def practice(self, qtype="network"):
        response = self.client.post(reverse("practice"), {"qtype": qtype, "difficulty": "beginner"})
        attempt = QuestionAttempt.objects.latest("pk")
        self.assertRedirects(response, reverse("practice_question", args=[attempt.pk]), fetch_redirect_response=False)
        url = response.url
        self.client.get(url)
        return attempt, url

    def assert_solution_hidden(self, response, attempt):
        body = response.content.decode()
        self.assertNotIn("Correct answer", body)
        self.assertNotIn("application/json", body)
        if attempt.qtype in ("network", "broadcast", "mask"):
            self.assertNotRegex(body, rf"(?<![\d.]){answer_of(attempt).replace('.', chr(92) + '.')}(?![\d.]*\d)")


class DiagnosticTests(Base):
    def test_full_run_is_graded_and_saved(self):
        url = reverse("diagnostic")
        self.client.post(url, {"start": "1"})
        session = PracticeSession.objects.get(mode="diagnostic")
        self.assertEqual(session.attempts.count(), 12)
        for number in range(12):
            page = self.client.get(url)
            self.assertContains(page, f"question {number + 1} of 12")
            self.assertNotContains(page, "Hint")
            attempt = session.attempts.get(position=number + 1)
            self.assert_solution_hidden(page, attempt)
            if number < 7:
                data = {"attempt": attempt.pk, "answer": answer_of(attempt)}
            elif number < 9:
                data = {"attempt": attempt.pk, "answer": "1"}
            else:
                data = {"attempt": attempt.pk, "dont_know": "1"}
            response = self.client.post(url, data)
        result = DiagnosticResult.objects.get()
        self.assertEqual((result.score, result.total), (7, 12))
        self.assertEqual(sum(total for _, total in result.by_topic.values()), 12)
        self.assertRedirects(response, reverse("diagnostic_result", args=[session.pk]))
        page = self.client.get(response.url)
        self.assertContains(page, "7 / 12")
        self.assertContains(page, "Focus next on")

    def test_one_try_only_and_resumes(self):
        url = reverse("diagnostic")
        self.client.post(url, {"start": "1"})
        first = QuestionAttempt.objects.get(position=1)
        self.client.post(url, {"attempt": first.pk, "answer": "999"})
        first.refresh_from_db()
        self.assertFalse(first.is_correct)
        self.client.post(url, {"attempt": first.pk, "answer": answer_of(first)})  # stale resubmit
        first.refresh_from_db()
        self.assertFalse(first.is_correct)
        self.assertContains(fresh_browser().get(url), "question 2 of 12")


class PracticeTests(Base):
    def test_first_try_correct_is_independent(self):
        attempt, url = self.practice()
        self.client.post(url, {"answer": answer_of(attempt)})
        attempt.refresh_from_db()
        self.assertTrue(attempt.independent)

    def test_wrong_hint_retry_is_assisted(self):
        attempt, url = self.practice()
        self.assert_solution_hidden(self.client.get(url), attempt)
        self.client.post(url, {"answer": "1.1.1.1"})
        page = self.client.get(url)
        self.assertContains(page, "Hint.")
        self.assertContains(page, "One more try")
        self.assert_solution_hidden(page, attempt)
        self.client.post(url, {"answer": answer_of(attempt)})
        attempt.refresh_from_db()
        self.assertTrue(attempt.is_correct)
        self.assertFalse(attempt.independent)
        self.assertEqual(attempt.submissions, 2)

    def test_two_wrong_reveals_solution_and_records_mistakes(self):
        attempt, url = self.practice("broadcast")
        self.client.post(url, {"answer": "1.1.1.1"})
        self.client.post(url, {"answer": "2.2.2.2"})
        page = self.client.get(url)
        self.assertContains(page, "Correct answer")
        self.assertContains(page, answer_of(attempt))
        self.assertContains(page, f'id="viz-{attempt.pk}"')
        self.assertEqual(ConceptMistake.objects.filter(attempt=attempt).count(), 2)
        similar = self.client.post(reverse("practice_similar", args=[attempt.pk]))
        follow_up = QuestionAttempt.objects.latest("pk")
        self.assertEqual(follow_up.qtype, "broadcast")
        self.assertNotEqual((follow_up.ip, follow_up.prefix), (attempt.ip, attempt.prefix))
        self.assertEqual(similar.url, reverse("practice_question", args=[follow_up.pk]))

    def test_requested_hint_and_explorer_use_mark_assisted(self):
        attempt, url = self.practice()
        self.client.post(url, {"hint": "1"})
        attempt.refresh_from_db()
        self.assertTrue(attempt.help_used)

        other, url = self.practice()
        self.client.get(reverse("subnet_api"), {"ip": "10.0.0.1", "prefix": "24"})
        self.client.post(url, {"answer": answer_of(other)})
        other.refresh_from_db()
        self.assertTrue(other.is_correct)
        self.assertFalse(other.independent)

    def test_blank_answer_and_bad_setup_are_rejected(self):
        attempt, url = self.practice()
        self.assertContains(self.client.post(url, {"answer": "  "}), "Type an answer")
        attempt.refresh_from_db()
        self.assertEqual(attempt.submissions, 0)
        page = self.client.post(reverse("practice"), {"qtype": "nope", "difficulty": "beginner"})
        self.assertEqual(page.status_code, 200)
        self.assertEqual(QuestionAttempt.objects.count(), 1)

    def test_csrf_is_enforced(self):
        strict = Client(enforce_csrf_checks=True)
        response = strict.post(reverse("practice"), {"qtype": "network", "difficulty": "beginner"})
        self.assertEqual(response.status_code, 403)


class RecallTests(Base):
    def start(self):
        response = self.client.post(reverse("recall"), {"difficulty": "beginner"})
        return PracticeSession.objects.get(mode="recall"), response.url

    def test_hidden_until_submitted_and_recorded_as_independent(self):
        session, url = self.start()
        self.assertEqual(session.attempts.count(), tracker.RECALL_LENGTH)
        for number in range(tracker.RECALL_LENGTH):
            page = self.client.get(url)
            attempt = session.attempts.get(position=number + 1)
            self.assert_solution_hidden(page, attempt)
            self.assertNotContains(page, "Hint")
            # Asking for another question's review must not reveal the open one.
            self.assert_solution_hidden(self.client.get(f"{url}?review={attempt.pk}"), attempt)
            given = answer_of(attempt) if number else "0"
            response = self.client.post(url, {"attempt": attempt.pk, "answer": given, "hint": "1"})
            review = self.client.get(response.url)
            self.assertContains(review, "Correct answer")
        attempts = list(session.attempts.all())
        self.assertEqual(sum(a.independent for a in attempts), 9)
        self.assertTrue(all(a.submissions == 1 and not a.help_used for a in attempts))
        session.refresh_from_db()
        self.assertIsNotNone(session.completed_at)
        self.assertContains(self.client.get(url), "9 / 10")

    def test_calculator_and_mistakes_locked_until_ended(self):
        session, url = self.start()
        self.client.get(url)
        api = self.client.get(reverse("subnet_api"), {"ip": "10.0.0.1", "prefix": "24"})
        self.assertEqual(api.status_code, 403)
        self.assertContains(self.client.get(reverse("explorer")), "Locked during your assessment")
        self.assertContains(self.client.get(reverse("mistakes")), "Locked during your assessment")
        self.client.post(url, {"end": "1"})
        self.assertFalse(PracticeSession.objects.filter(mode="recall").exists())
        self.assertEqual(
            self.client.get(reverse("subnet_api"), {"ip": "10.0.0.1", "prefix": "24"}).status_code, 200
        )


class ExplorerTests(Base):
    def get(self, ip, prefix):
        return self.client.get(reverse("subnet_api"), {"ip": ip, "prefix": prefix})

    def test_values_and_prefix_changes(self):
        data = self.get("192.168.10.70", "26").json()
        self.assertEqual(data["network"], "192.168.10.64")
        self.assertEqual(data["broadcast"], "192.168.10.127")
        self.assertEqual(data["mask"], "255.255.255.192")
        self.assertEqual([b["label"] for b in data["blocks"]], ["0", "64", "128", "192"])
        self.assertEqual(data["blocks"][1]["current"], True)
        self.assertEqual(self.get("192.168.10.70", "/27").json()["network"], "192.168.10.64")

    def test_every_prefix(self):
        for prefix in range(33):
            response = self.get("255.255.255.255", prefix)
            self.assertEqual(response.status_code, 200, prefix)
            blocks = response.json()["blocks"]
            self.assertLessEqual(len(blocks), 16)
            self.assertEqual(sum(b["current"] for b in blocks), 1)

    def test_invalid_input(self):
        for ip, prefix in (("999.1.1.1", "24"), ("10.0.0.1", "33"), ("", ""), ("<script>", "24")):
            response = self.get(ip, prefix)
            self.assertEqual(response.status_code, 400)
            self.assertTrue(response.json()["errors"])
        page = self.client.get(reverse("explorer"), {"ip": "nonsense", "prefix": "24"})
        self.assertContains(page, "Enter an IPv4 address")


class DashboardTests(Base):
    def test_empty_dashboard_has_no_invented_numbers(self):
        context = self.client.get(reverse("dashboard")).context
        self.assertEqual(context["overall"]["attempted"], 0)
        self.assertIsNone(context["overall"]["accuracy"])
        self.assertEqual(context["streak"], 0)
        self.assertEqual(LearningModule.objects.count(), 6)

    def test_metrics_match_the_database(self):
        attempt, url = self.practice()
        self.client.post(url, {"answer": answer_of(attempt)})
        attempt, url = self.practice("hosts")
        self.client.post(url, {"answer": "1"})
        self.client.post(url, {"answer": answer_of(attempt)})
        attempt, url = self.practice("mask")
        self.client.post(url, {"solution": "1"})
        context = fresh_browser().get(reverse("dashboard")).context  # a fresh browser
        overall = context["overall"]
        closed = QuestionAttempt.objects.filter(is_correct__isnull=False)
        self.assertEqual(overall["attempted"], closed.count())
        self.assertEqual((overall["correct"], overall["incorrect"]), (2, 1))
        self.assertEqual((overall["independent"], overall["assisted_correct"]), (1, 1))
        self.assertEqual(overall["accuracy"], 67)
        self.assertEqual(context["streak"], 1)
        self.assertEqual(sum(count for _, count in context["mistakes"]), ConceptMistake.objects.count())
        self.assertEqual(len(context["sessions"]), 1)

    def test_mastery_needs_volume_accuracy_and_a_later_day(self):
        def add_correct(count):
            for _ in range(count):
                attempt = tracker.start_practice(self.learner, "network", "beginner")
                tracker.submit_answer(attempt.pk, answer_of(attempt))

        def status():
            return next(t for t in tracker.topic_progress(self.learner) if t["slug"] == "network")["status"]

        add_correct(1)
        self.assertEqual(status(), "Learning")
        add_correct(4)
        self.assertEqual(status(), "Proficient")
        # A second day alone no longer earns mastery (Milestone 3).
        first = QuestionAttempt.objects.order_by("pk").first()
        first.answered_at = timezone.now() - timedelta(days=1)
        first.save()
        self.assertEqual(status(), "Proficient")
        add_correct(5)
        self.assertEqual(status(), "Retention Pending")
        ConceptReviewSchedule.objects.filter(topic="network").update(
            successes=2, longest_delay=timedelta(days=3))
        self.assertEqual(status(), "Mastered")

    def test_start_learning_targets_the_weakest_topic(self):
        self.assertRedirects(
            self.client.post(reverse("start")), reverse("diagnostic"), fetch_redirect_response=False
        )
        session = tracker.start_diagnostic(self.learner)
        for attempt in session.attempts.all():
            if attempt.topic == "broadcast":
                tracker.give_up(attempt.pk)
            else:
                tracker.submit_answer(attempt.pk, answer_of(attempt))
        self.client.post(reverse("start"))
        self.assertEqual(QuestionAttempt.objects.latest("pk").topic, "broadcast")

    def test_every_navigation_page_loads(self):
        for name in ("dashboard", "start", "diagnostic", "practice", "explorer", "recall", "mistakes",
                     "challenge", "mastery"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
