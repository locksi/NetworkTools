"""Milestone 3: spaced review, adaptive selection, mastery and Smart Study.

Time is controlled by replacing django.utils.timezone.now; nothing sleeps.
"""

import re
import zoneinfo
from datetime import datetime, timedelta
from unittest import mock

from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from learning import learning_config as config
from learning.models import (
    ConceptReviewSchedule,
    LearnerProfile,
    PracticeSession,
    QuestionAttempt,
    ReviewAttempt,
)
from learning.services import adaptive_engine as adaptive
from learning.services import kinds
from learning.services import progress_tracker as tracker
from learning.services import retention_tracker as retention
from learning.services import spaced_repetition as spacing
from learning.services import study_planner as planner
from .schema import restore_latest
from learning.tests.base import SignedInTestCase as TestCase  # noqa: F811

Mode = PracticeSession.Mode
JAMAICA = zoneinfo.ZoneInfo("America/Jamaica")
NINE_AM = datetime(2026, 3, 2, 9, 0, tzinfo=JAMAICA)


def right(attempt):
    """A complete correct submission, as a {field: value} mapping."""
    kind = kinds.get(attempt.qtype)
    expected = kind.expected(attempt)
    if attempt.qtype == "spot":
        return dict(expected)
    return {k: (str(v) if not isinstance(v, str) else v) for k, v in expected.items()}


def post_data(attempt):
    data = {"attempt": attempt.pk}
    if attempt.qtype == "table":
        for name, value in right(attempt).items():
            data[name] = value
        return data
    data.update(right(attempt))
    return data


class Clock:
    def __init__(self, test, start=NINE_AM):
        self.now = start
        patcher = mock.patch("django.utils.timezone.now", side_effect=lambda: self.now)
        patcher.start()
        test.addCleanup(patcher.stop)

    def advance(self, **kwargs):
        self.now += timedelta(**kwargs)
        return self.now


class Base(TestCase):
    def setUp(self):
        self.clock = Clock(self)
        self.learner = LearnerProfile.local()
        timezone.activate(JAMAICA)
        self.addCleanup(timezone.deactivate)

    def practise(self, topic="network", count=1, correct=True, hint=False, unsure=False, difficulty="beginner"):
        qtype = planner.REVIEW_TYPES[topic][0]
        for _ in range(count):
            attempt = tracker.start_practice(self.learner, qtype, difficulty)
            if hint:
                tracker.request_hint(attempt)
            if correct:
                tracker.submit_answer(attempt.pk, right(attempt), unsure=unsure)
            else:
                tracker.give_up(attempt.pk)
        return attempt

    def schedule(self, topic="network"):
        return ConceptReviewSchedule.objects.get(learner=self.learner, topic=topic)

    def review(self, how="right"):
        """Run the next review session, answering every question the same way."""
        session = planner.start_review(self.learner, seed=1)
        self.assertIsNotNone(session, "expected something to be due")
        attempts = list(session.attempts.filter(is_correct=None))
        for attempt in attempts:
            if how == "right":
                tracker.submit_answer(attempt.pk, right(attempt))
            elif how == "unsure":
                tracker.submit_answer(attempt.pk, right(attempt), unsure=True)
            else:
                tracker.give_up(attempt.pk)
        return session

    def jump_to_due(self, topic="network"):
        self.clock.now = max(self.clock.now, self.schedule(topic).due_at) + timedelta(minutes=1)

    def row(self, topic="network"):
        return next(r for r in tracker.topic_progress(self.learner) if r["slug"] == topic)


class SchedulingTests(Base):
    def test_first_review_is_four_hours_after_learning(self):
        self.practise()
        schedule = self.schedule()
        self.assertEqual(schedule.due_at, NINE_AM + timedelta(hours=4))
        self.assertEqual((schedule.stage, schedule.successes), (0, 0))
        self.assertEqual(spacing.due(self.learner), [])

    def test_becomes_due_exactly_on_time(self):
        self.practise()
        self.clock.now = NINE_AM + timedelta(hours=3, minutes=59)
        self.assertIsNone(planner.start_review(self.learner))
        self.clock.now = NINE_AM + timedelta(hours=4)
        self.assertEqual([s.topic for s in spacing.due(self.learner)], ["network"])

    def test_independent_recall_advances_through_the_intervals(self):
        self.practise()
        for stage, wait in enumerate(
                [timedelta(days=1), timedelta(days=3), timedelta(days=7), timedelta(days=14)], start=1):
            self.jump_to_due()
            answered = self.clock.now
            self.review()
            schedule = self.schedule()
            self.assertEqual((schedule.stage, schedule.successes), (stage, stage))
            self.assertEqual(schedule.due_at, spacing.in_study_hours(answered + wait))
        self.assertGreaterEqual(self.schedule().longest_delay, timedelta(days=11))

    def test_hint_or_help_does_not_advance(self):
        self.practise()
        self.jump_to_due()
        session = planner.start_review(self.learner, seed=1)
        attempt = session.attempts.get()
        tracker.mark_shown(attempt)
        QuestionAttempt.objects.filter(pk=attempt.pk).update(help_used=True)
        tracker.submit_answer(attempt.pk, right(attempt))
        schedule = self.schedule()
        self.assertEqual((schedule.stage, schedule.successes), (0, 0))
        self.assertEqual(schedule.due_at, spacing.in_study_hours(self.clock.now + config.HELD_INTERVAL))
        self.assertEqual(ReviewAttempt.objects.get().outcome, spacing.HELD)

    def test_unsure_does_not_advance(self):
        self.practise()
        self.jump_to_due()
        self.review("unsure")
        self.assertEqual((self.schedule().stage, self.schedule().successes), (0, 0))
        self.assertEqual(ReviewAttempt.objects.get().outcome, spacing.HELD)

    def test_failure_schedules_earlier_and_repeats_restart_the_ladder(self):
        self.practise()
        for _ in range(3):
            self.jump_to_due()
            self.review()
        self.assertEqual(self.schedule().stage, 3)
        self.jump_to_due()
        self.review("wrong")
        schedule = self.schedule()
        self.assertEqual((schedule.stage, schedule.consecutive_failures), (2, 1))
        self.assertEqual(schedule.due_at, spacing.in_study_hours(self.clock.now + config.FAILED_INTERVAL))
        self.jump_to_due()
        self.review("wrong")
        schedule = self.schedule()
        self.assertEqual((schedule.stage, schedule.consecutive_failures), (0, 2))
        self.assertEqual(schedule.due_at,
                         spacing.in_study_hours(self.clock.now + config.REPEATED_FAILURE_INTERVAL))

    def test_overdue_stays_due_through_days_of_inactivity(self):
        self.practise()
        self.clock.advance(days=12)
        schedule = self.schedule()
        self.assertEqual([s.pk for s in spacing.due(self.learner)], [schedule.pk])
        self.assertTrue(spacing.is_overdue(schedule))
        self.assertEqual((schedule.stage, schedule.successes), (0, 0))
        self.assertEqual(retention.retention(schedule), retention.OVERDUE)
        self.review()
        # A long gap moves one stage, and the next interval counts from today.
        self.assertEqual(self.schedule().stage, 1)
        self.assertEqual(self.schedule().due_at, spacing.in_study_hours(self.clock.now + timedelta(days=1)))

    def test_backlog_is_limited(self):
        for topic in ("binary", "cidr", "mask", "network", "broadcast", "hosts", "boundaries", "mixed"):
            self.practise(topic)
        self.clock.advance(days=30)
        self.assertEqual(len(spacing.due(self.learner)), 8)
        session = planner.start_review(self.learner, seed=1)
        self.assertEqual(session.attempts.count(), config.REVIEW_BATCH)
        items, _ = planner.plan(self.learner, "quick")
        self.assertLessEqual(sum(i["role"] == "review" for i in items), 2)

    def test_overnight_times_move_to_morning_in_jamaica(self):
        self.clock.now = datetime(2026, 3, 2, 20, 30, tzinfo=JAMAICA)
        self.practise()  # four hours later would be 00:30
        due = self.schedule().due_at.astimezone(JAMAICA)
        self.assertEqual((due.date().isoformat(), due.hour, due.minute), ("2026-03-03", 7, 0))
        early = datetime(2026, 3, 3, 2, 0, tzinfo=JAMAICA)
        self.assertEqual(spacing.in_study_hours(early), datetime(2026, 3, 3, 7, 0, tzinfo=JAMAICA))

    def test_study_hours_follow_the_active_zone_across_a_date_change(self):
        moment = datetime(2026, 3, 2, 3, 0, tzinfo=zoneinfo.ZoneInfo("UTC"))  # 22:00 in Jamaica
        self.assertEqual(spacing.in_study_hours(moment).astimezone(JAMAICA).day, 2)
        self.assertEqual(spacing.in_study_hours(moment).astimezone(JAMAICA).hour, 7)
        with timezone.override(zoneinfo.ZoneInfo("Asia/Tokyo")):  # noon there
            self.assertEqual(spacing.in_study_hours(moment), moment)

    def test_practice_never_advances_a_review(self):
        self.practise(count=3)
        self.clock.advance(days=5)
        self.practise(count=3)
        self.assertEqual((self.schedule().stage, self.schedule().successes), (0, 0))
        self.assertEqual(len(spacing.due(self.learner)), 1)

    def test_repeated_errors_in_practice_bring_the_review_forward(self):
        self.practise()
        self.jump_to_due()
        self.review()
        self.jump_to_due()
        self.review()  # next review is now 3 days away
        attempt = self.practise(count=2, correct=False)
        schedule = self.schedule()
        self.assertEqual(schedule.due_at, spacing.in_study_hours(self.clock.now + config.FAILED_INTERVAL))
        self.assertEqual((schedule.focus_prefix, schedule.stage), (attempt.prefix, 2))

    def test_review_targets_the_prefix_that_was_missed(self):
        self.practise(difficulty="intermediate")
        self.jump_to_due()
        self.review("wrong")
        missed = self.schedule().focus_prefix
        self.jump_to_due()
        session = planner.start_review(self.learner, seed=3)
        self.assertEqual(session.attempts.get().prefix, missed)

    def test_reviews_use_fresh_questions(self):
        first = self.practise()
        seen = {(first.qtype, first.ip, first.prefix)}
        for _ in range(4):
            self.jump_to_due()
            attempt = self.review().attempts.get()
            key = (attempt.qtype, attempt.ip, attempt.prefix)
            self.assertNotIn(key, seen)
            seen.add(key)


class DuplicateProtectionTests(Base):
    def test_resubmitting_does_not_advance_twice(self):
        self.practise()
        self.jump_to_due()
        session = self.review()
        attempt = session.attempts.get()
        before = self.schedule()
        tracker.submit_answer(attempt.pk, right(attempt))
        tracker.give_up(attempt.pk)
        attempt.refresh_from_db()
        spacing.record(attempt)
        after = self.schedule()
        self.assertEqual((after.stage, after.successes, after.version, after.due_at),
                         (before.stage, before.successes, before.version, before.due_at))

    def test_a_stale_second_review_of_the_same_stage_changes_nothing(self):
        self.practise()
        self.jump_to_due()
        review = planner.start_review(self.learner, seed=1)
        smart = planner.start_smart(self.learner, "quick", seed=2)
        first = review.attempts.get()
        second = smart.attempts.get(stage="review")
        tracker.submit_answer(first.pk, right(first))
        tracker.submit_answer(second.pk, right(second))
        self.assertEqual((self.schedule().stage, self.schedule().successes), (1, 1))
        self.assertEqual(ReviewAttempt.objects.get(attempt=second).outcome, spacing.SUPERSEDED)

    def test_only_one_open_session_of_each_kind(self):
        PracticeSession.objects.create(learner=self.learner, mode=Mode.REVIEW)
        with self.assertRaises(IntegrityError), transaction.atomic():
            PracticeSession.objects.create(learner=self.learner, mode=Mode.REVIEW)

    def test_resume_returns_the_same_questions(self):
        self.practise()
        self.jump_to_due()
        first = planner.start_review(self.learner)
        ids = list(first.attempts.values_list("pk", flat=True))
        self.clock.advance(days=2)
        again = planner.start_review(self.learner)
        self.assertEqual((again.pk, list(again.attempts.values_list("pk", flat=True))), (first.pk, ids))
        self.assertEqual(ReviewAttempt.objects.count(), 1)


class MasteryTests(Base):
    def test_one_sitting_can_never_be_mastery(self):
        self.practise(count=15)
        row = self.row()
        self.assertEqual(row["status"], retention.PENDING)
        self.assertEqual(row["retention"], retention.NOT_DEMONSTRATED)
        self.assertTrue(row["initial"] and row["independent_ok"])
        self.assertFalse(row["retained"])

    def test_mastery_needs_delayed_reviews(self):
        self.practise(count=10)
        for _ in range(2):  # +4 hours, then +1 day
            self.jump_to_due()
            self.review()
        self.assertEqual(self.row()["status"], retention.PENDING)
        self.assertTrue(self.row()["retained"])
        self.jump_to_due()  # +3 days
        self.review()
        row = self.row()
        self.assertEqual(row["status"], retention.MASTERED)
        self.assertEqual(row["missing"], [])
        self.assertIn(row["retention"], (retention.RETAINING, retention.STRONG))

    def test_old_answers_are_not_counted_as_reviews(self):
        """History from before Milestone 3, spread over two weeks."""
        self.practise(count=12)
        for n, attempt in enumerate(QuestionAttempt.objects.order_by("pk")):
            attempt.answered_at = NINE_AM - timedelta(days=14 - n)
            attempt.save(update_fields=["answered_at"])
        ConceptReviewSchedule.objects.all().delete()
        spacing.sync(self.learner)
        schedule = self.schedule()
        self.assertEqual((schedule.successes, schedule.stage, ReviewAttempt.objects.count()), (0, 0, 0))
        self.assertTrue(spacing.is_overdue(schedule))
        self.assertEqual(self.row()["status"], retention.PENDING)

    def test_weakened_topic_needs_review(self):
        self.practise(count=10)
        self.practise(count=4, correct=False)
        self.assertEqual(self.row()["status"], retention.NEEDS_REVIEW)

    def test_assisted_answers_are_not_proficiency(self):
        self.practise(count=12, hint=True)
        row = self.row()
        self.assertEqual(row["status"], retention.LEARNING)
        self.assertTrue(row["initial"])
        self.assertFalse(row["independent_ok"])


class AdaptiveTests(Base):
    def test_promotion_needs_a_full_window(self):
        self.practise(count=4)
        self.assertEqual(self.row()["difficulty"], "beginner")
        self.practise(count=1)
        self.assertEqual(self.row()["difficulty"], "intermediate")
        self.practise(count=1, difficulty="intermediate")
        self.assertEqual(self.row()["difficulty"], "intermediate")
        self.practise(count=4, difficulty="intermediate")
        self.assertEqual(self.row()["difficulty"], "advanced")

    def test_one_mistake_does_not_demote_but_repeated_ones_do(self):
        self.practise(count=5)
        self.practise(count=3, difficulty="intermediate")
        self.practise(correct=False, difficulty="intermediate")
        self.assertEqual(self.row()["difficulty"], "intermediate")
        self.practise(count=3, correct=False, difficulty="intermediate")
        self.assertEqual(self.row()["difficulty"], "beginner")

    def test_hints_and_guesses_do_not_promote(self):
        self.practise(count=10, hint=True)
        self.practise(count=10, unsure=True)
        self.assertEqual(self.row()["difficulty"], "beginner")

    def test_success_at_a_harder_level_counts(self):
        self.practise(count=5, difficulty="advanced")
        self.assertEqual(self.row()["difficulty"], "intermediate")

    def test_new_learner_session_covers_several_topics(self):
        items, _ = planner.plan(self.learner, "standard")
        self.assertEqual({i["topic"] for i in items if i["role"] == "new"}, {"binary", "cidr", "mask"})

    def test_no_activity(self):
        ranked = tracker.priorities(self.learner)
        self.assertEqual(ranked[0]["topic"], "binary")
        self.assertIn("have not practised", ranked[0]["reason"])
        self.assertEqual({p["difficulty"] for p in ranked}, {"beginner"})
        self.assertIsNone(planner.start_review(self.learner))

    def test_diagnostic_only(self):
        session = tracker.start_diagnostic(self.learner)
        for attempt in session.attempts.all():
            if attempt.topic == "broadcast":
                tracker.give_up(attempt.pk)
            else:
                tracker.submit_answer(attempt.pk, right(attempt))
        top = tracker.priorities(self.learner)[0]
        self.assertEqual(top["topic"], "broadcast")
        self.assertRegex(top["reason"], r"You missed (\d+) of \1 broadcast addresses questions in the diagnostic")
        self.assertEqual(self.row("mask")["difficulty"], "intermediate")
        self.assertEqual(self.row("broadcast")["difficulty"], "beginner")
        self.assertFalse(ConceptReviewSchedule.objects.exists())

    def test_weak_concept_is_selected_with_a_traceable_reason(self):
        self.practise("mask", count=5)
        self.practise("network", count=3, correct=False)
        top = tracker.priorities(self.learner)[0]
        self.assertEqual(top["topic"], "network")
        self.assertEqual(top["reason"], "You missed 3 of your last 3 network addresses questions.")
        items, reasons = planner.plan(self.learner, "standard")
        weak = [i["topic"] for i in items if i["role"] == "weak"]
        self.assertEqual(weak.count("network"), config.MAX_PER_CONCEPT)
        self.assertIn(top["reason"], reasons)

    def test_one_weak_concept_does_not_fill_the_session(self):
        self.practise("network", count=4, correct=False)
        items, _ = planner.plan(self.learner, "focused")
        focus = [i for i in items if i["role"] == "weak"]
        self.assertEqual({i["topic"] for i in focus}, {"network"})
        self.assertLessEqual(len(focus), config.MAX_PER_CONCEPT)
        self.assertGreater(len({i["topic"] for i in items}), 3)
        self.assertEqual(len(items), config.SESSION_LENGTHS["focused"][2])

    def test_reasons_keep_acronyms_and_admit_thin_evidence(self):
        self.practise("cidr", count=2)
        reason = next(p["reason"] for p in tracker.priorities(self.learner) if p["topic"] == "cidr")
        self.assertEqual(reason, "Only 2 CIDR interpretation answers so far: not enough to judge yet.")

    def test_assisted_only_topic_is_reported_as_unproven(self):
        self.practise(count=3, hint=True)
        top = tracker.priorities(self.learner)[0]
        self.assertEqual(top["reason"], "You have not yet demonstrated network addresses without help.")

    def test_excellent_learner_gets_new_and_harder_work(self):
        topics = ("binary", "cidr", "mask", "network", "broadcast", "hosts", "boundaries", "mixed",
                  "vlsm", "summary", "trouble")  # the last three arrived with Milestone 4
        for topic in topics:
            self.practise(topic, count=5)
        items, _ = planner.plan(self.learner, "standard")
        self.assertIn("intermediate", {i["difficulty"] for i in items})
        # Everything has been practised, so "new" work is a step above the current level.
        new = [i for i in items if i["role"] == "new"]
        self.assertTrue(new)
        self.assertEqual({i["difficulty"] for i in new}, {"advanced"})
        self.assertIn("harder", new[0]["reason"])

    def test_sessions_do_not_repeat_identical_questions(self):
        self.practise(count=3, correct=False)
        seen = []
        for seed in range(4):
            session = planner.start_smart(self.learner, "focused", seed=seed)
            seen += [(a.qtype, a.ip, a.prefix, str(a.params)) for a in session.attempts.all()]
            planner.stop(session)
            self.practise(count=1)
        repeated = len(seen) - len(set(seen))
        self.assertEqual(repeated, 0)


class SmartStudyTests(Base):
    def test_session_has_reviews_weak_new_and_recap(self):
        self.practise("mask")
        self.practise("network", count=3, correct=False)
        self.clock.advance(days=1)
        session = planner.start_smart(self.learner, "standard", seed=1)
        roles = [a.stage for a in session.attempts.all()]
        self.assertEqual(len(roles), config.SESSION_LENGTHS["standard"][2])
        self.assertEqual(sorted(set(roles), key=roles.index), ["review", "weak", "new", "recap"])

    def test_without_due_reviews_no_fake_ones_are_made(self):
        self.practise()
        session = planner.start_smart(self.learner, "quick", seed=1)
        self.assertFalse(session.attempts.filter(stage="review").exists())
        self.assertFalse(ReviewAttempt.objects.exists())

    def test_budget_uses_recent_response_times(self):
        self.assertEqual(planner.question_budget(self.learner, "quick"), (5, False))
        self.practise(count=config.TIMING_MIN_SAMPLES)
        QuestionAttempt.objects.update(seconds=60)
        self.assertEqual(planner.question_budget(self.learner, "quick"), (5, True))
        self.assertEqual(planner.question_budget(self.learner, "standard"), (15, True))
        QuestionAttempt.objects.update(seconds=200)
        self.assertEqual(planner.question_budget(self.learner, "quick"), (config.MIN_QUESTIONS, True))

    def test_stop_discards_unanswered_and_keeps_answered(self):
        session = planner.start_smart(self.learner, "quick", seed=1)
        first = session.attempts.first()
        tracker.submit_answer(first.pk, right(first))
        planner.stop(session)
        self.assertEqual(list(session.attempts.values_list("pk", "is_correct")), [(first.pk, True)])
        summary = planner.summary(session)
        self.assertEqual((summary["attempted"], summary["independent"], summary["incorrect"]), (1, 1, 0))

    def test_full_session_through_the_pages(self):
        response = self.client.post(reverse("study"), {"length": "quick"})
        session = PracticeSession.objects.get(mode=Mode.SMART)
        url = reverse("study_play", args=[session.pk])
        self.assertRedirects(response, url, fetch_redirect_response=False)
        total = session.attempts.count()
        for number in range(total):
            self.assertContains(self.client.get(url), f"question {number + 1} of {total}")
            attempt = tracker.current_attempt(session)
            done = self.client.post(url, post_data(attempt))
            self.assertEqual(done.url, f"{url}?done={attempt.pk}")
            self.assertContains(self.client.get(done.url), "Correct")
        self.assertContains(self.client.get(url), "Session summary")
        session.refresh_from_db()
        self.assertIsNotNone(session.completed_at)

    def test_pause_keeps_place_and_posting_a_closed_question_is_harmless(self):
        self.client.post(reverse("study"), {"length": "quick"})
        session = PracticeSession.objects.get(mode=Mode.SMART)
        url = reverse("study_play", args=[session.pk])
        self.client.get(url)
        first = tracker.current_attempt(session)
        self.client.post(url, post_data(first))
        count = session.attempts.count()
        self.client.post(reverse("study"), {"length": "focused"})  # resumes, does not replace
        self.assertEqual((PracticeSession.objects.filter(mode=Mode.SMART).count(), session.attempts.count()),
                         (1, count))
        self.client.post(url, post_data(first))
        first.refresh_from_db()
        self.assertEqual(first.submissions, 1)

    def test_review_page_and_explanation_after_repeated_failures(self):
        self.practise()
        self.jump_to_due()
        self.assertContains(self.client.get(reverse("review")), "Start Review")
        for round_number in range(2):
            self.client.post(reverse("review"))
            session = PracticeSession.objects.filter(mode=Mode.REVIEW, completed_at=None).get()
            url = reverse("study_play", args=[session.pk])
            self.client.get(url)
            attempt = tracker.current_attempt(session)
            done = self.client.post(url, {"attempt": attempt.pk, "dont_know": "1"})
            page = self.client.get(done.url)
            self.assertContains(page, "Next review for")
            if round_number:
                self.assertContains(page, "The principle again")
            else:
                self.assertNotContains(page, "The principle again")
            self.jump_to_due()


class ExposureTests(Base):
    def due_review(self):
        self.practise()
        self.jump_to_due()
        session = planner.start_review(self.learner, seed=5)
        return session, reverse("study_play", args=[session.pk])

    def assert_hidden(self, page, attempt):
        html = page.content.decode()
        for value in kinds.get(attempt.qtype).expected(attempt).values():
            self.assertIsNone(re.search(rf"(?<![\d.]){re.escape(str(value))}(?![\d.])", html), value)

    def test_open_review_shows_no_answer_help_or_hidden_solution(self):
        session, url = self.due_review()
        attempt = session.attempts.get()
        page = self.client.get(url)
        self.assert_hidden(page, attempt)
        self.assertNotContains(page, "Show the solution")
        self.assertNotContains(page, "Show a hint")
        for extra in ({"hint": "1"}, {"solution": "1"}):
            self.client.post(url, {"attempt": attempt.pk, **extra})
            attempt.refresh_from_db()
            self.assertEqual((attempt.hint, attempt.help_used), ("", False))

    def test_reference_pages_are_locked_during_a_review(self):
        session, url = self.due_review()
        self.client.get(url)
        self.assertContains(self.client.get(reverse("explorer")), "Return to the session")
        self.client.post(url, {"stop": "1"})
        self.assertNotContains(self.client.get(reverse("explorer")), "Return to the session")
        self.assertEqual(len(spacing.due(self.learner)), 1)  # stopping leaves it due

    def test_summary_and_dashboard_do_not_reveal_the_open_question(self):
        session, url = self.due_review()
        attempt = session.attempts.get()
        self.client.get(url)
        for name in ("review", "dashboard", "study"):
            page = self.client.get(reverse(name))
            self.assertNotContains(page, attempt.ip)


class DashboardTests(Base):
    def test_widgets_come_from_records(self):
        page = self.client.get(reverse("dashboard"))
        self.assertContains(page, "Start Smart Study")
        self.assertContains(page, "Take the diagnostic or answer a few questions first")
        self.assertEqual(page.context["reviews"]["count"], 0)
        self.practise(count=2, correct=False)
        self.clock.advance(days=3)
        page = self.client.get(reverse("dashboard"))
        self.assertEqual((page.context["reviews"]["count"], page.context["reviews"]["overdue"]), (1, 1))
        self.assertContains(page, "Start Review")
        self.assertContains(page, "Review Overdue")

    def test_every_new_page_loads(self):
        for name in ("study", "review", "dashboard", "start"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)


class Milestone3MigrationTests(TransactionTestCase):
    serialized_rollback = True

    def migrate(self, name):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate([("learning", name)])
        return executor.loader.project_state([("learning", name)]).apps

    def test_existing_records_survive(self):
        self.addCleanup(restore_latest)
        apps = self.migrate("0003_milestone2")
        learner = apps.get_model("learning", "LearnerProfile").objects.create(name="Old learner")
        session = apps.get_model("learning", "PracticeSession").objects.create(learner=learner, mode="practice")
        apps.get_model("learning", "QuestionAttempt").objects.create(
            session=session, qtype="network", topic="network", difficulty="beginner",
            ip="10.0.0.77", prefix=26, is_correct=True, submissions=1, answered_at=timezone.now())
        apps.get_model("learning", "LessonProgress").objects.create(learner=learner, slug="cidr-prefixes")
        apps = self.migrate("0004_milestone3")
        for model, count in (("PracticeSession", 1), ("QuestionAttempt", 1), ("LessonProgress", 1),
                             ("ConceptReviewSchedule", 0), ("ReviewAttempt", 0)):
            self.assertEqual(apps.get_model("learning", model).objects.count(), count, model)
        old = apps.get_model("learning", "QuestionAttempt").objects.get()
        self.assertEqual((old.ip, old.is_correct), ("10.0.0.77", True))
