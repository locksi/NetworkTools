"""Smart Study and scheduled review."""

from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from . import learning_config as config
from .models import LearnerProfile, PracticeSession, QuestionAttempt, ReviewAttempt
from .presenters import handle_submission, question_context
from .services import kinds
from .services import progress_tracker as tracker
from .services import spaced_repetition as spacing
from .services import study_planner as planner

Mode = PracticeSession.Mode
ROLE_LABELS = {"review": "Scheduled review", "weak": "Focus practice", "mix": "Mixed practice",
               "new": "Something new",
               "recap": "Independent recap"}


def smart_study(request):
    learner = LearnerProfile.local()
    session = planner.current_session(learner, Mode.SMART)
    if request.method == "POST":
        length = request.POST.get("length")
        if length in config.SESSION_LENGTHS:
            session = planner.start_smart(learner, length)
            return redirect("study_play", pk=session.pk)
    spacing.sync(learner)
    options = []
    for key, (label, minutes, *_) in config.SESSION_LENGTHS.items():
        count, timed = planner.question_budget(learner, key)
        options.append({"key": key, "label": label, "minutes": minutes, "count": count, "timed": timed})
    return render(request, "learning/study_home.html", {
        "session": session,
        "options": options,
        "priorities": tracker.priorities(learner)[:3],
        "reviews": tracker.review_overview(learner),
    })


def review(request):
    learner = LearnerProfile.local()
    if request.method == "POST":
        session = planner.start_review(learner)
        return redirect("study_play", pk=session.pk) if session else redirect("review")
    spacing.sync(learner)
    history = (
        ReviewAttempt.objects.filter(schedule__learner=learner)
        .exclude(reviewed_at=None).order_by("-reviewed_at")
        .select_related("schedule")[:8]
    )
    return render(request, "learning/review.html", {
        "session": planner.current_session(learner, Mode.REVIEW),
        "reviews": tracker.review_overview(learner),
        "batch": config.REVIEW_BATCH,
        "history": [
            {"title": kinds.ALL_TOPICS[r.schedule.topic], "at": r.reviewed_at,
             "outcome": spacing.OUTCOME_LABELS[r.outcome], "next_due": r.next_due}
            for r in history
        ],
    })


def _context(session, attempt):
    """Question context plus where it sits in the session."""
    attempts = list(session.attempts.all())
    context = {
        "session": session,
        "role": ("Additional independent practice (not a scheduled review)"
                 if getattr(getattr(session, "study", None), "length", "") == "retest"
                 else ROLE_LABELS[attempt.stage]),
        "guided": attempt.stage in planner.GUIDED_ROLES,
        "number": [a.pk for a in attempts].index(attempt.pk) + 1,
        "total": len(attempts),
    }
    context.update(question_context(attempt))
    return context


def _feedback(session, attempt):
    context = _context(session, attempt)
    context["more"] = session.attempts.filter(is_correct=None).exists()
    record = ReviewAttempt.objects.filter(attempt=attempt).select_related("schedule").first()
    if record and record.reviewed_at:
        context["review"] = record
        context["review_outcome"] = spacing.OUTCOME_LABELS[record.outcome]
        if record.schedule.consecutive_failures >= config.REPEATED_FAILURES:
            context["explainer"] = planner.explanation(record.schedule.topic)
            if record.schedule.topic in kinds.NETWORK_TOPICS:
                context["explain_module"] = (record.schedule.topic, kinds.ALL_TOPICS[record.schedule.topic])
    return context


@never_cache
def play(request, pk):
    session = get_object_or_404(
        PracticeSession, pk=pk, learner=LearnerProfile.local(), mode__in=[Mode.REVIEW, Mode.SMART])

    if request.method == "POST":
        if "stop" in request.POST:
            planner.stop(session)
            return redirect("study_play", pk=session.pk)
        attempt = get_object_or_404(
            QuestionAttempt.objects.select_related("session"),
            pk=request.POST.get("attempt") or 0, session=session)
        current = tracker.current_attempt(session)
        if not current or attempt.pk != current.pk:  # stale tab or repeated submission
            return redirect(f"{request.path}?done={attempt.pk}")
        invalid = handle_submission(request, attempt, allow_help=attempt.stage in planner.GUIDED_ROLES)
        if invalid:
            context = _context(session, attempt)
            context.update(question_context(attempt, invalid))
            return render(request, "learning/study_play.html", context)
        attempt.refresh_from_db()
        if attempt.is_open:
            return redirect("study_play", pk=session.pk)
        return redirect(f"{request.path}?done={attempt.pk}")

    done = request.GET.get("done", "")
    if done.isdigit():
        attempt = session.attempts.filter(pk=done).exclude(is_correct=None).first()
        if attempt:
            session.refresh_from_db()
            return render(request, "learning/study_play.html", _feedback(session, attempt))

    attempt = tracker.current_attempt(session)
    if attempt:
        return render(request, "learning/study_play.html", _context(session, attempt))
    if session.completed_at is None:
        session.completed_at = timezone.now()
        session.save(update_fields=["completed_at"])
    study = getattr(session, "study", None)
    return render(request, "learning/study_summary.html", {
        "session": session,
        "summary": planner.summary(session),
        "reasons": study.reasons if study else [],
    })
