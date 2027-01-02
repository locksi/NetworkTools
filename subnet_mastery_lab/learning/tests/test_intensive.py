"""Milestone 4 through the web pages: Intensive Study, design lab, reflections, retention."""

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.test import Client, TransactionTestCase
from django.urls import reverse

from learning import learning_config as config
from learning.models import (
    ConceptReviewSchedule,
    IntensiveStudySession,
    NetworkDesignAttempt,
    PracticeSession,
    QuestionAttempt,
    ReviewAttempt,
    WrittenReflection,
)
from learning.services import intensive_study as intensive
from learning.services import kinds
from learning.services import progress_tracker as tracker
from learning.services import spaced_repetition as spacing
from learning.services import study_planner as planner

from .test_adaptive import NINE_AM, Base, Milestone3MigrationTests, post_data, right
from .schema import restore_latest
from learning.tests.base import fresh_browser


class IntensiveBase(Base):
    def start(self):
        response = self.client.post(reverse("intensive"))
        study = IntensiveStudySession.objects.get(completed_at=None)
        self.url = reverse("intensive_play", args=[study.pk])
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        return study

    def answer(self, study, how="right", seconds=40):
        """Load the page, answer its question through the form and read the feedback."""
        page = self.client.get(self.url)
        attempt = page.context["attempt"]
        self.clock.advance(seconds=seconds)
        data = post_data(attempt) if how == "right" else {"attempt": attempt.pk, "dont_know": "1"}
        response = self.client.post(self.url, data)
        self.assertEqual(response.status_code, 302, (attempt.qtype, attempt.stage))
        self.assertContains(self.client.get(response.url), "Correct" if how == "right" else "Incorrect")
        return attempt

    def work_stage(self, study, limit=None):
        study.refresh_from_db()
        stage = intensive.stage_of(study)
        for _ in range(limit or stage.target):
            self.answer(study)
        return stage

    def advance(self, study):
        study.refresh_from_db()
        self.client.post(self.url, {"advance": study.current})
        study.refresh_from_db()


class SessionTests(IntensiveBase):
    def test_roadmap_totals_three_hours_at_every_level(self):
        for minutes in config.INTENSIVE_MINUTES.values():
            self.assertEqual((sum(minutes), len(minutes)), (180, len(config.INTENSIVE_STAGES)))

    def test_questions_are_made_one_at_a_time(self):
        study = self.start()
        self.assertEqual((study.level, study.stages.count()), ("beginner", 9))
        self.client.get(self.url)
        self.client.get(self.url)  # a reload does not add another
        self.assertEqual(QuestionAttempt.objects.count(), 1)

    def test_assessment_covers_six_different_topics(self):
        study = self.start()
        topics = [self.answer(study).topic for _ in range(6)]
        self.assertEqual(sorted(topics), sorted(["cidr", "mask", "network", "broadcast", "hosts", "boundaries"]))

    def test_a_whole_session(self):
        study = self.start()
        seen = []
        for number in range(1, 10):
            study.refresh_from_db()
            self.assertEqual(study.current, number)
            stage = intensive.stage_of(study)
            if stage.is_break:
                self.assertContains(self.client.get(self.url), "End the break")
                self.clock.advance(seconds=200)
            else:
                self.work_stage(study)
                seen.append(stage.key)
                self.assertContains(self.client.get(self.url),
                                    "Finish the session" if stage.key == "final" else "Next stage")
            self.advance(study)
        self.assertEqual(seen, ["assess", "found", "solo", "design", "practical", "final"])
        self.assertIsNotNone(study.completed_at)
        self.assertFalse(study.ended_early)
        topics = set(QuestionAttempt.objects.values_list("topic", flat=True))
        self.assertTrue({"vlsm", "trouble", "summary", "network"} <= topics)
        page = self.client.get(self.url)
        self.assertContains(page, "Intensive Study summary")
        self.assertEqual(page.context["summary"]["final"]["independent"], 8)
        self.assertEqual(page.context["summary"]["break_minutes"], 10)
        self.assertContains(fresh_browser().get(reverse("dashboard")), "Sessions completed: 1")

    def test_time_is_counted_per_stage_and_breaks_separately(self):
        study = self.start()
        self.answer(study, seconds=90)
        self.assertEqual(intensive.times(study), (90, 0))
        self.clock.advance(hours=3)  # walked away: only the idle limit counts
        self.client.get(self.url)
        self.assertEqual(intensive.times(study), (90 + config.IDLE_CAP_SECONDS, 0))
        self.advance(study)
        self.advance(study)  # into the break
        self.clock.advance(seconds=250)
        self.client.post(reverse("intensive_beat", args=[study.pk]))
        self.assertEqual(intensive.times(study)[1], 250)

    def test_pause_stops_the_clock_and_resume_keeps_the_question(self):
        study = self.start()
        self.client.get(self.url)
        question = QuestionAttempt.objects.get()
        self.clock.advance(seconds=30)
        self.client.post(self.url, {"pause": "1"})
        self.clock.advance(days=2)
        page = self.client.get(self.url)
        self.assertContains(page, "Paused")
        self.assertNotContains(page, 'name="attempt"')
        self.client.post(self.url, post_data(question))  # answering while paused does nothing
        self.assertTrue(QuestionAttempt.objects.get().is_open)
        self.client.post(self.url, {"resume": "1"})
        self.assertEqual(self.client.get(self.url).context["attempt"].pk, question.pk)
        self.assertEqual(intensive.times(study), (30, 0))

    def test_resumes_from_a_fresh_browser_and_only_one_can_be_open(self):
        study = self.start()
        self.answer(study)
        other = fresh_browser()
        self.assertEqual(other.post(reverse("intensive")).url, self.url)
        self.assertContains(other.get(reverse("dashboard")), "Resume session")
        with self.assertRaises(IntegrityError), transaction.atomic():
            IntensiveStudySession.objects.create(
                learner=self.learner, level="beginner",
                session=PracticeSession.objects.create(learner=self.learner, mode="intensive"))

    def test_stale_advance_and_resubmission_change_nothing(self):
        study = self.start()
        attempt = self.answer(study)
        self.client.post(self.url, post_data(attempt))
        attempt.refresh_from_db()
        self.assertEqual(attempt.submissions, 1)
        self.client.post(self.url, {"advance": 1})
        self.client.post(self.url, {"advance": 1})
        study.refresh_from_db()
        self.assertEqual(study.current, 2)

    def test_stopping_early_keeps_answers_and_scores_nothing_unanswered(self):
        study = self.start()
        self.answer(study)
        self.client.get(self.url)  # a second question is now open
        self.client.post(self.url, {"stop": "1"})
        study.refresh_from_db()
        self.assertTrue(study.ended_early)
        self.assertEqual(list(QuestionAttempt.objects.values_list("is_correct", flat=True)), [True])
        self.assertEqual([s.status for s in study.stages.all()], ["done"] + ["skipped"] * 8)
        self.assertContains(self.client.get(self.url), "ended early")

    def test_practice_stages_offer_more_but_assessments_do_not(self):
        study = self.start()
        self.work_stage(study)
        self.client.post(self.url, {"more": "1"})
        study.refresh_from_db()
        self.assertEqual(intensive.stage_of(study).target, 6)
        self.advance(study)
        self.work_stage(study)
        self.client.post(self.url, {"more": "1"})
        study.refresh_from_db()
        self.assertEqual(intensive.stage_of(study).target, 12 + config.EXTRA_QUESTIONS)

    def test_assessment_questions_allow_no_help_and_lock_reference_pages(self):
        study = self.start()
        page = self.client.get(self.url)
        self.assertNotContains(page, "Show a hint")
        attempt = page.context["attempt"]
        for name in ("design", "explain", "explorer"):
            self.assertContains(self.client.get(reverse(name)), "Return to Intensive Study")
        self.client.post(self.url, {"attempt": attempt.pk, "solution": "1"})
        attempt.refresh_from_db()
        self.assertTrue(attempt.is_open and not attempt.help_used)

    def test_weak_topic_drives_the_foundation_stage(self):
        self.practise("cidr", count=6)
        self.practise("mask", count=6)
        self.practise("broadcast", count=6)
        self.practise("hosts", count=6)
        self.practise("network", count=4, correct=False)
        study = self.start()
        self.assertIn("network", study.reasons[0].lower())
        self.advance(study)
        topics = [self.answer(study).topic for _ in range(3)]
        self.assertIn("network", topics)

    def test_the_assessment_resizes_the_remaining_plan(self):
        study = self.start()
        self.work_stage(study)
        self.advance(study)
        self.assertEqual(study.level, "intermediate")
        self.assertEqual(study.stages.get(key="design").planned_minutes, 40)

    def test_proficient_learner_gets_more_practical_time_and_harder_work(self):
        for topic in ("cidr", "mask", "network", "broadcast", "hosts"):
            self.practise(topic, count=5)
        study = self.start()
        self.assertEqual(study.level, "proficient")
        self.assertEqual(study.stages.get(key="practical").planned_minutes, 45)
        self.assertNotEqual(self.client.get(self.url).context["attempt"].difficulty, "beginner")


class RetentionTests(IntensiveBase):
    def finish_quickly(self):
        study = self.start()
        self.work_stage(study)
        self.client.post(self.url, {"stop": "1"})
        return study

    def test_same_day_review_becomes_due_after_four_hours(self):
        self.finish_quickly()
        self.assertEqual(spacing.due(self.learner), [])
        self.clock.now = NINE_AM + timedelta(hours=5)
        self.assertGreaterEqual(len(spacing.due(self.learner)), 5)
        self.assertContains(self.client.get(reverse("review")), "Start Review")

    def test_extra_retest_is_practice_and_advances_nothing(self):
        study = self.finish_quickly()
        self.client.post(reverse("intensive_play", args=[study.pk]), {"retest": "1"})
        session = PracticeSession.objects.get(mode="smart")
        url = reverse("study_play", args=[session.pk])
        self.assertContains(self.client.get(url), "not a scheduled review")
        for attempt in session.attempts.all():
            tracker.submit_answer(attempt.pk, right(attempt))
        self.assertFalse(ReviewAttempt.objects.exists())
        self.assertEqual(sum(s.successes for s in ConceptReviewSchedule.objects.all()), 0)

    def test_due_review_inside_a_session_counts_once(self):
        self.practise("network")
        self.jump_to_due()
        study = self.start()
        self.advance(study)
        attempt = self.answer(study)
        self.assertEqual((attempt.stage, attempt.topic), ("review", "network"))
        self.client.post(self.url, post_data(attempt))
        self.assertIsNone(planner.start_review(self.learner))
        self.assertEqual((self.schedule().successes, ReviewAttempt.objects.count()), (1, 1))

    def test_review_already_open_elsewhere_is_not_counted_twice(self):
        self.practise("network")
        self.jump_to_due()
        review = planner.start_review(self.learner, seed=1)
        study = self.start()
        self.advance(study)
        self.answer(study)
        first = review.attempts.get()
        tracker.submit_answer(first.pk, right(first))
        self.assertEqual(self.schedule().successes, 1)

    def test_advanced_topics_stay_separate_from_foundations(self):
        self.practise("network", count=6)
        before = self.row("network")
        self.practise("vlsm", count=4, correct=False)
        self.assertEqual(self.row("network")["rolling"], before["rolling"])
        self.assertEqual(self.row("vlsm")["rolling"], 0)


class DesignLabTests(IntensiveBase):
    def submit(self, blocks, action="check", parent="192.168.50.0/24"):
        return self.client.post(reverse("design"), {
            "parent": parent, "name": ["Admin", "Finance"], "hosts": ["60", "30"], "alloc": blocks, action: "1"})

    def test_invalid_then_corrected_plan(self):
        page = self.client.get(reverse("design"))
        self.assertNotContains(page, "worked plan</a></p>\n</section>")
        response = self.submit(["192.168.50.0/26", "192.168.50.32/27"])
        page = self.client.get(response.url)
        self.assertContains(page, "The plan has problems")
        self.assertContains(page, "Overlaps Finance")
        fixed = self.submit(["192.168.50.0/26", "192.168.50.64/27"])
        self.assertContains(self.client.get(fixed.url), "The plan is valid")
        self.assertEqual(list(NetworkDesignAttempt.objects.order_by("pk").values_list("valid", flat=True)),
                         [False, True])

    def test_repeat_submission_is_not_a_new_design(self):
        first = self.submit(["", ""])
        again = self.submit(["", ""])
        self.assertEqual((first.url, NetworkDesignAttempt.objects.count()), (again.url, 1))

    def test_solution_only_after_an_attempt(self):
        self.assertNotContains(self.client.get(reverse("design")), "192.168.50.64/27")
        response = self.submit(["", ""])
        self.assertNotContains(self.client.get(response.url), "192.168.50.64/27")
        pk = NetworkDesignAttempt.objects.get().pk
        self.assertContains(self.client.get(reverse("design_reveal", args=[pk])), "192.168.50.64/27")

    def test_impossible_and_malformed_plans(self):
        response = self.submit(["", ""], parent="192.168.50.0/26")
        self.assertContains(self.client.get(response.url), "No plan can work")
        pk = NetworkDesignAttempt.objects.get().pk
        self.assertContains(self.client.get(reverse("design_reveal", args=[pk]), follow=True), "No valid plan exists")
        self.assertContains(self.submit(["", ""], parent="192.168.50.9/24"), "has host bits set")

    def test_add_row_new_exercise_demo_and_targeted_exercise(self):
        self.assertContains(self.submit(["", ""], "add"), "Segment 3")
        self.assertContains(self.client.post(reverse("design"), {"new": "1", "difficulty": "advanced"}), "Segment 4")
        self.assertContains(self.client.get(reverse("design_demo")), "Place Administration")
        response = self.client.post(reverse("design"), {"qtype": "ts_gateway", "difficulty": "beginner"})
        self.assertContains(self.client.get(response.url), "Default gateway")
        self.assertFalse(NetworkDesignAttempt.objects.exists())


class ReflectionTests(IntensiveBase):
    def test_write_then_compare_and_never_scored(self):
        page = self.client.get(reverse("explain") + "?kind=network")
        self.assertNotContains(page, "Worked answer")
        data = {"kind": "network", "seed": page.context["seed"], "text": "too short"}
        self.assertContains(self.client.post(reverse("explain"), data), "at least a sentence")
        data["text"] = "The /26 mask gives blocks of 64, so the address falls in the second block."
        response = self.client.post(reverse("explain"), data)
        self.assertContains(self.client.get(response.url), "Worked answer")
        self.client.post(response.url, {"item": ["Block size", "Subnet mask", "made up"]})
        saved = WrittenReflection.objects.get()
        self.assertEqual((saved.checked, saved.assessed), (["Subnet mask", "Block size"], True))
        self.assertEqual(tracker.answered_attempts(self.learner), [])


class Milestone4MigrationTests(TransactionTestCase):
    serialized_rollback = True
    migrate = Milestone3MigrationTests.migrate

    def test_milestone_3_records_survive(self):
        self.addCleanup(restore_latest)
        apps = self.migrate("0004_milestone3")
        learner = apps.get_model("learning", "LearnerProfile").objects.create(name="Old learner")
        model = apps.get_model("learning", "ConceptReviewSchedule")
        model.objects.create(learner=learner, topic="network", stage=3, successes=3,
                             due_at=NINE_AM, learned_at=NINE_AM)
        apps = self.migrate("0005_milestone4")
        kept = apps.get_model("learning", "ConceptReviewSchedule").objects.get()
        self.assertEqual((kept.topic, kept.stage, kept.successes), ("network", 3, 3))
        self.assertEqual(apps.get_model("learning", "IntensiveStudySession").objects.count(), 0)


class LessonPageTests(IntensiveBase):
    def test_every_module_six_lesson_can_be_completed(self):
        from learning.services import lessons

        for slug in [l.slug for l in lessons.LESSONS if l.module == 6]:
            url = reverse("lesson", args=[slug])
            self.client.get(url)
            progress = self.learner.lessons.get(slug=slug)
            for step in lessons.STEPS[:-1]:
                if step in lessons.QUESTION_STEPS:
                    while True:
                        self.assertEqual(self.client.get(f"{url}?step={step}").status_code, 200)
                        progress.refresh_from_db()
                        attempt = lessons.stage_attempts(progress, step).filter(is_correct=None).first()
                        self.client.post(url, {**post_data(attempt), "step": step})
                        if not lessons.stage_attempts(progress, step).filter(is_correct=None).exists():
                            break
                    if step != "check":
                        self.client.post(url, {"continue": "1", "step": step})
                else:
                    self.assertEqual(self.client.get(f"{url}?step={step}").status_code, 200)
                    self.client.post(url, {"continue": "1", "step": step})
            progress.refresh_from_db()
            self.assertEqual((progress.check_score, progress.check_total),
                             (len(lessons.BY_SLUG[slug].check),) * 2, slug)
