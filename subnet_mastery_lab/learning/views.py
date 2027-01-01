from django.contrib import messages
from django.http import JsonResponse
from django.urls import reverse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from . import learning_config as config
from .forms import DifficultyForm, PracticeSetupForm, SubnetForm
from .models import (
    ConceptMistake,
    LearnerProfile,
    PracticeSession,
    QuestionAttempt,
)
from .presenters import handle_submission, question_context
from .services import academy
from .services import analytics
from .services import adaptive_engine as adaptive
from .services import answer_validator as validator
from .services import challenges
from .services import intensive_study as intensive
from .services import kinds
from .services import lessons
from .services import progress_tracker as tracker
from .services import spaced_repetition as spacing
from .services import mastery_map
from .services.visualization import subnet_data

Mode = PracticeSession.Mode


def _attempt_for(request, pk, mode):
    return get_object_or_404(
        QuestionAttempt.objects.select_related("session"),
        pk=pk,
        session__learner=LearnerProfile.local(),
        session__mode=mode,
    )


@require_GET
def dashboard(request):
    learner = LearnerProfile.local()
    context = tracker.dashboard(learner)
    context["curriculum"] = lessons.overview(learner)
    context["study_lengths"] = config.SESSION_LENGTHS
    context["intensive"] = {
        "current": intensive.current(learner),
        "completed": learner.intensive_sessions.exclude(completed_at=None).count(),
    }
    context["advanced"] = {
        "topics": [t for t in context["topics"] if t["slug"] in adaptive.ADVANCED_TOPICS],
        "module": next(m for m in context["curriculum"]["modules"] if m["number"] == 6),
        "designs": learner.designs.count(),
        "valid_designs": learner.designs.filter(valid=True).count(),
    }
    context["challenge_results"] = challenges.results(learner, limit=4)
    context["learner"] = learner
    context["tracks"] = LearnerProfile.Track.choices
    context["labs"] = academy.lab_record(learner)
    context["next_lab"] = academy.next_lab(learner)
    context["network"] = mastery_map.overview(learner)
    days = analytics.activity(learner)
    context["activity"] = days
    context["week"] = analytics.week(days)
    context["trend"] = analytics.accuracy_trend(days)
    context["completion"] = analytics.lab_completion(learner)
    context["trouble_pick"] = analytics.troubleshooting_pick(context["network"]["troubleshooting"])
    context["fresh"] = not (context["overall"]["attempted"] or context["labs"]["attempts"] or any(d["total"] for d in days))
    return render(request, "learning/dashboard.html", context)


def start_learning(request):
    """Diagnostic first; afterwards, a problem on the weakest topic."""
    learner = LearnerProfile.local()
    diagnostic_done = learner.sessions.filter(mode=Mode.DIAGNOSTIC, completed_at__isnull=False).exists()
    if request.method == "POST":
        if not diagnostic_done:
            return redirect("diagnostic")
        return new_practice(learner, "weakest", "adaptive")
    topic = tracker.weakest_topic(learner) if diagnostic_done else None
    return render(
        request,
        "learning/start.html",
        {"diagnostic_done": diagnostic_done, "topic": kinds.ALL_TOPICS.get(topic),
         "recommended": lessons.overview(learner)["recommended"],
         "pick": tracker.priorities(learner, include_due=False)[0] if diagnostic_done else None,
         "due_count": len(spacing.due(learner))},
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
    if request.method == "POST":
        target = _attempt_for(request, request.POST.get("attempt") or 0, Mode.DIAGNOSTIC)
        if target.pk != attempt.pk:
            return redirect("diagnostic")  # stale tab or double submit
        invalid = handle_submission(request, attempt, allow_help=False)
        if invalid:
            return render(request, "learning/diagnostic.html", question_context(attempt, invalid))
        session.refresh_from_db()
        if session.completed_at:
            return redirect("diagnostic_result", pk=session.pk)
        return redirect("diagnostic")
    return render(request, "learning/diagnostic.html", question_context(attempt))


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
            "title": kinds.ALL_TOPICS[slug],
            "correct": correct,
            "total": total,
            "percent": round(100 * correct / total),
            "level": "Solid" if correct == total else "Developing" if correct * 2 >= total else "Needs attention",
        }
        for slug, (correct, total) in session.result.by_topic.items()
    ]
    items = [question_context(a) for a in session.attempts.all()]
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

# The question type offered when a topic is the weakest one.
TOPIC_DEFAULT = {"cidr": "host_bits", "mask": "mask", "network": "network", "broadcast": "broadcast",
                 "hosts": "hosts", "binary": "bin2dec", "boundaries": "same_network", "mixed": "table",
                 "vlsm": "vlsm_prefix", "summary": "sum_exact", "trouble": "ts_mask"}


def new_practice(learner, qtype, difficulty):
    if qtype == "weakest":
        topic = tracker.weakest_topic(learner)
        qtype = TOPIC_DEFAULT[topic]
        if difficulty == "adaptive":
            difficulty = tracker.priorities(learner, include_due=False)[0]["difficulty"]
    attempt = tracker.start_practice(learner, qtype, difficulty)
    return redirect("practice_question", pk=attempt.pk)


def practice(request):
    learner = LearnerProfile.local()
    form = PracticeSetupForm(request.POST or None, initial={"difficulty": "beginner"})
    if request.method == "POST" and form.is_valid():
        return new_practice(learner, form.cleaned_data["qtype"], form.cleaned_data["difficulty"])
    unfinished = QuestionAttempt.objects.filter(
        session__learner=learner, session__mode=Mode.PRACTICE, is_correct=None
    ).order_by("-pk").first()
    return render(request, "learning/practice.html", {"form": form, "unfinished": unfinished})


@never_cache
def practice_question(request, pk):
    attempt = _attempt_for(request, pk, Mode.PRACTICE)
    if request.method == "POST":
        if attempt.is_open:
            invalid = handle_submission(request, attempt, allow_help=True)
            if invalid:
                return render(request, "learning/practice_question.html", question_context(attempt, invalid))
        return redirect("practice_question", pk=attempt.pk)
    if attempt.is_open:
        tracker.mark_shown(attempt)
    return render(request, "learning/practice_question.html", question_context(attempt))


@require_POST
def practice_similar(request, pk):
    attempt = _attempt_for(request, pk, Mode.PRACTICE)
    return new_practice(LearnerProfile.local(), attempt.qtype, attempt.difficulty)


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
        invalid = handle_submission(request, attempt, allow_help=False)
        if invalid:
            return render(
                request,
                "learning/recall_session.html",
                {**question_context(attempt, invalid), "session": session, "length": session.attempts.count()},
            )
        return redirect(f"{request.path}?review={attempt.pk}")

    review = request.GET.get("review", "")
    if review.isdigit():
        attempt = _attempt_for(request, review, Mode.RECALL)
        if attempt.session_id == session.pk and not attempt.is_open:
            return render(
                request,
                "learning/recall_review.html",
                {**question_context(attempt), "session": session, "length": session.attempts.count()},
            )

    attempt = tracker.current_attempt(session)
    if attempt is None:
        attempts = list(session.attempts.all())
        return render(
            request,
            "learning/recall_summary.html",
            {
                "items": [question_context(a) for a in attempts],
                "score": sum(bool(a.is_correct) for a in attempts),
                "total": len(attempts),
            },
        )
    return render(
        request,
        "learning/recall_session.html",
        {**question_context(attempt), "session": session, "length": session.attempts.count()},
    )


# --- explorer --------------------------------------------------------------------

@require_GET
@never_cache
@ensure_csrf_cookie
def explorer(request):
    learner = LearnerProfile.local()
    lock = tracker.explorer_lock(learner)
    if lock:
        return locked_page(request, lock)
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
            {"errors": ["The calculator is locked while an assessment or challenge is unfinished."]},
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
        return locked_page(request, lock)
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
        item = question_context(attempt)
        item["mistakes"] = [
            (validator.MISTAKES[m.category], m.submitted) for m in reversed(attempt.mistakes.all())
        ]
        items.append(item)
    total = ConceptMistake.objects.filter(attempt__session__learner=learner).count()
    return render(request, "learning/mistakes.html", {"items": items, "total": total})


@require_POST
def mistake_retry(request, pk):
    attempt = get_object_or_404(QuestionAttempt, pk=pk, session__learner=LearnerProfile.local())
    return new_practice(LearnerProfile.local(), attempt.qtype, attempt.difficulty)


@require_GET
def knowledge_map(request):
    nodes = [n for level in mastery_map.knowledge_map(LearnerProfile.local()) for n in level]
    route = mastery_map.recommended_path(nodes)
    for node in nodes:
        node["href"] = (reverse("module", args=[node["arg"]]) if node["url"] == "module"
                        else reverse(node["url"]) if node["url"] else "")
    areas = []
    for area in ("Subnetting", "Switching", "Routing", "Later milestone"):
        areas.append({"name": area, "nodes": [n for n in nodes if n["area"] == area]})
    titles = {n["id"]: n["title"] for n in nodes}
    return render(request, "learning/map.html", {
        "areas": areas, "states": mastery_map.STATES, "next_id": route["next"],
        "next_title": titles.get(route["next"], ""), "path_titles": [titles[k] for k in route["path"]],
        "data": {"nodes": nodes, "next": route["next"], "path": route["path"],
                 "labs": reverse("labs"), "practice": reverse("practice")},
    })


UPCOMING = {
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


def locked_page(request, lock):
    from .views_learning import locked_page as render_locked

    return render_locked(request, lock)
