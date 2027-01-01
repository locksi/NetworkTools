"""The networking modules: lesson pages, predictions, practice and assessment."""

from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from simulator.services import store
from simulator.services.catalogue import ALL_LABS

from .models import LearnerProfile, PracticeSession
from .networking import MODULES
from .presenters import handle_submission, question_context
from .services import lesson_panel, modules, netdiagram, notebook
from .services import progress_tracker as tracker
from .views_learning import locked_page


def _module(code):
    if code not in MODULES:
        raise Http404("No such module.")
    return MODULES[code]


@never_cache
def module(request, code):
    learner = LearnerProfile.local()
    content = _module(code)
    lock = tracker.explorer_lock(learner)
    if lock:
        return locked_page(request, lock)
    outcome, chosen = None, []
    if request.method == "POST":
        chosen = request.POST.getlist("receivers")
        outcome = modules.predict(learner, code, chosen)
    tracker.mark_open_practice_assisted(learner)
    modules.opened(learner, code)
    all_rows = modules.rows(learner)
    row = next(r for r in all_rows if r["code"] == code)
    data = modules.scenario(code)
    number = content["number"]
    return render(request, "learning/module.html", {
        "module": content, "row": row, "scenario": data, "outcome": outcome, "chosen": chosen,
        "diagram": netdiagram.draw(data["document"], data["caption"]),
        "requires": [next(r for r in all_rows if r["code"] == c) for c in content["requires_codes"]],
        "labs": [ALL_LABS[s] for s in content["labs"]],
        "notebook": notebook.for_page(learner, f"module:{code}"),
        "explorer": netdiagram.devices(data["document"]),
        "panel": lesson_panel.build(learner, code, content, row, all_rows),
        "previous": MODULES.get(f"net{number - 1:02d}"), "next": MODULES.get(f"net{number + 1:02d}"),
    })


@require_POST
def module_practice(request, code):
    learner = LearnerProfile.local()
    _module(code)
    attempt = tracker.start_practice(learner, code, "beginner")
    return redirect("practice_question", pk=attempt.pk)


@require_POST
def module_sandbox(request, code):
    """A private copy of the module's example network, opened in the simulator."""
    content = _module(code)
    learner = LearnerProfile.local()
    name = f"{content['title']} example"[:60]
    row = store.create(learner, name, modules.scenario(code)["document"])
    return redirect("workspace", pk=row.pk)


@require_POST
def module_assess(request, code):
    _module(code)
    session = modules.start_assessment(LearnerProfile.local(), code)
    return redirect("assessment", pk=session.pk)


@never_cache
def assessment(request, pk):
    session = get_object_or_404(PracticeSession, pk=pk, learner=LearnerProfile.local(),
                                mode=PracticeSession.Mode.ASSESS)
    code = session.attempts.first().qtype if session.attempts.exists() else None
    if code is None:
        return redirect("academy")
    if request.method == "POST" and "abandon" in request.POST:
        tracker.end_recall(session)     # discards unanswered questions without scoring them
        return redirect("module", code=code)
    attempt = tracker.current_attempt(session)
    common = {"session": session, "module": MODULES[code], "total": session.attempts.count()}
    if request.method == "POST" and attempt:
        if request.POST.get("attempt") != str(attempt.pk):
            return redirect("assessment", pk=pk)        # stale tab or double submit
        invalid = handle_submission(request, attempt, allow_help=False)
        if invalid:
            return render(request, "learning/assessment.html", {**common, **question_context(attempt, invalid)})
        return redirect("assessment", pk=pk)
    if attempt is None:
        items = [question_context(a) for a in session.attempts.all()]
        return render(request, "learning/assessment_result.html", {
            **common, "items": items, "percent": modules.score(session),
            "score": sum(bool(i["attempt"].is_correct) for i in items),
        })
    return render(request, "learning/assessment.html", {**common, **question_context(attempt)})
