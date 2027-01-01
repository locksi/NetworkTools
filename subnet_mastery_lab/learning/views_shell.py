"""Pages that belong to the application shell: search, assessments, settings, help and performance."""

from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache

from simulator.models import NetworkTopology
from simulator.services.catalogue import ALL_LABS

from .curriculum import BY_SLUG
from .models import LearnerProfile, PracticeSession
from .navigation import GROUPS
from .networking import MODULES
from .services import adaptive_engine as adaptive
from .services import challenges, lessons, mastery_map, modules
from .services import progress_tracker as tracker

MAX_RESULTS = 12
SUBNET_PAGES = (("Start Learning", "start"), ("Curriculum", "curriculum"), ("Practice Subnetting", "practice"),
                ("Binary Training", "binary"), ("Puzzles", "puzzles"), ("Visual Subnet Lab", "explorer"),
                ("Design Lab", "design"), ("Explain It", "explain"), ("Active Recall", "recall"))


def _entries(learner):
    """(kind, title, extra text, url) for everything that can be found. Titles and summaries only."""
    for group, items in GROUPS:
        for _, label, name, _, _ in items:
            yield "Pages", label, group, reverse(name)
    for label, name in SUBNET_PAGES:
        yield "Pages", label, "Subnet Mastery", reverse(name)
    for code, module in MODULES.items():
        yield "Modules", module["title"], " ".join(module["objectives"]), reverse("module", args=[code])
    for slug, lesson in BY_SLUG.items():
        yield "Subnetting lessons", lesson.title, "", reverse("lesson", args=[slug])
    for slug, lab in ALL_LABS.items():
        yield "Labs", lab.title, lab.summary, reverse("labs") + f"#lab-{slug}"
    for row in learner.topologies.filter(kind=NetworkTopology.Kind.FREE):
        yield "Saved networks", row.name, row.description, reverse("workspace", args=[row.pk])


@never_cache
def search(request):
    query = request.GET.get("q", "").strip()[:80]
    words = query.lower().split()
    groups = {}
    if words:
        for kind, title, extra, url in _entries(LearnerProfile.local()):
            haystack = f"{title} {extra}".lower()
            if all(word in haystack for word in words):
                # A match in the title outranks one found only in the description.
                rank = 0 if all(word in title.lower() for word in words) else 1
                groups.setdefault(kind, []).append((rank, title, url))
    found = [(kind, [{"title": t, "url": u} for _, t, u in sorted(rows, key=lambda r: r[0])[:MAX_RESULTS]])
             for kind, rows in groups.items()]
    return render(request, "learning/search.html", {"search_query": query, "groups": found})


@never_cache
def assessments(request):
    learner = LearnerProfile.local()
    open_codes = set(learner.sessions.filter(mode=PracticeSession.Mode.ASSESS, completed_at=None)
                     .values_list("attempts__qtype", flat=True))
    rows = [{**row, "resume": row["code"] in open_codes} for row in modules.rows(learner)]
    return render(request, "learning/assessments.html",
                  {"rows": rows, "diagnostic": learner.diagnostics.exclude(completed_at=None).first()
                   if hasattr(learner, "diagnostics") else None})


@never_cache
def performance(request):
    learner = LearnerProfile.local()
    context = tracker.dashboard(learner)
    context["curriculum"] = lessons.overview(learner)
    context["network"] = mastery_map.overview(learner)
    context["advanced"] = {
        "topics": [t for t in context["topics"] if t["slug"] in adaptive.ADVANCED_TOPICS],
        "module": next(m for m in context["curriculum"]["modules"] if m["number"] == 6),
        "designs": learner.designs.count(),
        "valid_designs": learner.designs.filter(valid=True).count(),
    }
    context["challenge_results"] = challenges.results(learner, limit=4)
    return render(request, "learning/performance.html", context)


def settings_page(request):
    learner = LearnerProfile.local()
    return render(request, "learning/settings.html",
                  {"learner": learner, "tracks": LearnerProfile.Track.choices, "goals": range(1, 8)})


def help_page(request):
    return render(request, "learning/help.html")
