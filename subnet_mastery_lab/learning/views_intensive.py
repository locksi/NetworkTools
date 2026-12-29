"""Intensive Study pages."""

from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from . import learning_config as config
from .models import IntensiveStudySession, LearnerProfile, QuestionAttempt, ReviewAttempt
from .presenters import handle_submission, question_context
from .services import intensive_study as intensive
from .services import spaced_repetition as spacing
from .services import study_planner as planner


def _study(pk):
    return get_object_or_404(IntensiveStudySession, pk=pk, learner=LearnerProfile.local())


def home(request):
    learner = LearnerProfile.local()
    if request.method == "POST":
        return redirect("intensive_play", pk=intensive.start(learner).pk)
    level = intensive.level_for(learner)
    return render(request, "learning/intensive_home.html", {
        "study": intensive.current(learner),
        "level": level,
        "reasons": intensive._why(learner),
        "roadmap": [
            {"title": title, "minutes": minutes, "is_break": is_break}
            for (_, title, is_break, _), minutes in zip(config.INTENSIVE_STAGES, config.INTENSIVE_MINUTES[level])
        ],
        "past": learner.intensive_sessions.exclude(completed_at=None)[:10],
    })


def _page(request, study, extra):
    stages = list(study.stages.all())
    active, rest = intensive.times(study)
    stage = stages[study.current - 1]
    context = {
        "study": study, "stages": stages, "stage": stage, "brief": intensive.BRIEFS[stage.key],
        "active_seconds": active, "break_seconds": rest, "stage_seconds": stage.seconds,
        "running": not study.paused,
    }
    context.update(extra)
    return render(request, "learning/intensive_play.html", context)


def _question_context(study, attempt, form=None):
    stage = intensive.stage_of(study)
    attempts = list(intensive.stage_attempts(study, stage))
    context = {
        "number": [a.pk for a in attempts].index(attempt.pk) + 1,
        "target": stage.target,
        "guided": attempt.stage in intensive.GUIDED,
        "is_review": attempt.stage == "review",
    }
    context.update(question_context(attempt, form))
    return context


@never_cache
def play(request, pk):
    study = _study(pk)
    if request.method == "POST":
        return _post(request, study)
    if study.completed_at:
        return render(request, "learning/intensive_summary.html", {
            "study": study, "summary": intensive.summary(study),
        })
    study = intensive.tick(study)
    if study.paused:
        return _page(request, study, {})
    stage = intensive.stage_of(study)

    done = request.GET.get("done", "")
    if done.isdigit():
        attempt = study.session.attempts.filter(pk=done).exclude(is_correct=None).first()
        if attempt:
            extra = _question_context(study, attempt)
            record = ReviewAttempt.objects.filter(attempt=attempt).exclude(reviewed_at=None).first()
            if record:
                extra.update(review=record, review_outcome=spacing.OUTCOME_LABELS[record.outcome])
            answered = intensive.stage_attempts(study, stage).exclude(is_correct=None).count()
            extra.update(feedback=True, more_in_stage=answered < stage.target)
            return _page(request, study, extra)

    attempt = intensive.question(study)
    if attempt:
        return _page(request, study, _question_context(study, attempt))
    answered = intensive.stage_attempts(study, stage).exclude(is_correct=None).count()
    return _page(request, study, {
        "stage_complete": not stage.is_break, "answered": answered,
        "can_extend": not stage.is_break and stage.key not in intensive.ASSESSMENTS,
    })


def _post(request, study):
    here = redirect("intensive_play", pk=study.pk)
    if study.completed_at:
        if "retest" in request.POST:
            topics = list(dict.fromkeys(study.session.attempts.values_list("topic", flat=True)))[:8]
            if topics:
                return redirect("study_play", pk=planner.start_retest(study.learner, topics).pk)
        return here
    if "pause" in request.POST:
        intensive.pause(study)
    elif "resume" in request.POST:
        intensive.resume(study)
    elif "stop" in request.POST:
        intensive.stop(study)
    elif "advance" in request.POST:
        intensive.advance(study, int(request.POST["advance"]) if request.POST["advance"].isdigit() else 0)
    elif "more" in request.POST:
        intensive.more(study)
    elif not study.paused:
        study = intensive.tick(study)
        attempt = get_object_or_404(
            QuestionAttempt.objects.select_related("session"),
            pk=request.POST.get("attempt") or 0, session=study.session)
        if attempt.is_open:
            invalid = handle_submission(request, attempt, allow_help=attempt.stage in intensive.GUIDED)
            if invalid:
                return _page(request, study, _question_context(study, attempt, invalid))
            attempt.refresh_from_db()
            if attempt.is_open:
                return here
        return redirect(f"{here.url}?done={attempt.pk}")
    return here


@require_POST
def heartbeat(request, pk):
    """Sent while the session page is visible, so reading time is counted."""
    intensive.tick(_study(pk))
    return HttpResponse(status=204)
