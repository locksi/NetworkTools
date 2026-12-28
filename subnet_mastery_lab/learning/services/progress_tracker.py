"""Recording answers and turning stored records into progress statistics.

Every number shown on the dashboard is computed here from database rows.
"""

from collections import Counter
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from ..models import (
    ConceptMistake,
    DiagnosticResult,
    LearnerProfile,
    PracticeSession,
    QuestionAttempt,
)
from . import answer_validator as validator
from . import question_generator as generator

Mode = PracticeSession.Mode

RECALL_LENGTH = 10
MAX_SECONDS = 600  # longer gaps are treated as time away from the screen

# Transparent mastery rule.
MASTERY_WINDOW = 10
MASTERY_MIN_ATTEMPTS = 5
MASTERY_ACCURACY = 90
MASTERY_MIN_DAYS = 2


# --- creating sessions and questions -----------------------------------------

def _recent_keys(learner):
    recent = QuestionAttempt.objects.filter(session__learner=learner).order_by("-pk")[:40]
    return [
        generator.Question(a.qtype, a.ip, a.prefix, a.difficulty, a.hosts_needed).key
        for a in recent
    ]


def _add_attempt(session, question, position):
    return QuestionAttempt.objects.create(
        session=session,
        position=position,
        qtype=question.qtype,
        topic=question.topic,
        difficulty=question.difficulty,
        ip=question.ip,
        prefix=question.prefix,
        hosts_needed=question.hosts_needed,
    )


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
    question = generator.generate(qtype, difficulty, avoid=_recent_keys(learner))
    return _add_attempt(session, question, last.position + 1 if last else 1)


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


@transaction.atomic
def submit_answer(attempt_id, submitted):
    """Grade a submission. Practice allows a second try; other modes do not.

    A submission to an already closed question changes nothing.
    """
    attempt = QuestionAttempt.objects.select_for_update().select_related("session").get(pk=attempt_id)
    if not attempt.is_open:
        return attempt

    submitted = (submitted or "").strip()[:64]
    correct = validator.is_correct(attempt, submitted)
    attempt.submissions += 1
    attempt.last_answer = submitted
    if attempt.submissions == 1:
        attempt.first_answer = submitted

    if correct:
        _close(attempt, True)
    else:
        category = validator.classify_mistake(attempt, submitted)
        _record_mistake(attempt, category, submitted)
        if attempt.session.mode == Mode.PRACTICE and attempt.submissions < 2:
            attempt.hint = validator.hint(attempt, category)
            attempt.help_used = True
        else:
            _close(attempt, False)
    attempt.save()
    _finish_session_if_done(attempt.session)
    return attempt


@transaction.atomic
def give_up(attempt_id):
    """'I don't know' (or 'show me the solution' in practice)."""
    attempt = QuestionAttempt.objects.select_for_update().select_related("session").get(pk=attempt_id)
    if attempt.is_open:
        _record_mistake(attempt, "unknown", "")
        _close(attempt, False)
        attempt.save()
        _finish_session_if_done(attempt.session)
    return attempt


def request_hint(attempt):
    if attempt.is_open and attempt.session.mode == Mode.PRACTICE and not attempt.hint:
        attempt.hint = validator.hint(attempt, "")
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
    """The unfinished assessment that makes the calculator unavailable, if any."""
    return learner.sessions.filter(
        mode__in=[Mode.DIAGNOSTIC, Mode.RECALL],
        completed_at=None,
        attempts__shown_at__isnull=False,
    ).first()


def mark_open_practice_assisted(learner):
    """Looking something up in the explorer counts as help on open practice questions."""
    QuestionAttempt.objects.filter(
        session__learner=learner,
        session__mode=Mode.PRACTICE,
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
    """Closed practice and recall questions, oldest first. The diagnostic is separate."""
    return list(
        QuestionAttempt.objects.filter(
            session__learner=learner,
            session__mode__in=[Mode.PRACTICE, Mode.RECALL],
            is_correct__isnull=False,
        ).order_by("answered_at", "pk")
    )


def topic_progress(learner, attempts=None):
    if attempts is None:
        attempts = answered_attempts(learner)
    diagnostic = DiagnosticResult.objects.filter(session__learner=learner).first()
    rows = []
    for slug, title in generator.TOPICS.items():
        mine = [a for a in attempts if a.topic == slug]
        window = mine[-MASTERY_WINDOW:]
        rolling = _pct(sum(a.independent for a in window), len(window))
        days = {a.answered_at.astimezone(timezone.get_current_timezone()).date() for a in window if a.independent}
        base = diagnostic.by_topic.get(slug) if diagnostic else None

        if not mine:
            status = "Not practised"
        elif len(mine) >= MASTERY_MIN_ATTEMPTS and rolling >= MASTERY_ACCURACY:
            status = "Mastered" if len(days) >= MASTERY_MIN_DAYS else "Needs a later-day check"
        else:
            status = "Learning"

        rows.append(
            {
                "slug": slug,
                "title": title,
                "status": status,
                "rolling": rolling,
                "diagnostic": _pct(*base) if base else None,
                **_summarise(mine),
            }
        )
    return rows


def weakest_topic(learner):
    """Lowest of recent practice (once 3+ questions exist) or diagnostic score."""
    def score(row):
        if row["attempted"] >= 3:
            return row["rolling"]
        if row["diagnostic"] is not None:
            return row["diagnostic"]
        return 0

    rows = [r for r in topic_progress(learner) if r["status"] != "Mastered"]
    if not rows:
        rows = topic_progress(learner)
    # Ties go to the topic practised least, then to curriculum order.
    return min(rows, key=lambda r: (score(r), r["attempted"]))["slug"]


def _streak(learner):
    zone = timezone.get_current_timezone()
    stamps = QuestionAttempt.objects.filter(
        session__learner=learner, answered_at__isnull=False
    ).values_list("answered_at", flat=True)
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
    attempts = answered_attempts(learner)
    topics = topic_progress(learner, attempts)
    results = DiagnosticResult.objects.filter(session__learner=learner)
    latest = results.first()
    mastered = sum(t["status"] == "Mastered" for t in topics)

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
        "streak": _streak(learner),
        "mistakes": [(validator.MISTAKES[key], count) for key, count in mistakes.most_common(6)],
        "sessions": sessions,
    }
