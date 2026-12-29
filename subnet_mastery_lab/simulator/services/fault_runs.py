"""Troubleshooting attempts: starting, checking, hints and the record of performance."""

import random

from django.db import transaction
from django.utils import timezone

from learning.services import spaced_repetition as spacing

from ..models import NetworkTopology, TroubleshootingAttempt
from . import faults, grading, store, topology

MAX_SECONDS = 7200      # longer than this is a break, not working time


def built(attempt):
    return faults.generate(attempt.level, attempt.seed)


@transaction.atomic
def start(learner, level, seed=None):
    """Resume the open exercise at this level, otherwise generate a new one."""
    existing = learner.troubleshooting.filter(level=level, solved_at=None, gave_up=False).first()
    if existing:
        return existing
    seed = seed if seed is not None else random.randrange(1, 1_000_000)
    scenario = faults.generate(level, seed)
    row = store.create(learner, f"{scenario['title']} #{seed}", scenario["start"], "Troubleshooting",
                       NetworkTopology.Kind.LAB)
    return TroubleshootingAttempt.objects.create(
        learner=learner, topology=row, level=level, seed=seed, faults=[f["code"] for f in scenario["faults"]])


@transaction.atomic
def verify(attempt, document):
    attempt = TroubleshootingAttempt.objects.select_for_update().get(pk=attempt.pk)
    mark = topology.fingerprint(document, [])
    if mark == attempt.last_fingerprint:
        return False
    scenario = built(attempt)
    report = grading.grade(document, scenario["objectives"])
    attempt.results, attempt.last_fingerprint = report["objectives"], mark
    if attempt.open:
        attempt.checks += 1
        if report["passed"]:
            attempt.solved_at = timezone.now()
        else:
            attempt.failed_checks += 1
        if attempt.checks == 1:
            for code in {f["topic"] for f in scenario["faults"]} | {"net18"}:
                spacing.ensure(attempt.learner, code, timezone.now())
    attempt.save()
    return True


@transaction.atomic
def hint(attempt):
    attempt = TroubleshootingAttempt.objects.select_for_update().get(pk=attempt.pk)
    if attempt.open and attempt.hints_used < len(built(attempt)["hints"]):
        attempt.hints_used += 1
        attempt.save(update_fields=["hints_used"])


def reveal(attempt):
    """Give up and see what was wrong. It is recorded as unsolved."""
    if attempt.open:
        attempt.gave_up = True
        attempt.save(update_fields=["gave_up"])


@transaction.atomic
def reset(attempt):
    store.save(attempt.topology, built(attempt)["start"])
    attempt.topology.runs.all().delete()
    NetworkTopology.objects.filter(pk=attempt.topology_id).update(runtime={})


def state(attempt):
    """What the workspace may show: never the faults while the exercise is open."""
    scenario = built(attempt)
    solved = bool(attempt.solved_at)
    independent = solved and not attempt.hints_used and not attempt.failed_checks
    return {
        "attempt": attempt.pk, "slug": "troubleshoot", "title": scenario["title"], "mode": "troubleshooting",
        "difficulty": faults.LEVELS[attempt.level][0], "addressing": scenario["addressing"],
        "objectives_learning": ["Isolate faults methodically", "Verify the whole network after each fix"],
        "brief": scenario["brief"], "steps": [],
        "hints": scenario["hints"][:attempt.hints_used], "hint_total": len(scenario["hints"]),
        "tasks": [o["text"] for o in scenario["objectives"]], "questions": [], "answers": {},
        "results": attempt.results or None, "passed": solved,
        "success": "independent" if independent else "assisted" if solved else "",
        "checks": attempt.checks, "explanation": "", "can_reveal": attempt.open,
        "worked": [] if attempt.open else [f["what"] for f in scenario["faults"]],
        "again": {"url": "/simulator/troubleshoot/start/", "name": "level", "value": attempt.level},
    }


def summary(learner):
    """Accuracy, attempts and completion time, per level and overall."""
    attempts = list(learner.troubleshooting.all())
    rows = []
    for level, (title, *_) in faults.LEVELS.items():
        mine = [a for a in attempts if a.level == level]
        solved = [a for a in mine if a.solved_at]
        finished = [a for a in mine if not a.open]
        times = [min(a.seconds, MAX_SECONDS) for a in solved]
        rows.append({
            "level": level, "title": title, "attempts": len(mine), "solved": len(solved),
            "accuracy": round(100 * len(solved) / len(finished)) if finished else None,
            "checks": sum(a.checks for a in mine), "hints": sum(a.hints_used for a in mine),
            "average_seconds": round(sum(times) / len(times)) if times else None,
            "open": next((a for a in mine if a.open), None),
        })
    finished = [a for a in attempts if not a.open]
    return {"rows": rows, "attempts": len(attempts), "solved": sum(bool(a.solved_at) for a in attempts),
            "accuracy": round(100 * sum(bool(a.solved_at) for a in finished) / len(finished)) if finished else None}
