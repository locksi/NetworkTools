"""Platform pages: learning tracks, the subnetting hub and progress."""

from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .models import LearnerProfile
from .services import academy, modules, progress_tracker as tracker


@require_POST
def set_track(request):
    learner = LearnerProfile.local()
    track = request.POST.get("track")
    if track in LearnerProfile.Track.values:
        learner.track = track
        learner.save(update_fields=["track"])
        messages.info(request, f"Learning track set to {learner.get_track_display()}.")
    target = request.POST.get("next")
    return redirect(target if target in ("academy", "settings") else "dashboard")


@require_POST
def set_goal(request):
    learner = LearnerProfile.local()
    value = request.POST.get("goal", "")
    if value in {str(n) for n in range(1, 8)}:
        learner.weekly_goal = int(value)
        learner.save(update_fields=["weekly_goal"])
        messages.info(request, f"Weekly goal set to {value} study days.")
    return redirect("settings")


@never_cache
def academy_page(request):
    learner = LearnerProfile.local()
    return render(request, "learning/academy.html", {
        "learner": learner, "tracks": LearnerProfile.Track.choices, "areas": academy.areas(learner.track),
        "next_lab": academy.next_lab(learner), "modules": modules.rows(learner),
    })


def subnet_hub(request):
    return render(request, "learning/subnet_hub.html")


@never_cache
def progress(request):
    learner = LearnerProfile.local()
    context = tracker.dashboard(learner)
    context["labs"] = academy.lab_record(learner)
    context["pings"] = sum(t.runs.count() for t in learner.topologies.all())
    return render(request, "learning/progress.html", context)
