"""The 18 modules, their question bank, assessments and how they feed review."""

from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from learning import learning_config as config
from learning.models import LearnerProfile, ModuleProgress, PracticeSession, QuestionAttempt
from learning.networking import BANK, MODULES, dsl
from learning.services import kinds, mastery_map, modules, retention_tracker as retention
from learning.services import progress_tracker as tracker
from learning.services import spaced_repetition as spacing
from learning.services import study_planner as planner
from learning.services.kinds import switching
from simulator.services import lab_runs
from simulator.services.catalogue import ALL_LABS
from learning.tests.base import SignedInTestCase as TestCase  # noqa: F811

TYPES = {dsl.MC, dsl.MULTI, dsl.CALC, dsl.DIAGRAM, dsl.PACKET, dsl.CONFIG, dsl.PREDICT, dsl.TROUBLE, dsl.PRACTICAL}


def draft(key):
    return kinds.Draft(key[:5], "0.0.0.0", 0, {"q": key})


def answer(attempt, correct=True):
    value = kinds.get(attempt.qtype).expected(attempt)["answer"]
    return tracker.submit_answer(attempt.pk, {"answer": value if correct else "zzz"})


class Content(TestCase):
    def test_eighteen_complete_modules(self):
        self.assertEqual(len(MODULES), 18)
        for code, module in MODULES.items():
            with self.subTest(code=code):
                for field in ("title", "beginner", "technical", "example", "caption", "exercise", "scene"):
                    self.assertGreater(len(module[field]), 1, field)
                for field in ("objectives", "worked", "mistakes", "checks", "summary", "review", "labs"):
                    self.assertGreaterEqual(len(module[field]), 1, field)
                self.assertGreater(len(module["beginner"]) + len(module["technical"]), 250)
                self.assertTrue(set(module["labs"]) <= set(ALL_LABS))

    def test_prerequisites_point_backwards_or_form_no_cycle(self):
        for module in MODULES.values():
            for needed in module["requires"]:
                self.assertNotEqual(needed, module["number"])
                self.assertNotIn(module["number"], MODULES[f"net{needed:02d}"]["requires"])

    def test_at_least_180_distinct_questions_and_10_per_module(self):
        self.assertGreaterEqual(len(BANK), 180)
        self.assertGreaterEqual(min(len(m["bank"]) for m in MODULES.values()), 10)
        distinct = {(q["stem"], q["exhibit"], q["scene"]) for q in BANK.values()}
        self.assertEqual(len(distinct), len(BANK))

    def test_every_question_type_is_used(self):
        self.assertEqual({q["type"] for q in BANK.values()}, TYPES)

    def test_every_question_accepts_its_own_answer_and_rejects_another(self):
        for key in BANK:
            with self.subTest(key=key):
                q, kind = draft(key), kinds.get(key[:5])
                expected = kind.expected(q)
                self.assertTrue(kind.is_correct(q, expected))
                self.assertFalse(kind.is_correct(q, {"answer": "zzz"}))
                self.assertTrue(kind.solution(q)[0].strip())
                form = kind.build_form(q, data={"answer": expected["answer"]})
                self.assertTrue(form.is_valid(), form.errors)

    def test_choice_options_are_unique_and_order_is_stable(self):
        for key, q in BANK.items():
            if q["widget"] in ("one", "many"):
                labels = [label for _, label in switching._options(key)[0]]
                self.assertEqual(len(labels), len(set(labels)), key)
                self.assertEqual(switching._options(key), switching._options(key))

    def test_simulated_answers_match_behaviour(self):
        self.assertEqual(kinds.get("net05").display(draft("net05-07"), "answer",
                                                    kinds.get("net05").expected(draft("net05-07"))["answer"]), "C")
        self.assertEqual(kinds.get("net06").expected(draft("net06-07"))["answer"], "no")
        self.assertEqual(kinds.get("net08").expected(draft("net08-04"))["answer"], "yes")

    def test_vlan_list_answers_accept_equivalent_writing(self):
        kind, q = kinds.get("net11"), draft("net11-02")
        for text in ("100-110", "100,101-110", "105-110,100-104"):
            self.assertTrue(kind.is_correct(q, {"answer": text}), text)


class Assessments(TestCase):
    def setUp(self):
        self.learner = LearnerProfile.local()

    def take(self, code="net06", right=6):
        session = modules.start_assessment(self.learner, code, seed=1)
        for n, attempt in enumerate(session.attempts.all()):
            answer(attempt, n < right)
        return session

    def test_six_different_questions_without_retry(self):
        session = modules.start_assessment(self.learner, "net06", seed=1)
        keys = [a.params["q"] for a in session.attempts.all()]
        self.assertEqual(len(set(keys)), config.MODULE_QUESTIONS)
        first = session.attempts.first()
        self.assertFalse(answer(first, False).is_correct)

    def test_pass_completes_the_module_and_fail_does_not(self):
        self.assertEqual(modules.score(self.take(right=3)), 50)
        self.assertIsNone(ModuleProgress.objects.get(code="net06").completed_at)
        self.assertEqual(modules.score(self.take(right=5)), 83)
        self.assertIsNotNone(ModuleProgress.objects.get(code="net06").completed_at)

    def test_a_second_assessment_prefers_unseen_questions(self):
        first = {a.params["q"] for a in self.take().attempts.all()}
        second = {a.params["q"] for a in modules.start_assessment(self.learner, "net06", seed=2).attempts.all()}
        self.assertGreaterEqual(len(second - first), 5)

    def test_answers_schedule_spaced_review(self):
        self.take()
        self.assertTrue(self.learner.review_schedules.filter(topic="net06").exists())

    def test_due_networking_reviews_are_asked_with_their_own_questions(self):
        self.take()
        self.learner.review_schedules.update(due_at=timezone.now() - timedelta(hours=1))
        session = planner.start_review(self.learner, seed=1)
        self.assertEqual([a.qtype for a in session.attempts.all()], ["net06"])

    def test_smart_study_copes_with_a_due_networking_topic(self):
        self.take(right=0)
        self.learner.review_schedules.update(due_at=timezone.now() - timedelta(hours=1))
        session = planner.start_smart(self.learner, "quick", seed=1)
        self.assertIn("net06", [a.qtype for a in session.attempts.all()])

    def test_open_assessment_locks_the_lessons(self):
        session = modules.start_assessment(self.learner, "net06", seed=1)
        tracker.current_attempt(session)
        self.assertContains(self.client.get("/academy/net06/"), f"/academy/assessment/{session.pk}/")
        self.client.post(f"/academy/assessment/{session.pk}/", {"abandon": "1"})
        self.assertContains(self.client.get("/academy/net06/"), "Learning objectives")
        self.assertIsNone(ModuleProgress.objects.filter(code="net06", completed_at__isnull=False).first())

    def test_mastery_needs_different_questions_not_one_memorised(self):
        session = PracticeSession.objects.create(learner=self.learner, mode="practice")
        for n in range(12):
            attempt = tracker._add_attempt(session, draft("net06-01"), n + 1, "beginner")
            answer(attempt)
        missing = retention.unmet_mastery(list(QuestionAttempt.objects.all()), None)
        self.assertTrue(any("different questions" in m for m in missing))

    def test_subnetting_statistics_keep_their_eleven_topics(self):
        self.take()
        self.assertEqual(tracker.dashboard(self.learner)["topic_count"], 11)

    def test_locked_until_prerequisites_are_complete(self):
        statuses = {r["code"]: r["status"] for r in modules.rows(self.learner)}
        self.assertEqual((statuses["net01"], statuses["net02"]), ("available", "locked"))
        modules.score(self.take("net01"))
        statuses = {r["code"]: r["status"] for r in modules.rows(self.learner)}
        self.assertEqual((statuses["net01"], statuses["net02"]), ("completed", "available"))


class Pages(TestCase):
    def test_every_module_page_renders_with_all_sections(self):
        for code, module in MODULES.items():
            with self.subTest(code=code):
                page = self.client.get(reverse("module", args=[code]))
                for heading in ("Learning objectives", "In plain words", "Technical detail", "Worked examples",
                                "Common mistakes", "Knowledge check", "Predict, then observe", "Practical exercise",
                                "Summary notes", "Review questions", "<svg"):
                    self.assertContains(page, heading)

    def test_prediction_is_checked_by_simulation(self):
        right = self.client.post(reverse("module", args=["net06"]), {"receivers": ["c"]})
        self.assertContains(right, "✓ Correct")
        wrong = self.client.post(reverse("module", args=["net06"]), {"receivers": ["b"]})
        self.assertContains(wrong, "Not quite")
        row = ModuleProgress.objects.get(code="net06")
        self.assertEqual((row.predictions, row.predictions_right), (2, 1))

    def test_assessment_pages_play_through(self):
        response = self.client.post(reverse("module_assess", args=["net07"]))
        url = response.url
        for _ in range(config.MODULE_QUESTIONS):
            self.client.get(url)
            attempt = QuestionAttempt.objects.filter(is_correct=None).order_by("position").first()
            value = kinds.get(attempt.qtype).expected(attempt)["answer"]
            self.client.post(url, {"attempt": attempt.pk, "answer": value.split(",")})
        self.assertContains(self.client.get(url), "Module completed")

    def test_academy_lists_modules_and_unknown_module_is_404(self):
        self.assertContains(self.client.get("/academy/"), "Spanning Tree Protocol")
        self.assertEqual(self.client.get("/academy/net99/").status_code, 404)

    def test_sandbox_opens_the_example_in_the_simulator(self):
        response = self.client.post(reverse("module_sandbox", args=["net13"]))
        self.assertEqual(self.client.get(response.url).status_code, 200)

    def test_spacing_scores_assessment_mode(self):
        self.assertIn("assess", spacing.SCORED_MODES)


class Dashboard(TestCase):
    def setUp(self):
        self.learner = LearnerProfile.local()

    def test_empty_dashboard_recommends_the_first_module(self):
        data = mastery_map.overview(self.learner)
        self.assertEqual((data["overall"], data["labs_passed"], data["labs_total"]), (0, 0, 28))
        self.assertEqual(data["next_module"]["code"], "net01")
        page = self.client.get("/")
        self.assertContains(page, "Networking mastery")
        self.assertContains(page, "Recommended today")

    def test_passing_an_assessment_raises_switching_only(self):
        session = modules.start_assessment(self.learner, "net01", seed=1)
        for attempt in session.attempts.all():
            answer(attempt)
        modules.score(session)
        domains = dict(mastery_map.overview(self.learner)["domains"])
        self.assertGreater(domains["Switching"], 0)
        self.assertEqual((domains["Routing"], domains["Subnetting"]), (0, 0))

    def test_module_report_tracks_streak_time_and_practical(self):
        session = modules.start_assessment(self.learner, "net06", seed=1)
        for n, attempt in enumerate(session.attempts.all()):
            answer(attempt, n > 0)
        row = next(r for r in mastery_map.module_report(self.learner) if r["code"] == "net06")
        self.assertEqual((row["attempted"], row["streak"], row["practical"]["passed"]), (6, 5, 0))
        self.assertIsNotNone(row["due_at"])

    def test_missed_questions_come_back_first(self):
        session = modules.start_assessment(self.learner, "net06", seed=1)
        missed = session.attempts.first().params["q"]
        for attempt in session.attempts.all():
            answer(attempt, attempt.params["q"] != missed)
        again = modules.start_assessment(self.learner, "net06", seed=5)
        self.assertEqual(again.attempts.first().params["q"], missed)

    def test_lab_activity_counts_in_the_streak_and_history(self):
        attempt = lab_runs.start(self.learner, "sw-vlan", "guided", seed=2)
        lab_runs.verify(attempt, lab_runs.built(attempt)["solution"], {})
        data = mastery_map.overview(self.learner)
        self.assertEqual(data["streak"], 1)
        self.assertEqual(data["recent"][0]["title"], "Create a VLAN")

    def test_map_has_levels_statuses_and_future_topics(self):
        levels = mastery_map.knowledge_map(self.learner)
        nodes = {n["id"]: n for level in levels for n in level}
        self.assertEqual(len(nodes), 11 + 18 + len(mastery_map.FUTURE))
        self.assertEqual(nodes["net01"]["status"], "available")
        self.assertEqual(nodes["net02"]["status"], "locked")
        self.assertEqual(nodes["OSPF"]["status"], "future")
        where = {n["id"]: i for i, level in enumerate(levels) for n in level}
        for node in nodes.values():
            for need in node["needs"]:
                self.assertLess(where[need], where[node["id"]])
        self.assertContains(self.client.get("/map/"), "Knowledge map")
