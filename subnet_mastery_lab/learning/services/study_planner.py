"""Scheduled review sessions and Smart Study sessions.

All of a session's questions are stored when it starts, so pausing and resuming
never creates duplicates. Stopping discards only the unanswered ones.
"""

import random
from statistics import median

from django.db import IntegrityError, transaction
from django.utils import timezone

from .. import learning_config as config
from ..curriculum import BY_SLUG
from ..models import AdaptiveStudySession, PracticeSession, QuestionAttempt, ReviewAttempt
from . import adaptive_engine as adaptive
from . import kinds
from . import lessons
from . import progress_tracker as tracker
from . import spaced_repetition as spacing

Mode = PracticeSession.Mode

# Question types that can test each concept.
REVIEW_TYPES = {
    "binary": ("bin2dec", "dec2bin", "place_value", "ip2bin"),
    "cidr": ("host_bits", "total", "block_size", "split", "interesting", "borrowed"),
    "mask": ("mask", "prefix"),
    "network": ("network",),
    "broadcast": ("broadcast",),
    "hosts": ("hosts", "host_range", "fit_hosts", "special"),
    "boundaries": ("next_subnet", "valid_host", "same_network", "range_pick", "common_prefix", "arrange"),
    "mixed": ("table", "spot"),
    "vlsm": ("vlsm_prefix", "vlsm_next", "vlsm_overlap", "vlsm_fit", "vlsm_repair", "vlsm_plan"),
    "summary": ("sum_exact", "sum_possible", "sum_cover", "sum_bits"),
    "trouble": ("ts_mask", "ts_gateway", "ts_p2p", "ts_cause"),
    **{code: (code,) for code in kinds.NETWORK_TOPICS},
}
# The lesson whose explanation is shown after repeated failures.
EXPLAINER = {
    "binary": "decimal-to-binary", "cidr": "cidr-prefixes", "mask": "subnet-masks",
    "network": "network-address", "broadcast": "broadcast-address", "hosts": "host-ranges",
    "boundaries": "quick-boundaries", "mixed": "fast-method",
    "vlsm": "vlsm-allocation", "summary": "route-summarisation", "trouble": "same-network",
}
# Stages that allow a hint and a second try; "review" and "recap" do not.
GUIDED_ROLES = ("weak", "mix", "new")


def explanation(topic):
    """The lesson to reread. Networking topics have a module page instead."""
    return BY_SLUG.get(EXPLAINER.get(topic, ""))


def _type_for(learner, topic, offset=0):
    """Rotate through a concept's question types, least recently used first."""
    pool = REVIEW_TYPES[topic]
    used = list(
        QuestionAttempt.objects.filter(session__learner=learner, qtype__in=pool)
        .order_by("-pk").values_list("qtype", flat=True)[:len(pool) * 3]
    )
    ordered = sorted(pool, key=lambda q: -used.index(q) if q in used else -10_000)
    return ordered[offset % len(ordered)]


def _question(learner, topic, difficulty, seen, rng, prefix=None, offset=0):
    """A fresh question for a concept; with ``prefix``, try to practise that exact size."""
    if prefix and topic not in ("binary", "mixed", *adaptive.ADVANCED_TOPICS, *kinds.NETWORK_TOPICS):
        band = adaptive.band_of(prefix) or difficulty
        for attempt in range(len(REVIEW_TYPES[topic])):
            qtype = _type_for(learner, topic, offset + attempt)
            for _ in range(120):
                question = kinds.new_question(qtype, band, rng, avoid=seen)
                if question.prefix == prefix:
                    return question, band
    qtype = _type_for(learner, topic, offset)
    return kinds.new_question(qtype, difficulty, rng, avoid=seen), difficulty


def _add(session, items, rng):
    learner = session.learner
    seen = tracker._recent_keys(learner)
    last = session.attempts.order_by("-position").first()
    position = last.position if last else 0
    used = {}
    for item in items:
        topic, schedule = item["topic"], item.get("schedule")
        focus = schedule.focus_prefix if schedule and schedule.consecutive_failures else None
        question, difficulty = _question(
            learner, topic, item["difficulty"], seen, rng, focus, used.get(topic, 0))
        used[topic] = used.get(topic, 0) + 1
        seen.append(kinds.get(question.qtype).key(question))
        position += 1
        attempt = tracker._add_attempt(session, question, position, difficulty, item["role"])
        if schedule:
            spacing.link(schedule, attempt)


def current_session(learner, mode):
    return learner.sessions.filter(mode=mode, completed_at=None).first()


def _new_session(learner, mode):
    """Create the single open session of a kind; the database refuses a second one."""
    try:
        with transaction.atomic():
            return PracticeSession.objects.create(learner=learner, mode=mode), True
    except IntegrityError:
        return current_session(learner, mode), False


def _difficulties(learner):
    rows = tracker.topic_progress(learner, topics=kinds.ALL_TOPICS)
    return {row["slug"]: row["difficulty"] for row in rows}


def _review_items(learner, limit):
    levels = _difficulties(learner)
    return [
        {"topic": s.topic, "difficulty": levels[s.topic], "role": "review", "schedule": s}
        for s in spacing.due(learner)[:limit]
    ]


@transaction.atomic
def start_review(learner, seed=None):
    """Resume the open review, or ask about every due concept (up to the batch limit)."""
    session = current_session(learner, Mode.REVIEW)
    if session:
        return session
    spacing.sync(learner)
    items = _review_items(learner, config.REVIEW_BATCH)
    if not items:
        return None
    session, created = _new_session(learner, Mode.REVIEW)
    if created:
        _add(session, items, random.Random(seed) if seed is not None else random.SystemRandom())
    return session


# --- smart study -------------------------------------------------------------

def question_budget(learner, length):
    """How many questions fit the time, from the learner's own recent pace."""
    _, minutes, fallback, most, _ = config.SESSION_LENGTHS[length]
    timed = list(
        QuestionAttempt.objects.filter(
            session__learner=learner, session__mode__in=spacing.SCORED_MODES, seconds__isnull=False)
        .order_by("-answered_at").values_list("seconds", flat=True)[:config.TIMING_SAMPLE]
    )
    if len(timed) < config.TIMING_MIN_SAMPLES:
        return fallback, False
    each = max(median(timed), config.MIN_SECONDS_PER_QUESTION)
    return max(config.MIN_QUESTIONS, min(most, round(minutes * 60 / each))), True


def plan(learner, length):
    """The session's questions: due reviews, weak concepts, something new, then a recap."""
    count, _ = question_budget(learner, length)
    new_count = config.SESSION_LENGTHS[length][4]
    recap_count = max(1, min(3, round(count * 0.2)))
    reviews = _review_items(learner, min(config.REVIEW_BATCH, count // 2))

    ranked = [p for p in tracker.priorities(learner, include_due=False) if p["tier"] != adaptive.LATER]
    levels = {p["topic"]: p["difficulty"] for p in ranked}
    weak = [p for p in ranked if p["tier"] in (adaptive.ERRORS, adaptive.DIAGNOSTIC, adaptive.UNPROVEN)][:3]

    # Something new: the next curriculum topic, otherwise a step up in a solid one.
    fresh = [(p["topic"], p["difficulty"], p["reason"]) for p in ranked if p["tier"] == adaptive.NEXT]
    for p in ranked:
        if p["tier"] == adaptive.IMPROVE:
            harder = adaptive.DIFFICULTIES[min(2, adaptive.DIFFICULTIES.index(p["difficulty"]) + 1)]
            fresh.append((p["topic"], harder, f"A harder {adaptive.in_sentence(p['title'])} question to stretch you."))
    fresh = fresh or [(ranked[-1]["topic"], ranked[-1]["difficulty"], ranked[-1]["reason"])]

    practice_count = max(0, count - len(reviews) - recap_count)
    # With nothing weak to work on, spread the time over up to three new topics.
    fresh = fresh[:1] if weak else fresh[:3]
    new_count = min(new_count, practice_count) if weak else practice_count
    new = [{"topic": t, "difficulty": d, "role": "new", "reason": r}
           for t, d, r in (fresh[i % len(fresh)] for i in range(new_count))]

    pool = weak or ranked
    # Weak concepts take turns, each capped; other concepts fill the rest of the time.
    wanted = practice_count - len(new)
    weak_practice = [p for _ in range(config.MAX_PER_CONCEPT) for p in weak][:wanted]
    taken = {p["topic"] for p in weak} | {i["topic"] for i in new}
    others = [p for p in ranked if p["topic"] not in taken] or ranked
    filler = [others[i % len(others)] for i in range(wanted - len(weak_practice))]
    practice = [
        {"topic": p["topic"], "difficulty": p["difficulty"], "role": role, "reason": p["reason"]}
        for role, group in (("weak", weak_practice), ("mix", filler)) for p in group
    ]
    mastered = [p for p in ranked if p["tier"] == adaptive.MAINTAIN]
    if mastered and len(practice) >= 3:
        p = mastered[0]
        practice[-1] = {"topic": p["topic"], "difficulty": p["difficulty"], "role": "mix", "reason": p["reason"]}

    studied = list(dict.fromkeys(i["topic"] for i in practice + new)) or [i["topic"] for i in reviews]
    recap = [{"topic": t, "difficulty": levels[t], "role": "recap"} for t in
             (studied[i % len(studied)] for i in range(recap_count))] if studied else []

    # Explain the selection, one line per reason.
    reasons = []
    if reviews:
        titles = ", ".join(adaptive.in_sentence(kinds.ALL_TOPICS[i["topic"]]) for i in reviews)
        reasons.append(f"Scheduled reviews due: {titles}.")
    reasons.extend(dict.fromkeys(i["reason"] for i in practice + new))
    return reviews + practice + new + recap, reasons


@transaction.atomic
def start_smart(learner, length, seed=None):
    session = current_session(learner, Mode.SMART)
    if session:
        return session
    spacing.sync(learner)
    items, reasons = plan(learner, length)
    baseline = {r["slug"]: r["rolling"] for r in tracker.topic_progress(learner, topics=kinds.ALL_TOPICS)
                if r["attempted"] >= 3}
    session, created = _new_session(learner, Mode.SMART)
    if created:
        AdaptiveStudySession.objects.create(session=session, length=length, reasons=reasons, baseline=baseline)
        _add(session, items, random.Random(seed) if seed is not None else random.SystemRandom())
    return session


@transaction.atomic
def stop(session):
    """End early. Unanswered questions are removed, not scored; due reviews stay due."""
    session.attempts.filter(is_correct=None).delete()
    session.completed_at = session.completed_at or timezone.now()
    session.save(update_fields=["completed_at"])


@transaction.atomic
def start_retest(learner, topics, seed=None):
    """One fresh question per topic, no help. Extra practice: it advances no review."""
    session = current_session(learner, Mode.SMART)
    if session:
        return session
    levels = _difficulties(learner)
    session, created = _new_session(learner, Mode.SMART)
    if created:
        AdaptiveStudySession.objects.create(
            session=session, length="retest", reasons=["Additional independent practice after guided study."])
        _add(session, [{"topic": t, "difficulty": levels[t], "role": "recap"} for t in topics],
             random.Random(seed) if seed is not None else random.SystemRandom())
    return session


def summary(session, baseline=None):
    learner = session.learner
    attempts = [a for a in session.attempts.all() if not a.is_open]
    study = AdaptiveStudySession.objects.filter(session=session).first()
    if baseline is None:
        baseline = study.baseline if study else {}
    rows = {r["slug"]: r for r in tracker.topic_progress(learner, topics=kinds.ALL_TOPICS)}
    improved, revise = [], []
    for slug in dict.fromkeys(a.topic for a in attempts):
        if slug in baseline and rows[slug]["rolling"] > baseline[slug]:
            improved.append(f"{kinds.ALL_TOPICS[slug]} ({baseline[slug]}% → {rows[slug]['rolling']}%)")
        if any(a.topic == slug and not a.is_correct for a in attempts):
            revise.append(kinds.ALL_TOPICS[slug])
    reviews = (ReviewAttempt.objects.filter(attempt__session=session)
               .exclude(reviewed_at=None).exclude(outcome=spacing.SUPERSEDED))
    upcoming = learner.review_schedules.order_by("due_at")[:4]
    if spacing.due(learner):
        action = ("Start Review", "review", "Concepts are still due for review.")
    elif revise:
        action = ("Open the curriculum", "curriculum", f"Revisit {adaptive.in_sentence(revise[0])} before your next review.")
    elif lessons.overview(learner)["recommended"]:
        action = ("Continue Learning", "continue", "Take the next lesson.")
    else:
        action = ("Back to the dashboard", "dashboard", "Come back when the next review is due.")
    return {
        "attempted": len(attempts),
        "independent": sum(a.independent for a in attempts),
        "assisted": sum(bool(a.is_correct) and not a.independent for a in attempts),
        "incorrect": sum(not a.is_correct for a in attempts),
        "improved": improved,
        "revise": revise,
        "reviews_done": len(reviews),
        "upcoming": [(kinds.ALL_TOPICS[s.topic], s.due_at) for s in upcoming],
        "action": action,
    }
