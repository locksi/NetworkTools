"""Lessons, puzzles, challenges and persistence through the web interface."""

import random
import re

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from learning.curriculum import BY_SLUG, LESSONS
from learning.models import ChallengeResult, ConceptMistake, LessonProgress, PracticeSession, QuestionAttempt
from learning.services import challenges, kinds, lessons
from learning.services import progress_tracker as tracker

from .test_puzzles import post_data
from .schema import restore_latest
from learning.tests.base import SignedInTestCase as TestCase, fresh_browser, sign_in  # noqa: F811

IP = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")


class Base(TestCase):
    def setUp(self):
        self.learner = tracker.LearnerProfile.local()

    def assert_nothing_leaked(self, page, attempt, already_given=()):
        body = page.content.decode()
        self.assertNotIn("Correct answer", body)
        self.assertNotIn("application/json", body)
        if attempt.qtype not in ("valid_ip", "range_pick", "spot"):
            # Addresses in the answer must not already be on the page.
            shown = set(IP.findall(body))
            for name, value in kinds.get(attempt.qtype).expected(attempt).items():
                if name in already_given:
                    continue
                if isinstance(value, str) and IP.fullmatch(value) and not value.startswith("255."):
                    self.assertNotIn(value, shown, (attempt.qtype, attempt.params))

    def play(self, slug, wrong_check=False):
        """Take a lesson from the first attempt to the knowledge check."""
        url = reverse("lesson", args=[slug])
        self.client.get(url)
        for step in lessons.STEPS[:-1]:
            progress = LessonProgress.objects.get(slug=slug)
            if step in lessons.QUESTION_STEPS:
                while True:
                    page = self.client.get(f"{url}?step={step}")
                    self.assertEqual(page.status_code, 200, (slug, step))
                    progress.refresh_from_db()
                    open_questions = lessons.stage_attempts(progress, step).filter(is_correct=None)
                    attempt = open_questions.first()
                    self.assert_nothing_leaked(page, attempt)
                    if step == "check" and wrong_check:
                        data = {"dont_know": "1"}
                    else:
                        data = post_data(attempt)
                    response = self.client.post(url, {**data, "attempt": attempt.pk, "step": step})
                    self.assertEqual(response.status_code, 302, (slug, step, attempt.qtype))
                    self.assertEqual(self.client.get(response.url).status_code, 200)
                    if not open_questions.exists():
                        break
            else:
                self.assertEqual(self.client.get(f"{url}?step={step}").status_code, 200, (slug, step))
            if step != "check":
                self.client.post(url, {"step": step, "continue": "1"})
        return LessonProgress.objects.get(slug=slug)


class LessonTests(Base):
    def test_every_lesson_can_be_completed(self):
        for lesson in LESSONS:
            with self.subTest(lesson=lesson.slug):
                progress = self.play(lesson.slug)
                self.assertEqual((progress.check_score, progress.check_total), (len(lesson.check),) * 2)
                self.assertIsNotNone(progress.completed_at)
        overview = lessons.overview(self.learner)
        self.assertEqual({i["status"] for i in overview["items"]}, {lessons.COMPLETED})
        self.assertIsNone(overview["recommended"])
        # One good day is completion, not mastery.
        self.assertNotIn("Mastered", {t["status"] for t in tracker.topic_progress(self.learner)})

    def test_statuses_retake_and_revisit(self):
        slug = "binary-to-decimal"

        def status():
            return next(i for i in lessons.overview(self.learner)["items"] if i["lesson"].slug == slug)["status"]

        self.assertEqual(status(), lessons.NOT_STARTED)
        self.client.get(reverse("lesson", args=[slug]))
        self.assertEqual(status(), lessons.NOT_STARTED)  # opening is not starting
        progress = self.play(slug, wrong_check=True)
        self.assertIsNone(progress.completed_at)
        self.assertEqual(status(), lessons.NEEDS_REVIEW)
        self.assertEqual(lessons.overview(self.learner)["recommended"]["lesson"].slug, slug)

        url = reverse("lesson", args=[slug])
        self.client.post(url, {"step": "result", "retake": "1"})
        for _ in range(4):
            self.client.get(f"{url}?step=check")
            progress.refresh_from_db()
            attempt = lessons.stage_attempts(progress, "check").filter(is_correct=None).first()
            self.client.post(url, {**post_data(attempt), "attempt": attempt.pk, "step": "check"})
        self.assertEqual(status(), lessons.COMPLETED)

        progress.refresh_from_db()
        completed_at = progress.completed_at
        self.client.post(url, {"step": "result", "restart": "1", "difficulty": "advanced"})
        progress.refresh_from_db()
        self.assertEqual((progress.step, progress.difficulty, progress.completed_at), (0, "advanced", completed_at))

    def test_later_mistakes_flag_a_completed_lesson(self):
        slug = "network-address"
        self.play(slug)
        for _ in range(3):
            attempt = tracker.start_practice(self.learner, "network", "beginner")
            tracker.give_up(attempt.pk)
        item = next(i for i in lessons.overview(self.learner)["items"] if i["lesson"].slug == slug)
        self.assertEqual(item["status"], lessons.NEEDS_REVIEW)

    def test_problem_comes_first_but_any_lesson_is_open(self):
        url = reverse("lesson", args=["planning-hosts"])
        page = self.client.get(f"{url}?step=practice")  # cannot jump ahead through the URL
        self.assertEqual(page.context["step"], "intro")
        self.client.post(url, {"step": "intro", "continue": "1"})  # unanswered: stays put
        self.assertEqual(LessonProgress.objects.get().step, 0)
        self.assertContains(self.client.get(reverse("curriculum")), "Recommended first")
        self.client.post(url, {"step": "intro", "skip": "1"})
        self.assertEqual(self.client.get(url).context["step"], "check")

    def test_open_check_locks_reference_material_and_can_be_abandoned(self):
        url = reverse("lesson", args=["network-address"])
        self.client.get(url)
        self.client.post(url, {"step": "intro", "skip": "1"})
        self.client.get(f"{url}?step=check")
        for target in (f"{url}?step=explain", reverse("explorer"), reverse("binary"), reverse("mistakes")):
            self.assertContains(self.client.get(target), "Locked during your assessment", msg_prefix=target)
        self.assertEqual(self.client.get(reverse("subnet_api"), {"ip": "10.0.0.1", "prefix": 24}).status_code, 403)
        attempt = QuestionAttempt.objects.filter(stage="check").order_by("position").first()
        self.client.post(url, {"step": "check", "attempt": attempt.pk, "hint": "1", "answer": "1.1.1.1"})
        attempt.refresh_from_db()
        self.assertEqual((attempt.help_used, attempt.is_correct), (False, False))
        self.client.post(url, {"step": "check", "abandon": "1"})
        self.assertEqual(self.client.get(reverse("explorer")).status_code, 200)
        self.assertNotContains(self.client.get(reverse("explorer")), "Locked during")

    def test_unscored_stages_stay_out_of_statistics(self):
        url = reverse("lesson", args=["network-address"])
        self.client.get(url)
        self.client.get(f"{url}?step=intro")
        attempt = QuestionAttempt.objects.get()
        self.client.post(url, {"step": "intro", "attempt": attempt.pk, "dont_know": "1"})
        self.assertEqual(tracker.answered_attempts(self.learner), [])

    def test_unknown_lesson_is_404(self):
        self.assertEqual(self.client.get("/learn/nope/").status_code, 404)


class PuzzlePageTests(Base):
    def start(self, qtype, difficulty="beginner"):
        page = "binary" if qtype in ("bin2dec", "dec2bin") else "puzzles"
        response = self.client.post(reverse(page), {"qtype": qtype, "difficulty": difficulty})
        attempt = QuestionAttempt.objects.latest("pk")
        self.assertEqual(response.url, reverse("practice_question", args=[attempt.pk]))
        return attempt, response.url

    def test_every_type_renders_hides_answers_and_grades(self):
        for code in kinds.REGISTRY:
            for difficulty in ("beginner", "intermediate", "advanced"):
                with self.subTest(code=code, difficulty=difficulty):
                    attempt = tracker.start_practice(self.learner, code, difficulty)
                    url = reverse("practice_question", args=[attempt.pk])
                    self.assert_nothing_leaked(self.client.get(url), attempt)
                    self.client.post(url, post_data(attempt))
                    attempt.refresh_from_db()
                    self.assertTrue(attempt.independent, (code, attempt.response, attempt.params))
                    self.assertContains(self.client.get(url), "Correct answer")

    def test_partial_table_shows_which_cells_but_not_what(self):
        attempt, url = self.start("table")
        expected = kinds.get("table").expected(attempt)
        first = next(iter(expected))
        self.client.post(url, {**expected, first: "1.2.3.4"})
        page = self.client.get(url)
        self.assertContains(page, "One more try")
        self.assertEqual([ok for _, ok in page.context["part_feedback"]].count(False), 1)
        self.assert_nothing_leaked(page, attempt, already_given=set(expected) - {first})
        self.client.post(url, expected)
        attempt.refresh_from_db()
        self.assertTrue(attempt.is_correct)
        self.assertFalse(attempt.independent)
        self.assertEqual(ConceptMistake.objects.filter(attempt=attempt).count(), 1)

    def test_no_choice_is_preselected(self):
        for code in ("same_network", "range_pick", "spot", "arrange"):
            attempt, url = self.start(code)
            body = self.client.get(url).content.decode()
            self.assertNotRegex(body, r'<input type="radio"[^>]* checked')
            self.assertNotRegex(body, r'<option value="\d+" selected')

    def test_uncertainty_and_binary_errors_are_recorded(self):
        attempt, url = self.start("bin2dec")
        wrong = {"answer": "999", "unsure": "1"}
        self.client.post(url, wrong)
        self.client.post(url, wrong)
        attempt.refresh_from_db()
        self.assertTrue(attempt.unsure)
        context = self.client.get(reverse("dashboard")).context
        self.assertIn(("Binary conversion error", 2), context["mistakes"])
        self.assertEqual(context["unsure"], 1)
        page = self.client.get(reverse("mistakes"))
        self.assertContains(page, "Binary conversion error")

    def test_empty_bit_submission_is_not_graded(self):
        attempt, url = self.start("dec2bin")
        self.assertContains(self.client.post(url, {}), "Set at least one bit")
        attempt.refresh_from_db()
        self.assertEqual(attempt.submissions, 0)

    def test_pages_load_and_csrf_is_enforced(self):
        for name in ("curriculum", "puzzles", "binary", "challenge"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
            self.assertEqual(Client(enforce_csrf_checks=True).post(reverse(name), {}).status_code, 403, name)
        self.assertEqual(self.client.get(reverse("continue")).status_code, 302)


class ChallengeTests(Base):
    def start(self, slug, difficulty="beginner"):
        response = self.client.post(reverse("challenge"), {"slug": slug, "difficulty": difficulty})
        return PracticeSession.objects.get(challenge__slug=slug, completed_at=None), response.url

    def finish(self, session, url, wrong=()):
        for attempt in session.attempts.all():
            page = self.client.get(url)
            self.assert_nothing_leaked(page, attempt)
            data = {"dont_know": "1"} if attempt.position in wrong else post_data(attempt)
            self.client.post(url, {**data, "attempt": attempt.pk})
        return self.client.get(url)

    def test_every_challenge_scores_and_saves(self):
        for slug in challenges.CHALLENGES:
            for difficulty in ("beginner", "advanced"):
                with self.subTest(slug=slug, difficulty=difficulty):
                    session, url = self.start(slug, difficulty)
                    page = self.finish(session, url)
                    result = ChallengeResult.objects.get(session=session)
                    self.assertEqual(result.score, result.total)
                    self.assertEqual(result.parts_correct, result.parts_total)
                    self.assertContains(page, "Explanations")

    def test_mistakes_scored_separately_and_persisted(self):
        session, url = self.start("same-network")
        page = self.finish(session, url, wrong={2, 4})
        self.assertContains(page, "3 / 5")
        self.assertContains(page, "Retry with new questions")
        fresh = fresh_browser().get(reverse("dashboard"))
        self.assertEqual(fresh.context["challenge_results"][0]["result"].score, 3)
        self.assertEqual(fresh.context["overall"]["attempted"], 0)  # not part of practice accuracy
        self.assertContains(fresh_browser().get(reverse("mistakes")), "Did not know")

    def test_locks_resumes_and_can_be_quit(self):
        session, url = self.start("table")
        self.client.get(url)
        self.assertContains(self.client.get(reverse("explorer")), "Return to the challenge")
        other = self.client.post(reverse("challenge"), {"slug": "binary", "difficulty": "beginner"})
        self.assertEqual(other.url, url)  # one at a time
        self.client.post(url, {"quit": "1"})
        self.assertFalse(ChallengeResult.objects.exists())
        self.assertNotContains(self.client.get(reverse("explorer")), "Locked during")

    def test_returning_to_a_quit_challenge_is_not_an_error(self):
        session, url = self.start("same-network")
        self.client.get(url)
        first = session.attempts.first()
        self.client.post(url, {**post_data(first), "attempt": first.pk})
        self.client.post(url, {"quit": "1"})
        self.assertEqual(self.client.get(url).status_code, 404)  # e.g. the Back button
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)

    def test_one_try_per_question(self):
        session, url = self.start("binary")
        self.client.get(url)
        first = session.attempts.first()
        # Every bit flipped, so the answer is wrong whatever number was drawn.
        flipped = {name: "on" for name, bit in kinds.get(first.qtype).expected(first).items() if bit is False}
        self.client.post(url, {"attempt": first.pk, **flipped, "solution": "1"})
        first.refresh_from_db()
        self.assertEqual((first.submissions, first.is_correct), (1, False))


class MigrationTests(TransactionTestCase):
    """Upgrading a Milestone 1 database must keep every learner record."""

    serialized_rollback = True

    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate([("learning", target)])
        executor.loader.build_graph()
        return executor.loader.project_state([("learning", target)]).apps

    def test_milestone_1_records_survive(self):
        self.addCleanup(restore_latest)
        old = self.migrate("0002_curriculum")
        learner = old.get_model("learning", "LearnerProfile").objects.create(pk=1)
        session = old.get_model("learning", "PracticeSession").objects.create(learner=learner, mode="practice")
        attempt = old.get_model("learning", "QuestionAttempt").objects.create(
            session=session, qtype="network", topic="network", difficulty="beginner", ip="192.168.10.70",
            prefix=26, submissions=2, first_answer="192.168.10.0", last_answer="192.168.10.64",
            help_used=True, is_correct=True, answered_at="2026-12-28T12:00:00Z", seconds=40)
        old.get_model("learning", "ConceptMistake").objects.create(
            attempt=attempt, category="block_size", submitted="192.168.10.0")

        restore_latest()  # the current schema, which the pages below need
        sign_in(self.client)    # the account that is given the old records
        kept = QuestionAttempt.objects.get(pk=attempt.pk)
        self.assertEqual((kept.last_answer, kept.seconds, kept.outcome_label), ("192.168.10.64", 40, "Correct (assisted)"))
        self.assertEqual((kept.params, kept.response, kept.stage, kept.unsure), ({}, {}, "", False))
        self.assertEqual(ConceptMistake.objects.count(), 1)
        self.assertContains(self.client.get(reverse("mistakes")), "192.168.10.64")
        self.assertEqual(self.client.get(reverse("dashboard")).context["overall"]["attempted"], 1)
