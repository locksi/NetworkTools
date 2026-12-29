"""Concept-level spaced review.

A "concept" is a topic (network addresses, masks, ...). Reviews always use newly
generated questions. Only a question created *as a review* can advance a
schedule, so ordinary practice and historical records never count as one.

Nothing runs in the background: a review is due when ``due_at`` has passed, and
stays due until it is answered.
"""

from datetime import datetime, time, timedelta

from django.db import transaction
from django.utils import timezone

from .. import learning_config as config
from ..models import ConceptReviewSchedule, PracticeSession, QuestionAttempt, ReviewAttempt

SCORED_MODES = ("practice", "recall", "lesson", "review", "smart", "intensive", "assess")
UNSCORED_STAGES = ("intro", "guided")

SUCCESS, HELD, FAILED, SUPERSEDED = "success", "held", "failed", "superseded"
OUTCOME_LABELS = {
    SUCCESS: "Recalled independently",
    HELD: "Correct, but helped or unsure: stage not advanced",
    FAILED: "Not recalled",
    SUPERSEDED: "Already reviewed elsewhere: schedule unchanged",
}


def in_study_hours(moment):
    """Move a time that falls overnight to the next morning, in the learner's zone."""
    zone = timezone.get_current_timezone()
    local = moment.astimezone(zone)
    start, end = config.STUDY_HOURS
    if start <= local.hour < end:
        return moment
    day = local.date() + timedelta(days=1) if local.hour >= end else local.date()
    return datetime.combine(day, time(start), tzinfo=zone)


def interval_after(stage):
    return config.REVIEW_INTERVALS[min(stage, len(config.REVIEW_INTERVALS) - 1)]


def is_scored(attempt):
    return attempt.session.mode in SCORED_MODES and attempt.stage not in UNSCORED_STAGES


def _create(learner, topic, learned_at):
    schedule, _ = ConceptReviewSchedule.objects.get_or_create(
        learner=learner,
        topic=topic,
        defaults={"learned_at": learned_at, "due_at": in_study_hours(learned_at + interval_after(0))},
    )
    return schedule


def ensure(learner, topic, when):
    """Schedule a first review for a concept met outside quiz questions. Credits nothing."""
    return _create(learner, topic, when)


@transaction.atomic
def sync(learner):
    """Give every studied concept a schedule, including ones studied before Milestone 3.

    No review is credited: the first one is simply due from when learning began.
    """
    have = set(learner.review_schedules.values_list("topic", flat=True))
    history = (
        QuestionAttempt.objects.filter(
            session__learner=learner, session__mode__in=SCORED_MODES, is_correct__isnull=False
        )
        .exclude(stage__in=UNSCORED_STAGES)
        .exclude(topic__in=have)
        .order_by("answered_at", "pk")
        .values_list("topic", "answered_at")
    )
    for topic, answered_at in history:
        if topic not in have:
            _create(learner, topic, answered_at)
            have.add(topic)


def due(learner, now=None):
    """Due schedules, most urgent first: repeated failures, then relatively latest."""
    now = now or timezone.now()

    def urgency(s):
        return (-s.consecutive_failures, -((now - s.due_at) / interval_after(s.stage)), s.topic)

    return sorted(learner.review_schedules.filter(due_at__lte=now), key=urgency)


def is_overdue(schedule, now=None):
    return (now or timezone.now()) - schedule.due_at > config.OVERDUE_AFTER


def link(schedule, attempt):
    """Mark a freshly generated question as the review of a schedule."""
    return ReviewAttempt.objects.create(
        schedule=schedule, attempt=attempt, version=schedule.version,
        stage_before=schedule.stage, due_before=schedule.due_at,
    )


@transaction.atomic
def record(attempt):
    """Update schedules after any question is closed. Safe to call more than once."""
    if attempt.is_open or not is_scored(attempt):
        return
    review = ReviewAttempt.objects.filter(attempt=attempt).select_related("schedule").first()
    if review:
        _apply(review, attempt)
    elif attempt.session.mode != PracticeSession.Mode.REVIEW:
        _note_practice(attempt)


def _apply(review, attempt):
    now = attempt.answered_at
    # Claim the row so that a repeated or concurrent request cannot apply it twice.
    if not ReviewAttempt.objects.filter(pk=review.pk, reviewed_at=None).update(reviewed_at=now):
        return
    schedule = ConceptReviewSchedule.objects.get(pk=review.schedule_id)
    review.reviewed_at = now

    if review.version != schedule.version:
        review.outcome, review.stage_after, review.next_due = SUPERSEDED, schedule.stage, schedule.due_at
        review.save()
        return

    if attempt.independent and not attempt.unsure:
        outcome = SUCCESS
        schedule.stage += 1
        schedule.successes += 1
        schedule.consecutive_failures = 0
        schedule.last_success_at = now
        schedule.longest_delay = max(schedule.longest_delay, now - schedule.learned_at)
        wait = interval_after(schedule.stage)
    elif attempt.is_correct:
        outcome = HELD
        schedule.consecutive_failures = 0
        wait = config.HELD_INTERVAL
    else:
        outcome = FAILED
        schedule.failures += 1
        schedule.consecutive_failures += 1
        schedule.focus_prefix = attempt.prefix
        repeated = schedule.consecutive_failures >= config.REPEATED_FAILURES
        schedule.stage = 0 if repeated else max(0, schedule.stage - 1)
        wait = config.REPEATED_FAILURE_INTERVAL if repeated else config.FAILED_INTERVAL

    schedule.last_reviewed_at = now
    schedule.due_at = in_study_hours(now + wait)
    schedule.version += 1
    schedule.save()
    review.outcome, review.stage_after, review.next_due = outcome, schedule.stage, schedule.due_at
    review.save()


def _note_practice(attempt):
    """Ordinary answers never advance a review; repeated errors bring it forward."""
    learner = attempt.session.learner
    schedule = _create(learner, attempt.topic, attempt.answered_at)
    if attempt.is_correct:
        return
    recent = list(
        QuestionAttempt.objects.filter(
            session__learner=learner, session__mode__in=SCORED_MODES,
            topic=attempt.topic, is_correct__isnull=False,
        )
        .exclude(stage__in=UNSCORED_STAGES)
        .order_by("-answered_at", "-pk")[:3]
    )
    if sum(not a.is_correct for a in recent) >= config.REPEATED_ERRORS:
        sooner = in_study_hours(attempt.answered_at + config.FAILED_INTERVAL)
        schedule.focus_prefix = attempt.prefix
        schedule.due_at = min(schedule.due_at, sooner)
        schedule.save(update_fields=["focus_prefix", "due_at"])
