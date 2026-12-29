"""Network Design Lab and written explanations."""

import random

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache

from .forms import DifficultyForm
from .models import LearnerProfile, NetworkDesignAttempt, WrittenReflection
from .services import demos
from .services import kinds
from .services import progress_tracker as tracker
from .services import reflections
from .services import vlsm_engine as vlsm
from .services.kinds import vlsm as vlsm_kinds
from .views import new_practice
from .views_learning import locked_page

PRACTICE_TYPES = tuple(c for c, k in kinds.REGISTRY.items() if k.topic in ("vlsm", "summary", "trouble"))


def _rows(data):
    """Segments from the posted form, skipping rows left completely empty."""
    columns = (data.getlist("name"), data.getlist("hosts"), data.getlist("alloc"))
    rows = [{"name": n.strip()[:30], "hosts": h.strip()[:9], "alloc": a.strip()[:40]}
            for n, h, a in zip(*columns)]
    return [r for r in rows if any(r.values())][:vlsm.MAX_SEGMENTS]


def _same_brief(attempt, parent, segments):
    return attempt.parent == parent and [(s["name"], s["hosts"]) for s in attempt.segments] == \
        [(s["name"], s["hosts"]) for s in segments]


def _submit(learner, parent, rows):
    """Validate and store a plan. Returns the saved attempt."""
    if not rows:
        raise vlsm.PlanError("Add at least one segment.")
    segments = []
    for number, row in enumerate(rows, start=1):
        segments.append({"name": row["name"] or f"Segment {number}",
                         "hosts": vlsm.parse_hosts(row["hosts"]), "alloc": row["alloc"]})
    report = vlsm.validate_plan(parent, segments)
    parent = str(report["parent"])
    latest = learner.designs.first()
    if latest and latest.parent == parent and latest.segments == segments:
        return latest  # a repeated submission is not a new design
    return NetworkDesignAttempt.objects.create(
        learner=learner, parent=parent, segments=segments,
        valid=report["valid"], minimal=report["minimal"])


@never_cache
def design(request, pk=None):
    learner = LearnerProfile.local()
    if request.method == "POST" and "qtype" in request.POST:
        form = DifficultyForm(request.POST)
        if request.POST["qtype"] in PRACTICE_TYPES and form.is_valid():
            return new_practice(learner, request.POST["qtype"], form.cleaned_data["difficulty"])
        return redirect("design")
    lock = tracker.explorer_lock(learner)
    if lock:
        return locked_page(request, lock)
    tracker.mark_open_practice_assisted(learner)

    attempt = get_object_or_404(NetworkDesignAttempt, pk=pk, learner=learner) if pk else None
    parent, rows, error = demos.EXAMPLE_PARENT, None, ""
    if request.method == "POST":
        parent, rows = request.POST.get("parent", "").strip()[:40], _rows(request.POST)
        if "new" in request.POST:
            form = DifficultyForm(request.POST)
            level = form.cleaned_data["difficulty"] if form.is_valid() else "beginner"
            rng = random.SystemRandom()
            network = vlsm_kinds.parent_network(level, rng)
            parent = str(network)
            rows = [{"name": n, "hosts": h, "alloc": ""} for n, h in
                    vlsm_kinds.departments(network, vlsm_kinds.sized(level, rng), rng, 0.9)]
        elif "add" in request.POST:
            rows.append({"name": "", "hosts": "", "alloc": ""})
        elif "check" in request.POST:
            try:
                return redirect("design_attempt", pk=_submit(learner, parent, rows).pk)
            except vlsm.PlanError as problem:
                error = str(problem)
    elif attempt:
        parent, rows = attempt.parent, attempt.segments
    if rows is None:
        rows = [{"name": n, "hosts": h, "alloc": ""} for n, h in demos.EXAMPLE_DEPARTMENTS]

    context = {
        "parent": parent, "rows": rows, "error": error, "attempt": attempt,
        "can_add": len(rows) < vlsm.MAX_SEGMENTS,
        "level_form": DifficultyForm(initial={"difficulty": "beginner"}),
        "exercises": [(c, kinds.get(c).label) for c in PRACTICE_TYPES],
        "history": learner.designs.all()[:8],
    }
    if attempt and request.method != "POST":
        report = vlsm.validate_plan(attempt.parent, attempt.segments)
        context["report"] = report
        context["map"] = vlsm.space_map(
            report["parent"], [(r["name"], r["network"]) for r in report["rows"] if r["network"]])
    return render(request, "learning/design.html", context)


@never_cache
def design_reveal(request, pk):
    """One worked plan, offered only for a requirement that has been attempted."""
    learner = LearnerProfile.local()
    lock = tracker.explorer_lock(learner)
    if lock:
        return locked_page(request, lock)
    attempt = get_object_or_404(NetworkDesignAttempt, pk=pk, learner=learner)
    departments = [(s["name"], s["hosts"]) for s in attempt.segments]
    if not vlsm.fits(attempt.parent, [h for _, h in departments]):
        messages.info(request, f"No valid plan exists: the smallest blocks need "
                               f"{vlsm.minimum_total([h for _, h in departments])} addresses, "
                               f"more than {attempt.parent} holds.")
        return redirect("design_attempt", pk=pk)
    return render(request, "learning/design_demo.html", {
        "panels": demos.plan_panels(attempt.parent, departments), "attempt": attempt,
    })


@never_cache
def design_demo(request):
    lock = tracker.explorer_lock(LearnerProfile.local())
    if lock:
        return locked_page(request, lock)
    tracker.mark_open_practice_assisted(LearnerProfile.local())
    return render(request, "learning/design_demo.html", {"panels": demos.plan_panels()})


# --- written explanations -------------------------------------------------------

@never_cache
def explain(request):
    learner = LearnerProfile.local()
    lock = tracker.explorer_lock(learner)
    if lock:
        return locked_page(request, lock)
    error, text = "", ""
    if request.method == "POST":
        kind, seed = request.POST.get("kind"), request.POST.get("seed", "")
        text = request.POST.get("text", "").strip()[:4000]
        if kind not in reflections.PROMPTS or not seed.isdigit():
            return redirect("explain")
        if len(text) >= 20:
            saved, _ = WrittenReflection.objects.get_or_create(
                learner=learner, kind=kind, params={"seed": int(seed)}, text=text)
            return redirect("reflection", pk=saved.pk)
        error = "Write at least a sentence (20 characters) before seeing the worked answer."
    else:
        kind = request.GET.get("kind")
        kind = kind if kind in reflections.PROMPTS else random.choice(list(reflections.PROMPTS))
        seed = str(random.randrange(10 ** 6))
    return render(request, "learning/explain.html", {
        "kind": kind, "seed": seed, "text": text, "error": error,
        "question": reflections.question(kind, int(seed)),
        "kinds": [(k, v[0]) for k, v in reflections.PROMPTS.items()],
        "history": learner.reflections.all()[:8],
    })


@never_cache
def reflection(request, pk):
    learner = LearnerProfile.local()
    lock = tracker.explorer_lock(learner)
    if lock:
        return locked_page(request, lock)
    saved = get_object_or_404(WrittenReflection, pk=pk, learner=learner)
    items = reflections.PROMPTS[saved.kind][1]
    if request.method == "POST":
        saved.checked = [i for i in items if i in request.POST.getlist("item")]
        saved.assessed = True
        saved.save(update_fields=["checked", "assessed"])
        messages.info(request, "Self-assessment saved. It does not count towards your scores.")
        return redirect("reflection", pk=pk)
    tracker.mark_open_practice_assisted(learner)
    return render(request, "learning/reflection.html", {
        "saved": saved, "items": items, "question": reflections.question(saved.kind, saved.params["seed"]),
        "worked": reflections.worked(saved.kind, saved.params["seed"]),
    })
