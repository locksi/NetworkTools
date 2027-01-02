"""Figures for the dashboard and analytics pages, all counted from stored records."""

from datetime import timedelta

from django.utils import timezone

from simulator.models import NetworkLabSubmission
from simulator.services import labs
from simulator.services.switch_labs import SWITCH_LABS

from ..models import QuestionAttempt

DAYS = 28


def activity(learner, days=DAYS, now=None):
    """One row per calendar day (in the learner's time zone), oldest first."""
    today = timezone.localdate(now)
    first = today - timedelta(days=days - 1)
    rows = {first + timedelta(days=n): {"date": first + timedelta(days=n), "questions": 0, "correct": 0, "checks": 0}
            for n in range(days)}
    answers = (QuestionAttempt.objects.filter(session__learner=learner, is_correct__isnull=False,
                                              answered_at__date__gte=first)
               .values_list("answered_at", "is_correct"))
    for when, correct in answers:
        row = rows.get(timezone.localdate(when))
        if row:
            row["questions"] += 1
            row["correct"] += bool(correct)
    checks = (NetworkLabSubmission.objects.filter(attempt__learner=learner, created_at__date__gte=first)
              .values_list("created_at", flat=True))
    for when in checks:
        row = rows.get(timezone.localdate(when))
        if row:
            row["checks"] += 1
    peak = max((r["questions"] + r["checks"] for r in rows.values()), default=0)
    for row in rows.values():
        row["total"] = row["questions"] + row["checks"]
        row["height"] = round(100 * row["total"] / peak) if peak else 0
        row["accuracy"] = round(100 * row["correct"] / row["questions"]) if row["questions"] else None
    return list(rows.values())


def week(rows):
    last = rows[-7:]
    return {"days": sum(r["total"] > 0 for r in last), "questions": sum(r["questions"] for r in last),
            "checks": sum(r["checks"] for r in last), "rows": last}


def accuracy_trend(rows, width=560, height=140, pad=8):
    """Points of a line over the days that have answers; None until there are two such days."""
    step = (width - 2 * pad) / max(len(rows) - 1, 1)
    points = [{"x": round(pad + n * step, 1), "y": round(pad + (100 - r["accuracy"]) / 100 * (height - 2 * pad), 1),
               "date": r["date"], "value": r["accuracy"], "answers": r["questions"]}
              for n, r in enumerate(rows) if r["accuracy"] is not None]
    if not points:
        return None
    return {"width": width, "height": height, "pad": pad, "points": points,
            "line": " ".join(f"{p['x']},{p['y']}" for p in points) if len(points) > 1 else "",
            "grid": [{"value": v, "y": round(pad + (100 - v) / 100 * (height - 2 * pad), 1)} for v in (0, 50, 100)]}


def lab_completion(learner):
    passed = set(learner.lab_attempts.exclude(completed_at=None).values_list("slug", flat=True))
    groups = {}
    for slug, lab in {**labs.LABS, **SWITCH_LABS}.items():     # command-line versions repeat these
        name = "Foundation labs" if slug in labs.LABS else f"Switching: {lab.difficulty.lower()}"
        row = groups.setdefault(name, {"name": name, "passed": 0, "total": 0})
        row["total"] += 1
        row["passed"] += slug in passed
    for row in groups.values():
        row["percent"] = round(100 * row["passed"] / row["total"])
    return list(groups.values())


def troubleshooting_pick(summary):
    """The exercise worth doing next: an unfinished one, else the first level never solved, else the weakest."""
    rows = summary["rows"]
    for row in rows:
        if row["open"]:
            return {**row, "why": "You have this exercise open."}
    for row in rows:
        if not row["solved"]:
            return {**row, "why": "You have not solved one at this level yet."}
    weakest = min(rows, key=lambda r: r["accuracy"] if r["accuracy"] is not None else 100)
    return {**weakest, "why": "Your lowest success rate."}
