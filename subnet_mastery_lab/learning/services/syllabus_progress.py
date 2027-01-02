"""One learner's way through the syllabus, read from the records the application already keeps."""

from django.urls import reverse

from .. import syllabus as s
from ..curriculum import BY_SLUG
from ..networking import MODULES
from . import academy

DONE, STARTED, TODO = "Completed", "In progress", "Not started"


def _items(topic, lessons, modules, labs, tries):
    """The lessons, modules and labs of a topic, each with this learner's state."""
    for code in topic.modules:
        row = modules.get(code)
        yield {"kind": "Module", "title": MODULES[code]["title"], "url": reverse("module", args=[code]),
               "state": DONE if row and row.completed_at else STARTED if row else TODO}
    for slug in topic.lessons:
        row = lessons.get(slug)
        yield {"kind": "Lesson", "title": BY_SLUG[slug].title, "url": reverse("lesson", args=[slug]),
               "state": DONE if row and row.completed_at else STARTED if row else TODO}
    for slug in topic.labs:
        yield {"kind": "Lab", "title": academy.ALL_LABS[slug].title, "url": reverse("labs"),
               "state": DONE if slug in labs else STARTED if slug in tries else TODO}


def resume(learner):
    """The unfinished lesson, module or lab touched last, or None."""
    found = []
    row = learner.lessons.filter(completed_at=None, slug__in=BY_SLUG).order_by("-updated_at").first()
    if row:
        found.append((row.updated_at, BY_SLUG[row.slug].title, reverse("lesson", args=[row.slug])))
    row = learner.modules.filter(completed_at=None, code__in=MODULES).order_by("-opened_at").first()
    if row:
        found.append((row.opened_at, MODULES[row.code]["title"], reverse("module", args=[row.code])))
    row = learner.lab_attempts.filter(completed_at=None, ended_at=None,
                                      slug__in=academy.ALL_LABS).order_by("-started_at").first()
    if row:
        found.append((row.started_at, f"Lab: {academy.ALL_LABS[row.slug].title}",
                      reverse("workspace", args=[row.topology_id])))
    if not found:
        return None
    _, title, url = max(found)
    return {"title": title, "url": url}


def view(learner, query="", phase="", status=""):
    lessons = {r.slug: r for r in learner.lessons.all()}
    modules = {r.code: r for r in learner.modules.all()}
    attempts = list(learner.lab_attempts.values_list("slug", "completed_at"))
    tries, passed = {a for a, _ in attempts}, {a for a, done in attempts if done}
    words = query.lower().split()
    phases, numbered, next_up = [], {}, None
    for number, (title, summary, topics) in enumerate(s.PHASES, 1):
        rows, done, countable = [], 0, 0
        for position, topic in enumerate(topics, 1):
            numbered[topic.key] = f"{number}.{position}"
            items = list(_items(topic, lessons, modules, passed, tries))
            state = None
            if topic.status != s.PLANNED and items:     # planned topics never count
                states = {i["state"] for i in items}
                state = DONE if states == {DONE} else TODO if states == {TODO} else STARTED
                countable += 1
                done += state == DONE
                if state != DONE and next_up is None and topic.status == s.AVAILABLE:
                    next_up = {"number": numbered[topic.key], "title": topic.title, "key": topic.key,
                               "url": items and next(i["url"] for i in items if i["state"] != DONE)}
            rows.append({"topic": topic, "number": numbered[topic.key], "label": s.STATUS_LABELS[topic.status],
                         "items": items, "state": state,
                         "links": [{"title": t, "url": reverse(name)} for t, name in topic.links],
                         "needs": [{"key": k, "title": s.TOPICS[k].title} for k in topic.needs]})
        shown = [r for r in rows
                 if (not status or r["topic"].status == status)
                 and all(w in f"{title} {r['topic'].title} {r['topic'].understand}".lower() for w in words)]
        if shown and phase in ("", str(number)):
            phases.append({"number": number, "title": title, "summary": summary, "topics": shown,
                           "done": done, "countable": countable})
    return {"phases": phases, "next_up": next_up, "resume": resume(learner),
            "started": bool(lessons or modules or attempts),
            "choices": [(str(n), t) for n, (t, _, _) in enumerate(s.PHASES, 1)],
            "statuses": s.STATUS_LABELS.items()}
