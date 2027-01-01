"""Pages and JSON endpoints for the simulator. All networking decisions are made
in ``services``; the browser only draws and collects input."""

import json
from functools import wraps

from django.contrib import messages
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST

from learning.models import LearnerProfile
from learning.services import progress_tracker as tracker
from learning.views_learning import locked_page

from .models import NetworkTopology, SimulationRun
from .services import catalogue, fault_runs, faults, lab_runs, labs, runtime, simulation, store, topology
from .services.devices import DEVICE_TYPES

MAX_SAVED = 100
MAX_BODY = 700_000     # 40 devices with 24 configured ports each fit comfortably
KEEP_RUNS = 50


def _learner():
    return LearnerProfile.local()


def _row(pk):
    return get_object_or_404(NetworkTopology, pk=pk, learner=_learner())


def _unlocked(view):
    """The simulator shows subnet calculations, so it is closed during assessments."""

    @wraps(view)
    def inner(request, *args, **kwargs):
        lock = tracker.explorer_lock(_learner())
        if lock:
            return locked_page(request, lock)
        return view(request, *args, **kwargs)

    return inner


def _name(request, fallback="Untitled network"):
    return request.POST.get("name", "").strip()[:80] or fallback


# --- pages ----------------------------------------------------------------------

@never_cache
def index(request):
    learner = _learner()
    saved = learner.topologies.filter(kind=NetworkTopology.Kind.FREE)
    if request.method == "POST":
        if saved.count() >= MAX_SAVED:
            messages.info(request, f"You have {MAX_SAVED} saved topologies. Delete one first.")
            return redirect("simulator")
        row = store.create(learner, _name(request), description=request.POST.get("description", "").strip())
        return redirect("workspace", pk=row.pk)
    return render(request, "simulator/index.html",
                  {"topologies": saved.annotate(device_count=Count("devices"))})


@require_POST
def manage(request, pk):
    row = _row(pk)
    action = request.POST.get("action")
    if row.kind != NetworkTopology.Kind.FREE:
        return redirect("labs")
    if action == "rename":
        row.name = _name(request, row.name)
        row.description = request.POST.get("description", "").strip()[:300]
        row.save(update_fields=["name", "description", "updated_at"])
    elif action == "duplicate":
        store.create(row.learner, f"{row.name} (copy)", store.load(row), row.description)
    elif action == "delete":
        if request.POST.get("confirm") != "yes":
            return render(request, "simulator/confirm_delete.html", {"topology": row})
        row.delete()
        messages.info(request, "Topology deleted.")
    return redirect("simulator")


@never_cache
@ensure_csrf_cookie
@_unlocked
def workspace(request, pk):
    row = _row(pk)
    tracker.mark_open_practice_assisted(row.learner)
    attempt = getattr(row, "lab_attempt", None)
    config = {
        "revision": row.revision, "name": row.name, "document": store.load(row),
        "types": [{"code": t.code, "label": t.label, "category": t.category, "prefix": t.prefix,
                   "bridges": t.bridges, "routes": t.routes, "ports": list(t.ports)}
                  for t in DEVICE_TYPES.values()],
        "lab": _panel(row),
        "urls": {name: reverse(f"sim_{name}", args=[row.pk])
                 for name in ("analyse", "save", "saveas", "ping", "reset", "tick", "stp", "lab")},
    }
    return render(request, "simulator/workspace.html",
                  {"topology": row, "attempt": attempt, "panel": config["lab"], "config": config,
                   "device_types": DEVICE_TYPES.values(),
                   "nav_key": "troubleshoot" if getattr(row, "fault_attempt", None) else
                              "labs" if attempt else "simulator"})


def _panel(row):
    """What the exercise panel shows, for a lab or a troubleshooting workspace."""
    fault = getattr(row, "fault_attempt", None)
    if fault:
        return fault_runs.state(fault)
    attempt = getattr(row, "lab_attempt", None)
    return lab_runs.state(attempt) if attempt else None


# --- JSON endpoints -------------------------------------------------------------

def _api(view):
    @require_POST
    @wraps(view)
    def inner(request, pk):
        row = _row(pk)
        if tracker.explorer_lock(row.learner):
            return JsonResponse({"error": "The simulator is locked while an assessment is unfinished."},
                                status=423)
        if len(request.body) > MAX_BODY:
            return JsonResponse({"error": "That request is too large."}, status=413)
        try:
            body = json.loads(request.body)
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return JsonResponse({"error": "Malformed request."}, status=400)
        try:
            return JsonResponse(view(row, body))
        except topology.TopologyError as problem:
            return JsonResponse({"error": str(problem)}, status=400)
        except store.Conflict:
            return JsonResponse({"error": "This topology was saved in another window. Reload the page "
                                          "before saving again."}, status=409)

    return inner


def _document(body):
    return topology.normalise(body.get("document"))


def _exercise(row):
    """True where finding the fault is the task, so automated diagnosis is withheld."""
    fault = getattr(row, "fault_attempt", None)
    if fault:
        return fault.open
    attempt = getattr(row, "lab_attempt", None)
    return bool(attempt and attempt.mode == "independent" and not attempt.completed_at)


def _state(row, document, runtime_state):
    state = simulation.analyse(document, runtime_state)
    # Keep spanning tree timers between requests.
    if "stp" in state["runtime"]:
        NetworkTopology.objects.filter(pk=row.pk).update(runtime=state["runtime"])
        row.runtime = state["runtime"]
    state.pop("runtime")
    if _exercise(row):
        state["diagnostics"] = None
    return state


@_api
def analyse(row, body):
    document = _document(body)
    return {"document": document, "state": _state(row, document, row.runtime)}


@_api
def save(row, body):
    revision = body.get("revision")
    document = store.save(row, body.get("document"), revision if isinstance(revision, int) else -1)
    return {"revision": row.revision, "document": document}


@_api
def saveas(row, body):
    learner = row.learner
    if learner.topologies.filter(kind=NetworkTopology.Kind.FREE).count() >= MAX_SAVED:
        raise topology.TopologyError("Too many saved topologies. Delete one first.")
    name = str(body.get("name", "")).strip() or f"{row.name} (copy)"
    copy = store.create(learner, name, _document(body))
    return {"url": reverse("workspace", args=[copy.pk])}


@_api
def ping(row, body):
    document = _document(body)
    source, destination = str(body.get("source", "")), str(body.get("destination", ""))
    result, state = simulation.ping(document, row.runtime, source, destination,
                                    body.get("count", 1), str(body.get("iface", "")))
    NetworkTopology.objects.filter(pk=row.pk).update(runtime=state)
    target = next((d["id"] for d in document["devices"] for i in d["interfaces"]
                   if i.get("ip") == destination.strip()), "")
    SimulationRun.objects.create(topology=row, source=source, destination=destination.strip()[:15],
                                 target=target, sent=result["sent"], received=result["received"])
    SimulationRun.objects.filter(pk__in=list(row.runs.values_list("pk", flat=True)[KEEP_RUNS:])).delete()
    result["state"] = _state(row, document, state)
    return result


@_api
def reset(row, body):
    """Forget what has been learned. Configuration and cabling are untouched."""
    document = _document(body)
    device = body.get("device")
    state = {}
    if device and row.runtime:  # clear one device's table only
        state = dict(row.runtime)
        state["mac"].pop(str(device), None)
        state["arp"].pop(str(device), None)
    NetworkTopology.objects.filter(pk=row.pk).update(runtime=state)
    return {"state": _state(row, document, state)}


@_api
def tick(row, body):
    """Let simulated time pass: 1 to 600 seconds, five minutes unless said otherwise."""
    document = _document(body)
    seconds = body.get("seconds", max(runtime.MAC_AGE, runtime.ARP_AGE))
    if not isinstance(seconds, int) or not 1 <= seconds <= 600:
        raise topology.TopologyError("Advance the clock by 1 to 600 seconds.")
    state = runtime.reconcile(row.runtime, simulation.Network(document))
    state["time"] += seconds
    state = runtime.reconcile(state, simulation.Network(document))
    runtime.expire(state)
    NetworkTopology.objects.filter(pk=row.pk).update(runtime=state)
    row.runtime = state
    return {"state": _state(row, document, state)}


@_api
def stp(row, body):
    return {"events": simulation.bpdus(_document(body))}


@_api
def lab(row, body):
    fault = getattr(row, "fault_attempt", None)
    if fault:
        return _fault_action(row, fault, body)
    attempt = getattr(row, "lab_attempt", None)
    if not attempt:
        raise topology.TopologyError("This is not a lab workspace.")
    action = body.get("action")
    reply = {}
    if action == "live":
        reply["live"] = lab_runs.preview(attempt, _document(body))
    elif action == "check":
        revision = body.get("revision")
        document = store.save(row, body.get("document"), revision if isinstance(revision, int) else -1)
        answers = body.get("answers")
        _, fresh = lab_runs.verify(attempt, document, answers if isinstance(answers, dict) else {})
        reply = {"revision": row.revision, "document": document, "repeat": not fresh}
    elif action == "hint":
        lab_runs.hint(attempt)
    elif action == "reveal":
        lab_runs.reveal(attempt)
    elif action == "explain":
        if not lab_runs.explain(attempt, body.get("text", "")):
            raise topology.TopologyError("Write at least a sentence (20 characters).")
    elif action == "reset":
        lab_runs.reset(attempt)
        row.refresh_from_db()
        reply = {"revision": row.revision, "document": store.load(row)}
    else:
        raise topology.TopologyError("Unknown lab action.")
    attempt.refresh_from_db()
    reply["lab"] = lab_runs.state(attempt)
    return reply


def _fault_action(row, attempt, body):
    action, reply = body.get("action"), {}
    if action == "check":
        revision = body.get("revision")
        document = store.save(row, body.get("document"), revision if isinstance(revision, int) else -1)
        fresh = fault_runs.verify(attempt, document)
        reply = {"revision": row.revision, "document": document, "repeat": not fresh}
    elif action == "hint":
        fault_runs.hint(attempt)
    elif action == "reveal":
        fault_runs.reveal(attempt)
    elif action == "reset":
        fault_runs.reset(attempt)
        row.refresh_from_db()
        reply = {"revision": row.revision, "document": store.load(row)}
    else:
        raise topology.TopologyError("Unknown exercise action.")
    attempt.refresh_from_db()
    reply["lab"] = fault_runs.state(attempt)
    return reply


@never_cache
@_unlocked
def troubleshoot(request):
    return render(request, "simulator/troubleshoot.html", {"summary": fault_runs.summary(_learner())})


@require_POST
@_unlocked
def troubleshoot_start(request):
    level = request.POST.get("level")
    if level not in faults.LEVELS:
        return redirect("troubleshoot")
    return redirect("workspace", pk=fault_runs.start(_learner(), level).topology_id)


# --- labs -----------------------------------------------------------------------

@never_cache
@_unlocked
def lab_list(request):
    learner = _learner()
    attempts = list(learner.lab_attempts.all())
    rows = []
    for number, lab_def in enumerate(catalogue.ALL_LABS.values(), start=1):
        mine = [a for a in attempts if a.slug == lab_def.slug]
        rows.append({
            "number": number, "lab": lab_def,
            "open": next((a for a in mine if not a.completed_at), None),
            "independent": sum(a.success == "independent" for a in mine),
            "assisted": sum(a.success == "assisted" for a in mine),
        })
    core = len(labs.LABS)
    return render(request, "simulator/labs.html", {"groups": (
        ("Addressing and routing", rows[:core]), ("Switching, VLANs and Spanning Tree", rows[core:]))})


@require_POST
@_unlocked
def lab_start(request, slug):
    if slug not in catalogue.ALL_LABS:
        return redirect("labs")
    attempt = lab_runs.start(_learner(), slug, request.POST.get("mode", "guided"))
    return redirect("workspace", pk=attempt.topology_id)
