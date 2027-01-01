"""Curriculum, puzzles, binary training and challenges."""

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from .curriculum import BY_SLUG, LESSONS, MODULES
from .forms import DifficultyForm
from .models import LearnerProfile, LessonProgress, PracticeSession, QuestionAttempt
from .presenters import diagrams_for, handle_submission, question_context
from .services import challenges
from .services import notebook
from .services import demos
from .services import kinds
from .services import lessons
from .services import progress_tracker as tracker
from .services.visualization import subnet_data
from .views import new_practice

PUZZLES = (
    ("A", "network", "Find the Network", "Work out the network address for an address and prefix."),
    ("B", "table", "Complete the Subnet Table", "Fill in every missing cell. Each one is checked on its own."),
    ("C", "same_network", "Same or Different Network?", "Compare two addresses under one prefix."),
    ("D", "arrange", "Arrange the Subnets", "Place each block at the right boundary on an address strip."),
    ("E", "spot", "Spot the Incorrect Subnet", "Exactly one statement is wrong. Find it and correct it."),
    ("F", "range_pick", "Subnet Boundary Challenge", "Pick the range that really is the subnet."),
)
BINARY_TYPES = ("place_value", "bin2dec", "dec2bin", "ip2bin", "split")


def locked_page(request, lock):
    context = {"lock": lock}
    if lock.mode == PracticeSession.Mode.LESSON:
        progress = LessonProgress.objects.filter(session=lock).first()
        context["lock_lesson"] = BY_SLUG.get(progress.slug) if progress else None
    return render(request, "learning/explorer_locked.html", context)


# --- curriculum ------------------------------------------------------------------

@require_GET
def curriculum(request):
    return render(request, "learning/curriculum.html", lessons.overview(LearnerProfile.local()))


@require_GET
def continue_learning(request):
    pick = lessons.overview(LearnerProfile.local())["recommended"]
    if pick:
        return redirect("lesson", slug=pick["lesson"].slug)
    return redirect("curriculum")


def _step_url(lesson, step, **extra):
    query = "".join(f"&{k}={v}" for k, v in extra.items())
    return f"{reverse('lesson', args=[lesson.slug])}?step={step}{query}"


@never_cache
def lesson(request, slug):
    item = BY_SLUG.get(slug)
    if item is None:
        raise Http404("No such lesson")
    learner = LearnerProfile.local()
    progress = lessons.open_lesson(learner, item)

    step = request.POST.get("step") or request.GET.get("step") or lessons.STEPS[progress.step]
    if step not in lessons.STEPS or lessons.STEPS.index(step) > progress.step:
        step = lessons.STEPS[progress.step]

    lock = tracker.explorer_lock(learner)
    own_check = lock is not None and lock.pk == progress.session_id and step == "check"
    if request.method == "POST":
        return _lesson_post(request, item, progress, step, lock, own_check)
    if lock and not own_check:
        return locked_page(request, lock)

    context = _lesson_context(item, progress, step)
    if not lock:
        context["notebook"] = notebook.for_page(learner, f"lesson:{slug}")
    review = request.GET.get("review", "")
    if step in lessons.QUESTION_STEPS:
        if step == "check" and lessons.stage_done(progress, step):
            return redirect(_step_url(item, "result"))
        lessons.ensure_questions(progress, item, step)
        attempts = list(lessons.stage_attempts(progress, step))
        context.update(total=len(attempts), stage_done=lessons.stage_done(progress, step))
        reviewed = next((a for a in attempts if str(a.pk) == review and not a.is_open), None)
        current = next((a for a in attempts if a.is_open), None)
        if reviewed and step != "check":
            context.update(question_context(reviewed), more=current is not None)
        elif current:
            tracker.mark_shown(current)
            context.update(question_context(current), number=attempts.index(current) + 1)
        else:
            context["items"] = [question_context(a) for a in attempts]
    elif step == "result":
        attempts = lessons.stage_attempts(progress, "check")
        context["items"] = [question_context(a) for a in attempts if not a.is_open]
    else:
        tracker.mark_open_practice_assisted(learner)
        if step == "explain":
            intro = lessons.stage_attempts(progress, "intro").filter(is_correct__isnull=False).first()
            context["intro_item"] = question_context(intro) if intro else None
        elif step == "demo" and item.demo == "explorer":
            ip, prefix = item.demo_address
            context.update(viz=subnet_data(ip, prefix), demo_ip=ip, demo_prefix=prefix)
        elif step == "demo" and item.demo in ("plan", "summary"):
            context["panels"] = demos.panels(item.demo)
        elif step == "example":
            example = kinds.Draft(**item.example)
            kind = kinds.get(example.qtype)
            context.update(
                example_prompt=kind.prompt(example),
                example_steps=kind.solution(example),
                example_answer=kind.answer_text(example),
                diagrams=diagrams_for(example, "example"),
            )
    return render(request, "learning/lesson.html", context)


def _lesson_context(item, progress, step):
    position = LESSONS.index(item)
    reached = progress.step
    return {
        "lesson": item,
        "module_title": MODULES[item.module],
        "progress": progress,
        "step": step,
        "step_label": lessons.STEP_LABELS[step],
        "steps_nav": [
            {"code": code, "label": lessons.STEP_LABELS[code], "open": i <= reached, "current": code == step}
            for i, code in enumerate(lessons.STEPS[:-1])
        ],
        "next_lesson": LESSONS[position + 1] if position + 1 < len(LESSONS) else None,
        "restart_form": DifficultyForm(initial={"difficulty": progress.difficulty}),
    }


def _lesson_post(request, item, progress, step, lock, own_check):
    if "abandon" in request.POST or "retake" in request.POST:
        lessons.abandon_check(progress)
        return redirect(_step_url(item, "check") if "retake" in request.POST else reverse("curriculum"))
    if lock and not own_check:
        return locked_page(request, lock)
    if "restart" in request.POST:
        form = DifficultyForm(request.POST)
        if form.is_valid():
            lessons.restart(progress, form.cleaned_data["difficulty"])
        return redirect("lesson", slug=item.slug)
    if "skip" in request.POST:
        lessons.skip_to_check(progress)
        return redirect(_step_url(item, "check"))
    if "continue" in request.POST:
        return redirect(_step_url(item, lessons.advance(progress, step)))
    if step not in lessons.QUESTION_STEPS:
        return redirect(_step_url(item, step))

    attempt = get_object_or_404(
        QuestionAttempt.objects.select_related("session"),
        pk=request.POST.get("attempt") or 0,
        session_id=progress.session_id,
    )
    if attempt.is_open and lessons.stage_attempts(progress, step).filter(pk=attempt.pk).exists():
        invalid = handle_submission(request, attempt, allow_help=step in ("reconstruct", "practice"))
        if invalid:
            attempts = list(lessons.stage_attempts(progress, step))
            context = _lesson_context(item, progress, step)
            context.update(question_context(attempt, invalid), total=len(attempts),
                           number=attempts.index(attempt) + 1)
            return render(request, "learning/lesson.html", context)
    attempt.refresh_from_db()
    if step == "check":
        if lessons.record_check(progress):
            return redirect(_step_url(item, "result"))
        return redirect(_step_url(item, "check"))
    if attempt.is_open:
        return redirect(_step_url(item, step))
    return redirect(_step_url(item, step, review=attempt.pk))


# --- puzzles and binary training --------------------------------------------------

def _start_from(request, allowed):
    """Start a practice question chosen on the puzzle or binary page."""
    qtype = request.POST.get("qtype")
    form = DifficultyForm(request.POST)
    if qtype in allowed and form.is_valid():
        return new_practice(LearnerProfile.local(), qtype, form.cleaned_data["difficulty"])
    return None


def puzzles(request):
    if request.method == "POST":
        response = _start_from(request, [p[1] for p in PUZZLES])
        if response:
            return response
    return render(request, "learning/puzzles.html",
                  {"puzzles": PUZZLES, "form": DifficultyForm(initial={"difficulty": "beginner"})})


def suggested_binary_level(learner):
    """Step up after 4 of the last 5 binary answers at a level were independent."""
    mine = [a for a in tracker.answered_attempts(learner) if a.topic == "binary"]
    level = "beginner"
    for lower, higher in (("beginner", "intermediate"), ("intermediate", "advanced")):
        recent = [a for a in mine if a.difficulty == lower][-5:]
        if len(recent) == 5 and sum(a.independent for a in recent) >= 4:
            level = higher
    return level


@never_cache
def binary_training(request):
    if request.method == "POST":
        response = _start_from(request, BINARY_TYPES)
        if response:
            return response
    learner = LearnerProfile.local()
    lock = tracker.explorer_lock(learner)
    if lock:
        return locked_page(request, lock)
    tracker.mark_open_practice_assisted(learner)
    level = suggested_binary_level(learner)
    return render(request, "learning/binary.html", {
        "exercises": [(code, kinds.get(code).label) for code in BINARY_TYPES],
        "form": DifficultyForm(initial={"difficulty": level}),
        "level": level,
    })


# --- challenges --------------------------------------------------------------------

def challenge_list(request):
    learner = LearnerProfile.local()
    if request.method == "POST":
        form = DifficultyForm(request.POST)
        slug = request.POST.get("slug")
        if slug in challenges.CHALLENGES and form.is_valid():
            running = challenges.current(learner)
            if running and running.challenge.slug != slug:
                messages.info(request, "Finish or quit your current challenge first.")
            session = challenges.start(learner, slug, form.cleaned_data["difficulty"])
            return redirect("challenge_play", pk=session.pk)
    best = challenges.best_scores(learner)
    return render(request, "learning/challenges.html", {
        "challenges": [{"slug": s, **c, "best": best.get(s)} for s, c in challenges.CHALLENGES.items()],
        "running": challenges.current(learner),
        "recent": challenges.results(learner, limit=8),
        "form": DifficultyForm(initial={"difficulty": "beginner"}),
    })


@never_cache
def challenge_play(request, pk):
    session = get_object_or_404(
        PracticeSession.objects.select_related("challenge"),
        pk=pk, learner=LearnerProfile.local(), mode=PracticeSession.Mode.CHALLENGE,
        challenge__isnull=False,  # a quit run has no result record
    )
    definition = challenges.CHALLENGES[session.challenge.slug]
    total = session.challenge.total
    context = {"session": session, "challenge": definition, "total": total}

    if request.method == "POST":
        if "quit" in request.POST:
            if session.completed_at is None:
                challenges.quit_challenge(session)
                messages.info(request, "Challenge ended. No score was saved.")
            return redirect("challenge")
        attempt = get_object_or_404(
            QuestionAttempt.objects.select_related("session"),
            pk=request.POST.get("attempt") or 0, session=session)
        if attempt.is_open and attempt.pk == tracker.current_attempt(session).pk:
            invalid = handle_submission(request, attempt, allow_help=False)
            if invalid:
                context.update(question_context(attempt, invalid), number=attempt.position)
                return render(request, "learning/challenge_play.html", context)
        return redirect("challenge_play", pk=session.pk)

    attempt = tracker.current_attempt(session)
    if attempt:
        context.update(question_context(attempt), number=attempt.position)
        return render(request, "learning/challenge_play.html", context)
    context.update(
        result=session.challenge,
        items=[question_context(a) for a in session.attempts.all()],
    )
    return render(request, "learning/challenge_result.html", context)
