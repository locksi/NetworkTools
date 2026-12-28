from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from .forms import AnswerForm, DifficultyForm, PracticeSetupForm, SubnetForm
from .models import (
    ConceptMistake,
    LearnerProfile,
    LearningModule,
    PracticeSession,
    QuestionAttempt,
)
from .services import answer_validator as validator
from .services import progress_tracker as tracker
from .services import question_generator as generator
from .services.visualization import subnet_data

Mode = PracticeSession.Mode


def _attempt_for(request, pk, mode):
    return get_object_or_404(
        QuestionAttempt.objects.select_related("session"),
        pk=pk,
        session__learner=LearnerProfile.local(),
        session__mode=mode,
    )


def _question_context(attempt, form=None):
    """Template data for a question. Solutions are added only once it is closed."""
    context = {
        "attempt": attempt,
        "prompt": validator.prompt(attempt),
        "answer_format": validator.answer_format(attempt.qtype),
        "form": form or AnswerForm(),
    }
    if not attempt.is_open:
        context.update(
            correct_answer=validator.correct_answer(attempt),
            steps=validator.worked_solution(attempt),
            viz=subnet_data(attempt.ip, attempt.prefix),
            viz_id=f"viz-{attempt.pk}",
            example_only=attempt.qtype not in ("network", "broadcast"),
        )
    return context


@require_GET
def dashboard(request):
    learner = LearnerProfile.local()
    context = tracker.dashboard(learner)
    context["modules"] = LearningModule.objects.prefetch_related("topics")
    return render(request, "learning/dashboard.html", context)


def start_learning(request):
    """Diagnostic first; afterwards, a problem on the weakest topic."""
    learner = LearnerProfile.local()
    diagnostic_done = learner.sessions.filter(mode=Mode.DIAGNOSTIC, completed_at__isnull=False).exists()
    if request.method == "POST":
        if not diagnostic_done:
            return redirect("diagnostic")
        return _new_practice(learner, "weakest", "beginner")
    topic = tracker.weakest_topic(learner) if diagnostic_done else None
    return render(
        request,
        "learning/start.html",
        {"diagnostic_done": diagnostic_done, "topic": generator.TOPICS.get(topic)},
    )


# --- diagnostic -----------------------------------------------------------------

@never_cache
def diagnostic(request):
    learner = LearnerProfile.local()
    session = learner.sessions.filter(mode=Mode.DIAGNOSTIC, completed_at=None).first()
    if request.method == "POST" and session is None and "start" in request.POST:
        tracker.start_diagnostic(learner)
        return redirect("diagnostic")
    if session is None:
        return render(
            request,
            "learning/diagnostic_intro.html",
            {"previous": learner.sessions.filter(mode=Mode.DIAGNOSTIC, completed_at__isnull=False).first()},
        )

    attempt = tracker.current_attempt(session)
    form = None
    if request.method == "POST":
        target = _attempt_for(request, request.POST.get("attempt") or 0, Mode.DIAGNOSTIC)
        if target.pk != attempt.pk:
            return redirect("diagnostic")  # stale tab or double submit
        if "dont_know" in request.POST:
            tracker.give_up(attempt.pk)
        else:
            form = AnswerForm(request.POST)
            if not form.is_valid():
                return render(request, "learning/diagnostic.html", _question_context(attempt, form))
            tracker.submit_answer(attempt.pk, form.cleaned_data["answer"])
        session.refresh_from_db()
        if session.completed_at:
            return redirect("diagnostic_result", pk=session.pk)
        return redirect("diagnostic")
    return render(request, "learning/diagnostic.html", _question_context(attempt, form))


@require_GET
def diagnostic_result(request, pk):
    session = get_object_or_404(
        PracticeSession,
        pk=pk,
        learner=LearnerProfile.local(),
        mode=Mode.DIAGNOSTIC,
        completed_at__isnull=False,
    )
    topics = [
        {
            "title": generator.TOPICS[slug],
            "correct": correct,
            "total": total,
            "percent": round(100 * correct / total),
            "level": "Solid" if correct == total else "Developing" if correct * 2 >= total else "Needs attention",
        }
        for slug, (correct, total) in session.result.by_topic.items()
    ]
    items = [_question_context(a) for a in session.attempts.all()]
    return render(
        request,
        "learning/diagnostic_result.html",
        {
            "result": session.result,
            "topics": topics,
            "weak": [t["title"] for t in topics if t["correct"] < t["total"]],
            "items": items,
        },
    )


# --- practice -------------------------------------------------------------------

def _new_practice(learner, qtype, difficulty):
    if qtype == "weakest":
        topic = tracker.weakest_topic(learner)
        qtype = next(q for q, (t, _) in generator.QTYPES.items() if t == topic)
    attempt = tracker.start_practice(learner, qtype, difficulty)
    return redirect("practice_question", pk=attempt.pk)


def practice(request):
    learner = LearnerProfile.local()
    form = PracticeSetupForm(request.POST or None, initial={"difficulty": "beginner"})
    if request.method == "POST" and form.is_valid():
        return _new_practice(learner, form.cleaned_data["qtype"], form.cleaned_data["difficulty"])
    unfinished = QuestionAttempt.objects.filter(
        session__learner=learner, session__mode=Mode.PRACTICE, is_correct=None
    ).order_by("-pk").first()
    return render(request, "learning/practice.html", {"form": form, "unfinished": unfinished})


@never_cache
def practice_question(request, pk):
    attempt = _attempt_for(request, pk, Mode.PRACTICE)
    if request.method == "POST":
        if "hint" in request.POST:
            tracker.request_hint(attempt)
        elif "solution" in request.POST:
            tracker.give_up(attempt.pk)
        else:
            form = AnswerForm(request.POST)
            if not form.is_valid():
                return render(request, "learning/practice_question.html", _question_context(attempt, form))
            tracker.submit_answer(attempt.pk, form.cleaned_data["answer"])
        return redirect("practice_question", pk=attempt.pk)
    if attempt.is_open:
        tracker.mark_shown(attempt)
    return render(request, "learning/practice_question.html", _question_context(attempt))


@require_POST
def practice_similar(request, pk):
    attempt = _attempt_for(request, pk, Mode.PRACTICE)
    return _new_practice(LearnerProfile.local(), attempt.qtype, attempt.difficulty)


# --- active recall ---------------------------------------------------------------

def recall(request):
    learner = LearnerProfile.local()
    session = learner.sessions.filter(mode=Mode.RECALL, completed_at=None).first()
    form = DifficultyForm(request.POST or None, initial={"difficulty": "beginner"})
    if request.method == "POST" and form.is_valid():
        session = tracker.start_recall(learner, form.cleaned_data["difficulty"])
        return redirect("recall_session", pk=session.pk)
    return render(
        request,
        "learning/recall.html",
        {"form": form, "session": session, "length": tracker.RECALL_LENGTH},
    )


@never_cache
def recall_session(request, pk):
    session = get_object_or_404(PracticeSession, pk=pk, learner=LearnerProfile.local(), mode=Mode.RECALL)

    if request.method == "POST":
        if "end" in request.POST:
            tracker.end_recall(session)
            messages.info(request, "Recall set ended. Unanswered questions were not scored.")
            return redirect("recall")
        attempt = _attempt_for(request, request.POST.get("attempt") or 0, Mode.RECALL)
        if attempt.session_id != session.pk or not attempt.is_open:
            return redirect("recall_session", pk=session.pk)
        if "dont_know" in request.POST:
            tracker.give_up(attempt.pk)
        else:
            form = AnswerForm(request.POST)
            if not form.is_valid():
                return render(
                    request,
                    "learning/recall_session.html",
                    {**_question_context(attempt, form), "session": session, "length": session.attempts.count()},
                )
            tracker.submit_answer(attempt.pk, form.cleaned_data["answer"])
        return redirect(f"{request.path}?review={attempt.pk}")

    review = request.GET.get("review", "")
    if review.isdigit():
        attempt = _attempt_for(request, review, Mode.RECALL)
        if attempt.session_id == session.pk and not attempt.is_open:
            return render(
                request,
                "learning/recall_review.html",
                {**_question_context(attempt), "session": session, "length": session.attempts.count()},
            )

    attempt = tracker.current_attempt(session)
    if attempt is None:
        attempts = list(session.attempts.all())
        return render(
            request,
            "learning/recall_summary.html",
            {
                "items": [_question_context(a) for a in attempts],
                "score": sum(bool(a.is_correct) for a in attempts),
                "total": len(attempts),
            },
        )
    return render(
        request,
        "learning/recall_session.html",
        {**_question_context(attempt), "session": session, "length": session.attempts.count()},
    )


# --- explorer --------------------------------------------------------------------

@require_GET
@never_cache
@ensure_csrf_cookie
def explorer(request):
    learner = LearnerProfile.local()
    lock = tracker.explorer_lock(learner)
    if lock:
        return render(request, "learning/explorer_locked.html", {"lock": lock})
    tracker.mark_open_practice_assisted(learner)
    form = SubnetForm(request.GET if "ip" in request.GET else {"ip": "192.168.10.70", "prefix": 26})
    viz = subnet_data(form.cleaned_data["ip"], form.cleaned_data["prefix"]) if form.is_valid() else None
    return render(request, "learning/explorer.html", {"form": form, "viz": viz})


@require_GET
@never_cache
def subnet_api(request):
    learner = LearnerProfile.local()
    if tracker.explorer_lock(learner):
        return JsonResponse(
            {"errors": ["The calculator is locked while a diagnostic or recall set is unfinished."]},
            status=403,
        )
    form = SubnetForm(request.GET)
    if not form.is_valid():
        return JsonResponse({"errors": [e for errors in form.errors.values() for e in errors]}, status=400)
    tracker.mark_open_practice_assisted(learner)
    return JsonResponse(subnet_data(form.cleaned_data["ip"], form.cleaned_data["prefix"]))


# --- mistakes and upcoming features ----------------------------------------------

@require_GET
def mistakes(request):
    learner = LearnerProfile.local()
    lock = tracker.explorer_lock(learner)
    if lock:
        return render(request, "learning/explorer_locked.html", {"lock": lock})
    attempts = (
        QuestionAttempt.objects.filter(
            session__learner=learner, is_correct__isnull=False, mistakes__isnull=False
        )
        .distinct()
        .prefetch_related("mistakes")
        .select_related("session")
        .order_by("-answered_at", "-pk")[:25]
    )
    items = []
    for attempt in attempts:
        item = _question_context(attempt)
        item["mistakes"] = [
            (validator.MISTAKES[m.category], m.submitted) for m in reversed(attempt.mistakes.all())
        ]
        items.append(item)
    total = ConceptMistake.objects.filter(attempt__session__learner=learner).count()
    return render(request, "learning/mistakes.html", {"items": items, "total": total})


@require_POST
def mistake_retry(request, pk):
    attempt = get_object_or_404(QuestionAttempt, pk=pk, session__learner=LearnerProfile.local())
    return _new_practice(LearnerProfile.local(), attempt.qtype, attempt.difficulty)


UPCOMING = {
    "challenge": ("Challenge Mode", "Milestone 2",
                  "Puzzle challenges: complete the table, same or different network, arranging subnets and timed runs."),
    "mastery": ("Test My Mastery", "Milestone 5",
                "A randomised, hint-free final examination with a topic-by-topic report."),
}


@require_GET
def upcoming(request, feature):
    title, milestone, description = UPCOMING[feature]
    return render(
        request,
        "learning/upcoming.html",
        {"title": title, "milestone": milestone, "description": description},
    )
