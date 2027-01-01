"""Notes and bookmarks on lessons. Nothing here feeds mastery, scores or schedules."""

from django.urls import reverse

from ..models import Bookmark, StudyNote
from ..networking import MODULES
from .lessons import BY_SLUG

MAX_TEXT = 8000


def page(key):
    """(title, url, concepts) for a page that can hold notes, or None."""
    kind, _, name = key.partition(":")
    if kind == "module" and name in MODULES:
        module = MODULES[name]
        return module["title"], reverse("module", args=[name]), [*module["objectives"], *module["mistakes"]]
    if kind == "lesson" and name in BY_SLUG:
        lesson = BY_SLUG[name]
        return lesson.title, reverse("lesson", args=[name]), [lesson.title]
    return None


def save(learner, key, kind, text):
    """Keep the text, or remove the note when it has been emptied."""
    text = text.strip()[:MAX_TEXT]
    if not text:
        learner.notes.filter(page=key, kind=kind).delete()
        return None
    return StudyNote.objects.update_or_create(learner=learner, page=key, kind=kind, defaults={"text": text})[0]


def toggle(learner, key, kind, concept=""):
    """Add the bookmark, or remove it if it is there. Returns whether it now exists."""
    removed, _ = learner.bookmarks.filter(page=key, kind=kind, concept=concept).delete()
    if not removed:
        Bookmark.objects.create(learner=learner, page=key, kind=kind, concept=concept)
    return not removed


def for_page(learner, key):
    found = page(key)
    notes = {n.kind: n for n in learner.notes.filter(page=key)}
    marks = list(learner.bookmarks.filter(page=key))
    return {
        "key": key, "concepts": found[2], "note": notes.get("note"), "explanation": notes.get("explanation"),
        "bookmarked": any(m.kind == "page" for m in marks), "revise": any(m.kind == "revise" for m in marks),
        "difficult": [m.concept for m in marks if m.kind == "concept"],
    }


def everything(learner):
    """All notes and bookmarks with the page each belongs to; content that no longer exists is skipped."""
    def described(items):
        for item in items:
            found = page(item.page)
            if found:
                yield {"item": item, "title": found[0], "url": found[1]}

    marks = learner.bookmarks.all()
    return {
        "notes": list(described(learner.notes.all())),
        "pages": list(described(m for m in marks if m.kind == "page")),
        "revise": list(described(m for m in marks if m.kind == "revise")),
        "concepts": list(described(m for m in marks if m.kind == "concept")),
    }
