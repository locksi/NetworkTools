"""The three-hour guided session: stages, timing and question choice.

Questions are chosen one at a time from the learner's current records, so a
later stage reflects how the earlier ones went. Nothing expires: planned
minutes are guidance and no question is failed by a timer.
"""

import random
from collections import Counter

from django.db import IntegrityError, transaction
from django.utils import timezone

from .. import learning_config as config
from ..models import IntensiveStudySession, IntensiveStudyStage, PracticeSession
from . import adaptive_engine as adaptive
from . import kinds
from . import progress_tracker as tracker
from . import spaced_repetition as spacing
from . import study_planner as planner

Status = IntensiveStudyStage.Status
CORE = ("cidr", "mask", "network", "broadcast", "hosts")
FOUNDATIONS = ("binary", *CORE)
SOLO = ("network", "broadcast", "boundaries", "hosts", "mixed")
DESIGN = {
    "beginner": ("vlsm_prefix", "vlsm_next", "vlsm_fit", "vlsm_prefix", "vlsm_overlap", "vlsm_plan"),
    "other": ("vlsm_prefix", "vlsm_plan", "vlsm_overlap", "vlsm_next", "vlsm_repair", "vlsm_min"),
}
PRACTICAL = {
    "beginner": ("ts_mask", "ts_gateway", "sum_exact", "ts_p2p", "sum_possible", "ts_cause"),
    "other": ("ts_mask", "ts_gateway", "sum_exact", "ts_p2p", "sum_possible", "ts_cause",
              "vlsm_repair", "sum_cover"),
}
ASSESSMENTS = ("assess", "final")
GUIDED = ("found", "design", "practical")
BRIEFS = {
    "assess": "A few questions with no help, to see where you stand today.",
    "found": "Short problems with hints and a second try. Due reviews come first, from memory.",
    "break": "Stand up and look away from the screen. Break time is not counted as study.",
    "solo": "No help: calculate, spot and arrange on your own.",
    "design": "Size and place subnets. Hints and a second try are available.",
    "practical": "Diagnose faults and summarise routes. Hints and a second try are available.",
    "final": "A closing assessment with no help, drawn from what you worked on.",
}


def current(learner):
    return learner.intensive_sessions.filter(completed_at=None).first()


def level_for(learner):
    """beginner, intermediate or proficient, from demonstrated core skills."""
    rows = {r["slug"]: r for r in tracker.topic_progress(learner)}
    solid = sum(rows[t]["independent_ok"] or rows[t]["diagnostic"] == 100 for t in CORE)
    return "proficient" if solid >= 4 else "intermediate" if solid >= 2 else "beginner"


def _why(learner):
    ranked = [p for p in tracker.priorities(learner) if p["tier"] != adaptive.LATER]
    return [p["reason"] for p in ranked[:3]]


@transaction.atomic
def start(learner):
    study = current(learner)
    if study:
        return study
    spacing.sync(learner)
    level = level_for(learner)
    baseline = {r["slug"]: r["rolling"] for r in tracker.topic_progress(learner) if r["attempted"] >= 3}
    try:
        with transaction.atomic():
            session = PracticeSession.objects.create(learner=learner, mode=PracticeSession.Mode.INTENSIVE)
            study = IntensiveStudySession.objects.create(
                learner=learner, session=session, level=level, last_tick=timezone.now(),
                reasons=_why(learner), baseline=baseline)
    except IntegrityError:  # started in another tab at the same moment
        return current(learner)
    for order, ((key, title, is_break, target), minutes) in enumerate(
            zip(config.INTENSIVE_STAGES, config.INTENSIVE_MINUTES[level]), start=1):
        IntensiveStudyStage.objects.create(
            study=study, order=order, key=key, title=title, is_break=is_break, target=target,
            planned_minutes=minutes, status=Status.ACTIVE if order == 1 else Status.PENDING)
    return study


def stage_of(study):
    return study.stages.get(order=study.current)


# --- time ------------------------------------------------------------------------

@transaction.atomic
def tick(study):
    """Count the time since the last sign of activity, up to the idle limit."""
    study.refresh_from_db()
    if study.completed_at or study.paused:
        return study
    now = timezone.now()
    gap = (now - study.last_tick).total_seconds() if study.last_tick else 0
    seconds = int(min(max(gap, 0), config.IDLE_CAP_SECONDS))
    if seconds:
        stage = stage_of(study)
        stage.seconds += seconds
        stage.save(update_fields=["seconds"])
    if seconds or not study.last_tick:
        study.last_tick = now
        study.save(update_fields=["last_tick"])
    return study


@transaction.atomic
def pause(study):
    study = tick(study)
    study.paused = True
    study.save(update_fields=["paused"])


@transaction.atomic
def resume(study):
    study.refresh_from_db()
    if study.paused:
        study.paused, study.last_tick = False, timezone.now()
        study.save(update_fields=["paused", "last_tick"])


def times(study):
    """(active study seconds, break seconds)."""
    stages = list(study.stages.all())
    return (sum(s.seconds for s in stages if not s.is_break), sum(s.seconds for s in stages if s.is_break))


# --- questions --------------------------------------------------------------------

def stage_attempts(study, stage):
    keys = ["found", "review"] if stage.key == "found" else [stage.key]
    return study.session.attempts.filter(stage__in=keys).order_by("position")


def _ranked(learner):
    return [p for p in tracker.priorities(learner, include_due=False) if p["tier"] != adaptive.LATER]


def _topic_pool(study, stage):
    """Topics for a stage that is not driven by a fixed list of question types."""
    learner = study.learner
    ranked = _ranked(learner)
    order = [p["topic"] for p in ranked]

    def by_priority(topics):
        return sorted(topics, key=lambda t: order.index(t) if t in order else len(order))

    if stage.key == "assess":
        counts = {r["slug"]: r["attempted"] for r in tracker.topic_progress(learner)}
        sixth = "vlsm" if study.level == "proficient" else "boundaries"
        return sorted((*CORE, sixth), key=lambda t: counts[t])
    if stage.key == "found":
        if study.level == "proficient":
            weak = [p["topic"] for p in ranked if p["tier"] in (adaptive.ERRORS, adaptive.UNPROVEN)]
            return list(dict.fromkeys(weak[:2] + ["boundaries", "mixed"]))
        return by_priority(FOUNDATIONS)[:3]
    if stage.key == "solo":
        return by_priority(SOLO)
    # final: what this session practised, weakest first
    practised = list(dict.fromkeys(study.session.attempts.exclude(stage="final").values_list("topic", flat=True)))
    return by_priority(practised or CORE)


def _level_of(study, stage, topic):
    rows = {r["slug"]: r for r in tracker.topic_progress(study.learner)}
    difficulty = rows[topic]["difficulty"]
    if study.level == "proficient" and stage.key in ("assess", "solo") and difficulty == "beginner":
        return "intermediate"
    return difficulty


def _make(study, stage):
    """Create the next question of a stage from the learner's records as they stand."""
    learner, session = study.learner, study.session
    rng = random.SystemRandom()
    seen = tracker._recent_keys(learner)
    asked = list(stage_attempts(study, stage))
    last = session.attempts.order_by("-position").first()
    position = last.position + 1 if last else 1

    if stage.key == "found":
        reviewed = {a.topic for a in session.attempts.filter(stage="review")}
        # Intensive Study is a subnetting programme; networking reviews wait on their own page.
        due = next((s for s in spacing.due(learner)
                    if s.topic in kinds.SUBNET_TOPICS and s.topic not in reviewed), None)
        if due and len(reviewed) < config.REVIEW_BATCH:
            difficulty = _level_of(study, stage, due.topic)
            question, difficulty = planner._question(
                learner, due.topic, difficulty, seen, rng,
                due.focus_prefix if due.consecutive_failures else None)
            attempt = tracker._add_attempt(session, question, position, difficulty, "review")
            spacing.link(due, attempt)
            return attempt

    if stage.key in ("design", "practical"):
        table = DESIGN if stage.key == "design" else PRACTICAL
        sequence = table["beginner" if study.level == "beginner" else "other"]
        qtype = sequence[len(asked) % len(sequence)]
        difficulty = _level_of(study, stage, kinds.get(qtype).topic)
        question = kinds.new_question(qtype, difficulty, rng, avoid=seen)
    else:
        # The pool is re-ranked as answers arrive, so take whichever of its topics this
        # stage has asked about least (first in the ranking wins a tie).
        times_asked = Counter(a.topic for a in asked)
        topic = min(_topic_pool(study, stage), key=lambda t: times_asked[t])
        difficulty = _level_of(study, stage, topic)
        question, difficulty = planner._question(
            learner, topic, difficulty, seen, rng, offset=times_asked[topic])
    return tracker._add_attempt(session, question, position, difficulty, stage.key)


@transaction.atomic
def question(study):
    """The open question of the current stage, creating one if the stage wants more."""
    study.refresh_from_db()
    if study.completed_at or study.paused:
        return None
    stage = stage_of(study)
    if stage.is_break:
        return None
    attempt = stage_attempts(study, stage).filter(is_correct=None).first()
    if attempt is None and stage_attempts(study, stage).count() < stage.target:
        attempt = _make(study, stage)
    if attempt:
        tracker.mark_shown(attempt)
    return attempt


@transaction.atomic
def more(study):
    """Offer extra practice. Assessments keep their fixed length."""
    stage = stage_of(study)
    done = stage_attempts(study, stage)
    if not stage.is_break and stage.key not in ASSESSMENTS and not done.filter(is_correct=None).exists() \
            and done.count() >= stage.target:
        stage.target += config.EXTRA_QUESTIONS
        stage.save(update_fields=["target"])


# --- progression ------------------------------------------------------------------

def _close_stage(study, stage):
    """Unanswered questions are removed, never scored."""
    stage_attempts(study, stage).filter(is_correct=None).delete()
    worked = stage.seconds > 0 if stage.is_break else stage_attempts(study, stage).exists()
    stage.status = Status.DONE if worked else Status.SKIPPED
    stage.save(update_fields=["status"])


def _finish(study, early):
    now = timezone.now()
    study.completed_at, study.ended_early, study.paused = now, early, False
    study.save(update_fields=["completed_at", "ended_early", "paused"])
    study.session.completed_at = now
    study.session.save(update_fields=["completed_at"])


def _replan(study):
    """After the opening assessment, resize the remaining stages to what it showed."""
    attempts = list(study.session.attempts.filter(stage="assess", is_correct__isnull=False))
    level = level_for(study.learner)
    if len(attempts) >= 5:
        share = sum(a.independent for a in attempts) / len(attempts)
        if share >= 0.8 and level == "beginner":
            level = "intermediate"
        elif share <= 0.4:
            level = "beginner"
    study.level = level
    study.save(update_fields=["level"])
    for stage, minutes in zip(study.stages.all(), config.INTENSIVE_MINUTES[level]):
        if stage.status == Status.PENDING:
            stage.planned_minutes = minutes
            stage.save(update_fields=["planned_minutes"])


@transaction.atomic
def advance(study, from_order):
    """Move to the next stage. A repeated or stale request changes nothing."""
    study = tick(study)
    if study.completed_at or study.current != from_order:
        return
    stage = stage_of(study)
    _close_stage(study, stage)
    if stage.key == "assess":
        _replan(study)
    following = study.stages.filter(order__gt=study.current).first()
    if following is None:
        _finish(study, early=False)
        return
    following.status = Status.ACTIVE
    following.save(update_fields=["status"])
    study.current, study.paused, study.last_tick = following.order, False, timezone.now()
    study.save(update_fields=["current", "paused", "last_tick"])


@transaction.atomic
def stop(study):
    """End early, keeping everything already answered."""
    study = tick(study)
    if study.completed_at:
        return
    _close_stage(study, stage_of(study))
    study.stages.filter(status=Status.PENDING).update(status=Status.SKIPPED)
    _finish(study, early=True)


# --- summary --------------------------------------------------------------------

def summary(study):
    active, rest = times(study)
    rows = []
    for stage in study.stages.all():
        if stage.is_break:
            continue
        closed = [a for a in stage_attempts(study, stage) if not a.is_open]
        rows.append({
            "stage": stage, "attempted": len(closed),
            "independent": sum(a.independent for a in closed),
            "assisted": sum(bool(a.is_correct) and not a.independent for a in closed),
            "incorrect": sum(not a.is_correct for a in closed),
            "minutes": round(stage.seconds / 60),
        })
    final = next((r for r in rows if r["stage"].key == "final"), None)
    topics = list(dict.fromkeys(study.session.attempts.values_list("topic", flat=True)))
    return {
        **planner.summary(study.session, baseline=study.baseline),
        "stages": rows,
        "final": final if final and final["attempted"] else None,
        "active_minutes": round(active / 60),
        "break_minutes": round(rest / 60),
        "topics": topics,
        "due_now": len(spacing.due(study.learner)),
        # Reviews already due are counted above; list only the ones still ahead.
        "upcoming": [(kinds.ALL_TOPICS[s.topic], s.due_at) for s in
                     study.learner.review_schedules.filter(due_at__gt=timezone.now()).order_by("due_at")[:4]],
    }
