from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .models import Bookmark, LearnerProfile, StudyNote
from .services import notebook
from .services import progress_tracker as tracker
from .views_learning import locked_page


def _open(request):
    """The learner and page being written to; refused while an assessment is open."""
    learner = LearnerProfile.local()
    key = request.POST.get("page", "")
    found = notebook.page(key)
    if not found:
        raise Http404("No such page.")
    return learner, key, found, tracker.explorer_lock(learner)


def _back(request, found):
    anchor = request.POST.get("anchor", "")
    return redirect(found[1] + (f"#{anchor}" if anchor in ("notes", "explain") else ""))


@require_POST
def save_note(request):
    learner, key, found, lock = _open(request)
    if lock:
        return locked_page(request, lock)
    kind = request.POST.get("kind", "")
    if kind not in StudyNote.Kind.values:
        raise Http404("No such note.")
    saved = notebook.save(learner, key, kind, request.POST.get("text", ""))
    messages.info(request, "Saved." if saved else "Removed.")
    return _back(request, found)


@require_POST
def bookmark(request):
    learner, key, found, lock = _open(request)
    if lock:
        return locked_page(request, lock)
    kind, concept = request.POST.get("kind", ""), request.POST.get("concept", "")
    if kind not in Bookmark.Kind.values or (concept not in found[2] if kind == "concept" else concept):
        raise Http404("No such bookmark.")
    notebook.toggle(learner, key, kind, concept)
    if request.POST.get("next") == "notes":
        return redirect("notes")
    return _back(request, found)


@never_cache
def notes(request):
    learner = LearnerProfile.local()
    lock = tracker.explorer_lock(learner)
    if lock:
        return locked_page(request, lock)
    return render(request, "learning/notes.html", notebook.everything(learner))
