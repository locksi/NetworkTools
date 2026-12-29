"""Recording answers and turning stored records into progress statistics.

Every number shown on the dashboard is computed here from database rows.
"""

from collections import Counter
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .. import learning_config as config
from ..models import (
    ChallengeResult,
    ConceptMistake,
    DiagnosticResult,
    LearnerProfile,
    PracticeSession,
    QuestionAttempt,
)
from . import adaptive_engine as adaptive
from . import answer_validator as validator
from . import kinds
from . import question_generator as generator
from . import retention_tracker as retention
from . import spaced_repetition as spacing

Mode = PracticeSession.Mode

RECALL_LENGTH = 10
UNSCORED_STAGES = spacing.UNSCORED_STAGES  # asked around the explanation, so not evidence
MAX_SECONDS = 600  # longer gaps are treated as time away from the screen


# --- creating sessions and questions -----------------------------------------

def _recent_keys(learner):
    recent = QuestionAttempt.objects.filter(session__learner=learner).order_by("-pk")[:60]
    return [kinds.get(a.qtype).key(a) for a in recent]


def _add_attempt(session, question, position, difficulty=None, stage=""):
    """Store a generator.Question or a kinds.Draft."""
    return QuestionAttempt.objects.create(
        session=session,
        position=position,
        qtype=question.qtype,
        topic=kinds.get(question.qtype).topic,
        difficulty=difficulty or question.difficulty,
        ip=question.ip,
        prefix=question.prefix,
        hosts_needed=question.hosts_needed,
        params=getattr(question, "params", {}),
        stage=stage,
    )


def add_questions(session, qtypes, difficulty, stage=""):
    """Generate and append one question per type; returns the first position used."""
    last = session.attempts.order_by("-position").first()
    first = position = last.position + 1 if last else 1
    seen = _recent_keys(session.learner)
    for qtype in qtypes:
        question = kinds.new_question(qtype, difficulty, avoid=seen)
        seen.append(kinds.get(qtype).key(question))
        _add_attempt(session, question, position, difficulty, stage)
        position += 1
    return first


@transaction.atomic
def start_diagnostic(learner):
    """Resume an unfinished diagnostic, or create a new 12-question one."""
    session = learner.sessions.filter(mode=Mode.DIAGNOSTIC, completed_at=None).first()
    if session is None:
        session = PracticeSession.objects.create(learner=learner, mode=Mode.DIAGNOSTIC)
        for position, question in enumerate(generator.diagnostic_questions(), start=1):
            _add_attempt(session, question, position)
    return session


@transaction.atomic
def start_practice(learner, qtype, difficulty):
    """One new practice question, added to the current practice session."""
    cutoff = timezone.now() - timedelta(minutes=45)
    session = learner.sessions.filter(mode=Mode.PRACTICE, difficulty=difficulty).first()
    last = session.attempts.order_by("-position").first() if session else None
    if last is None or (last.answered_at or last.created_at) < cutoff:
        session = PracticeSession.objects.create(learner=learner, mode=Mode.PRACTICE, difficulty=difficulty)
        last = None
    question = kinds.new_question(qtype, difficulty, avoid=_recent_keys(learner))
    return _add_attempt(session, question, last.position + 1 if last else 1, difficulty)


@transaction.atomic
def start_recall(learner, difficulty):
    session = learner.sessions.filter(mode=Mode.RECALL, completed_at=None).first()
    if session is None:
        session = PracticeSession.objects.create(learner=learner, mode=Mode.RECALL, difficulty=difficulty)
        seen = _recent_keys(learner)
        for position, qtype in enumerate(generator.mixed_qtypes(RECALL_LENGTH), start=1):
            question = generator.generate(qtype, difficulty, avoid=seen)
            seen.append(question.key)
            _add_attempt(session, question, position)
    return session


def current_attempt(session):
    attempt = session.attempts.filter(is_correct=None).order_by("position").first()
    if attempt:
        mark_shown(attempt)
    return attempt


def mark_shown(attempt):
    if attempt.shown_at is None:
        attempt.shown_at = timezone.now()
        attempt.save(update_fields=["shown_at"])


# --- answering -----------------------------------------------------------------

def _record_mistake(attempt, category, submitted):
    ConceptMistake.objects.create(attempt=attempt, category=category, submitted=submitted[:64])


def _close(attempt, correct):
    now = timezone.now()
    attempt.is_correct = correct
    attempt.answered_at = now
    elapsed = (now - (attempt.shown_at or attempt.created_at)).total_seconds()
    attempt.seconds = min(max(int(elapsed), 0), MAX_SECONDS)


def _summary(response):
    if set(response) == {"answer"}:
        return str(response["answer"])[:64]
    return ", ".join(str(v) for v in response.values())[:64]


def _allows_retry(attempt):
    mode = attempt.session.mode
    if mode == Mode.INTENSIVE:
        return attempt.stage in ("found", "design", "practical")
    if mode == Mode.SMART:
        return attempt.stage in ("weak", "mix", "new")
    return mode == Mode.PRACTICE or (mode == Mode.LESSON and attempt.stage in ("guided", "practice"))


@transaction.atomic
def submit_answer(attempt_id, submitted, unsure=False):
    """Grade a submission. Practice allows a second try; assessments do not.

    ``submitted`` is a string for single-answer questions or a {part: value}
    mapping for puzzles. A submission to a closed question changes nothing.
    """
    attempt = QuestionAttempt.objects.select_for_update().select_related("session").get(pk=attempt_id)
    if not attempt.is_open:
        return attempt

    response = submitted if isinstance(submitted, dict) else {"answer": submitted or ""}
    response = {k: v if isinstance(v, bool) else str(v).strip()[:64] for k, v in response.items()}
    kind = kinds.get(attempt.qtype)
    correct = kind.is_correct(attempt, response)
    attempt.submissions += 1
    attempt.response = response
    attempt.last_answer = _summary(response)
    attempt.unsure = attempt.unsure or unsure
    if attempt.submissions == 1:
        attempt.first_answer = attempt.last_answer

    if correct:
        _close(attempt, True)
    else:
        category = kind.mistake(attempt, response)
        _record_mistake(attempt, category, attempt.last_answer)
        if _allows_retry(attempt) and attempt.submissions < 2:
            attempt.hint = kind.hint(attempt, category)
            attempt.help_used = True
        else:
            _close(attempt, False)
    attempt.save()
    spacing.record(attempt)
    _finish_session_if_done(attempt.session)
    return attempt


@transaction.atomic
def give_up(attempt_id):
    """'I don't know' (or 'show me the solution' in practice)."""
    attempt = QuestionAttempt.objects.select_for_update().select_related("session").get(pk=attempt_id)
    if attempt.is_open:
        _record_mistake(attempt, "unknown", "")
        attempt.unsure = True
        _close(attempt, False)
        attempt.save()
        spacing.record(attempt)
        _finish_session_if_done(attempt.session)
    return attempt


def request_hint(attempt):
    if attempt.is_open and _allows_retry(attempt) and not attempt.hint:
        attempt.hint = kinds.get(attempt.qtype).hint(attempt, "")
        attempt.help_used = True
        attempt.save(update_fields=["hint", "help_used"])


def _finish_session_if_done(session):
    if session.attempts.filter(is_correct=None).exists():
        if session.mode == Mode.PRACTICE:
            session.completed_at = None
            session.save(update_fields=["completed_at"])
        return
    session.completed_at = timezone.now()
    session.save(update_fields=["completed_at"])
    if session.mode == Mode.CHALLENGE:
        _score_challenge(session)
    if session.mode == Mode.DIAGNOSTIC:
        attempts = list(session.attempts.all())
        by_topic = {topic: [0, 0] for topic in generator.TOPICS}
        for attempt in attempts:
            by_topic[attempt.topic][0] += bool(attempt.is_correct)
            by_topic[attempt.topic][1] += 1
        DiagnosticResult.objects.update_or_create(
            session=session,
            defaults={
                "score": sum(bool(a.is_correct) for a in attempts),
                "total": len(attempts),
                "by_topic": by_topic,
            },
        )


def _score_challenge(session):
    result = ChallengeResult.objects.filter(session=session, completed_at=None).first()
    if result is None:
        return
    attempts = list(session.attempts.all())
    parts = []
    for attempt in attempts:
        kind = kinds.get(attempt.qtype)
        if attempt.response:
            parts.extend(kind.check(attempt, attempt.response).values())
        else:  # "I don't know"
            parts.extend(False for _ in kind.expected(attempt))
    result.score = sum(bool(a.is_correct) for a in attempts)
    result.total = len(attempts)
    result.parts_correct, result.parts_total = sum(parts), len(parts)
    result.completed_at = timezone.now()
    result.save()


@transaction.atomic
def end_recall(session):
    """Finish a recall set early. Unanswered questions are discarded, not scored."""
    session.attempts.filter(is_correct=None).delete()
    if session.attempts.exists():
        session.completed_at = timezone.now()
        session.save(update_fields=["completed_at"])
    else:
        session.delete()


# --- keeping independent work honest -------------------------------------------

def explorer_lock(learner):
    """The unfinished assessment that makes reference material unavailable, if any."""
    session = learner.sessions.filter(
        mode__in=[Mode.DIAGNOSTIC, Mode.RECALL, Mode.CHALLENGE],
        completed_at=None,
        attempts__shown_at__isnull=False,
    ).first()
    if session:
        return session
    check = QuestionAttempt.objects.filter(
        session__learner=learner, stage__in=["check", "review", "recap", "assess", "solo", "final"],
        is_correct=None, shown_at__isnull=False,
    ).select_related("session").first()
    return check.session if check else None


def mark_open_practice_assisted(learner):
    """Looking something up counts as help on open practice questions."""
    QuestionAttempt.objects.filter(
        session__learner=learner,
        session__mode__in=[Mode.PRACTICE, Mode.LESSON, Mode.SMART, Mode.INTENSIVE],
        is_correct=None,
        shown_at__isnull=False,
    ).update(help_used=True)


# --- statistics ------------------------------------------------------------------

def _pct(part, whole):
    return round(100 * part / whole) if whole else None


def _summarise(attempts):
    independent = sum(a.independent for a in attempts)
    correct = sum(bool(a.is_correct) for a in attempts)
    return {
        "attempted": len(attempts),
        "correct": correct,
        "incorrect": len(attempts) - correct,
        "independent": independent,
        "assisted_correct": correct - independent,
        "assisted": sum(a.help_used for a in attempts),
        "unassisted": sum(not a.help_used for a in attempts),
        "accuracy": _pct(correct, len(attempts)),
        "independent_accuracy": _pct(independent, len(attempts)),
    }


def answered_attempts(learner):
    """Closed, scored questions, oldest first.

    The diagnostic and challenges are reported separately.
    """
    return list(
        QuestionAttempt.objects.filter(
            session__learner=learner,
            session__mode__in=spacing.SCORED_MODES,
            is_correct__isnull=False,
        )
        .exclude(stage__in=UNSCORED_STAGES)
        .order_by("answered_at", "pk")
    )


def topic_progress(learner, attempts=None, topics=None):
    """One row per topic; the subnetting topics unless others are asked for."""
    if attempts is None:
        attempts = answered_attempts(learner)
    diagnostic = DiagnosticResult.objects.filter(session__learner=learner).first()
    schedules = {s.topic: s for s in learner.review_schedules.all()}
    rows = []
    for slug, title in (topics or kinds.SUBNET_TOPICS).items():
        mine = [a for a in attempts if a.topic == slug]
        window = mine[-config.ACCURACY_WINDOW:]
        base = diagnostic.by_topic.get(slug) if diagnostic else None
        base_percent = _pct(*base) if base else None
        rows.append(
            {
                "slug": slug,
                "title": title,
                "rolling": _pct(sum(a.independent for a in window), len(window)),
                "diagnostic": base_percent,
                "difficulty": adaptive.difficulty(mine, base_percent),
                **retention.assess(mine, schedules.get(slug)),
                **_summarise(mine),
            }
        )
    return rows


def priorities(learner, attempts=None, rows=None, include_due=True):
    """Topics in study order, each with a reason taken from stored records.

    ``include_due=False`` ranks by performance alone, for choosing practice.
    """
    if attempts is None:
        attempts = answered_attempts(learner)
    if rows is None:
        rows = topic_progress(learner, attempts)
    diagnostic = DiagnosticResult.objects.filter(session__learner=learner).first()
    return adaptive.priorities(
        rows, attempts, {s.topic for s in spacing.due(learner)} if include_due else set(),
        diagnostic.by_topic if diagnostic else {},
    )


def weakest_topic(learner):
    """The top practice priority; scheduled reviews have their own page."""
    return priorities(learner, include_due=False)[0]["topic"]


def review_overview(learner):
    now = timezone.now()
    due = spacing.due(learner, now)
    upcoming = learner.review_schedules.filter(due_at__gt=now).order_by("due_at").first()
    return {
        "due": [
            {"title": kinds.ALL_TOPICS[s.topic], "due_at": s.due_at, "stage": s.stage + 1,
             "overdue": spacing.is_overdue(s, now), "failures": s.consecutive_failures}
            for s in due
        ],
        "count": len(due),
        "overdue": sum(spacing.is_overdue(s, now) for s in due),
        "next": {"title": kinds.ALL_TOPICS[upcoming.topic], "due_at": upcoming.due_at} if upcoming else None,
    }


def activity_streak(learner):
    """Consecutive days with an answered question, a lab check or a troubleshooting result."""
    zone = timezone.get_current_timezone()
    stamps = list(QuestionAttempt.objects.filter(
        session__learner=learner, answered_at__isnull=False
    ).values_list("answered_at", flat=True))
    stamps += [s for s in learner.lab_attempts.values_list("submissions__created_at", flat=True) if s]
    stamps += list(learner.troubleshooting.exclude(solved_at=None).values_list("solved_at", flat=True))
    days = {stamp.astimezone(zone).date() for stamp in stamps}
    day = timezone.localdate()
    if day not in days:
        day -= timedelta(days=1)  # today is not over, so yesterday keeps the streak alive
    streak = 0
    while day in days:
        streak += 1
        day -= timedelta(days=1)
    return streak


def _level(diagnostic, mastered):
    if mastered >= 4:
        return "Advanced"
    if diagnostic is None:
        return "Not assessed yet"
    if diagnostic.score >= 10:
        return "Advanced"
    if diagnostic.score >= 7 or mastered >= 2:
        return "Intermediate"
    return "Beginner"


def dashboard(learner: LearnerProfile):
    spacing.sync(learner)
    attempts = answered_attempts(learner)
    topics = topic_progress(learner, attempts)
    results = DiagnosticResult.objects.filter(session__learner=learner)
    latest = results.first()
    mastered = sum(t["status"] == retention.MASTERED for t in topics)
    ranked = priorities(learner, attempts, topics)

    mistakes = Counter(
        ConceptMistake.objects.filter(attempt__session__learner=learner).values_list("category", flat=True)
    )
    timed = [a.seconds for a in attempts if a.seconds is not None]
    all_seconds = QuestionAttempt.objects.filter(
        session__learner=learner, seconds__isnull=False
    ).values_list("seconds", flat=True)

    sessions = []
    for session in learner.sessions.prefetch_related("attempts")[:20]:
        closed = [a for a in session.attempts.all() if not a.is_open]
        if closed:
            sessions.append({"session": session, **_summarise(closed)})
        if len(sessions) == 6:
            break

    return {
        "level": _level(latest, mastered),
        "overall": _summarise(attempts),
        "topics": topics,
        "mastered": mastered,
        "topic_count": len(topics),
        "diagnostic": latest,
        "first_diagnostic": results.last() if results.count() > 1 else None,
        "average_seconds": round(sum(timed) / len(timed)) if timed else None,
        "study_minutes": round(sum(all_seconds) / 60),
        "streak": activity_streak(learner),
        "mistakes": [(validator.MISTAKES[key], count) for key, count in mistakes.most_common(6)],
        "unsure": QuestionAttempt.objects.filter(session__learner=learner, unsure=True).count(),
        "priorities": ranked[:3] if (attempts or latest) else [],
        "reviews": review_overview(learner),
        "sessions": sessions,
    }
