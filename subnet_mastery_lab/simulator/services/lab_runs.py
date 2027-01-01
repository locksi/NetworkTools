"""Lab attempts: starting, verifying once per distinct state, and recording help."""

import random

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from learning.networking import MODULES
from learning.services import kinds
from learning.services import spaced_repetition as spacing

from ..models import NetworkLabAttempt, NetworkLabSubmission, NetworkTopology
from . import catalogue, configuration, grading, store, topology
from .devices import DEVICE_TYPES

Mode = NetworkLabAttempt.Mode


def built(attempt):
    return catalogue.ALL_LABS[attempt.slug].build(attempt.seed)


def handed_out(lab, seed):
    """The starting network, with the configuration on each router and switch already saved, so that a
    reload returns to where the exercise began."""
    return configuration.saved_everywhere(lab.build(seed)["start"])


def open_attempt(learner, slug):
    return learner.lab_attempts.filter(slug=slug, completed_at=None).first()


@transaction.atomic
def start(learner, slug, mode, seed=None):
    """Resume an unfinished attempt, otherwise set up a new variant."""
    if existing := open_attempt(learner, slug):
        return existing
    if seed is None:
        used = set(learner.lab_attempts.filter(slug=slug).values_list("seed", flat=True))
        seed = random.randrange(1, 100_000)
        while seed in used:
            seed = random.randrange(1, 100_000)
    lab = catalogue.ALL_LABS[slug]
    row = store.create(learner, lab.title, handed_out(lab, seed), lab.summary, NetworkTopology.Kind.LAB)
    return NetworkLabAttempt.objects.create(
        learner=learner, slug=slug, seed=seed, topology=row,
        mode=mode if mode in Mode.values else Mode.GUIDED)


def successful_runs(row):
    return {(r.source, r.target) for r in row.runs.all() if r.received == r.sent and r.sent}


@transaction.atomic
def verify(attempt, document, answers):
    """Grade the current state. Re-checking the same state records nothing new."""
    attempt = NetworkLabAttempt.objects.select_for_update().get(pk=attempt.pk)
    lab = built(attempt)
    keys = [o["id"] for o in lab["objectives"] if o["type"] == "question"]
    answers = {k: str(answers.get(k, ""))[:20] for k in keys}
    history = successful_runs(attempt.topology)
    mark = topology.fingerprint(document, [answers, sorted(history)])
    previous = attempt.submissions.filter(fingerprint=mark).first()
    if previous:
        return previous, False
    report = grading.grade(document, lab["objectives"], answers, history)
    first = not attempt.submissions.exists()
    submission = NetworkLabSubmission.objects.create(
        attempt=attempt, fingerprint=mark, passed=report["passed"],
        results={"objectives": report["objectives"], "answers": answers})
    if first:
        # A concept met here comes up for review later. This credits no success.
        for topic in catalogue.ALL_LABS[attempt.slug].topics:
            spacing.ensure(attempt.learner, topic, timezone.now())
    if report["passed"] and not attempt.completed_at:
        unaided = first and not attempt.hints_used and not attempt.solution_viewed and not attempt.live_checked
        attempt.success = attempt.INDEPENDENT_SUCCESS if unaided else attempt.ASSISTED_SUCCESS
        attempt.completed_at = timezone.now()
        attempt.save(update_fields=["success", "completed_at"])
    return submission, True


@transaction.atomic
def hint(attempt):
    total = len(built(attempt)["hints"])
    attempt = NetworkLabAttempt.objects.select_for_update().get(pk=attempt.pk)
    if attempt.hints_used < total:
        attempt.hints_used += 1
        attempt.save(update_fields=["hints_used"])


def reveal(attempt):
    """Show the worked explanation before passing. Guided labs only."""
    if attempt.mode == Mode.GUIDED and not attempt.completed_at:
        attempt.solution_viewed = True
        attempt.save(update_fields=["solution_viewed"])


def explain(attempt, text):
    text = str(text).strip()[:4000]
    if len(text) < 20:
        return False
    attempt.explanation = text
    attempt.save(update_fields=["explanation"])
    return True


@transaction.atomic
def reset(attempt):
    store.save(attempt.topology, handed_out(catalogue.ALL_LABS[attempt.slug], attempt.seed))
    attempt.topology.runs.all().delete()
    attempt.topology.cli_sessions.all().delete()
    attempt.topology.archives.all().delete()
    NetworkTopology.objects.filter(pk=attempt.topology_id).update(runtime={})


def preview(attempt, document):
    """The checklist as it stands, for guided practice. Using it counts as help.

    Nothing is recorded as a check, questions are left out and no reasons are given.
    """
    if attempt.mode not in (Mode.GUIDED, Mode.ASSISTED) or attempt.completed_at:
        raise topology.TopologyError("The live checklist is for guided and assisted labs that are not yet passed.")
    if not attempt.live_checked:
        attempt.live_checked = True
        attempt.save(update_fields=["live_checked"])
    objectives = [o for o in built(attempt)["objectives"] if o["type"] != "question"]
    report = grading.grade(document, objectives, {}, successful_runs(attempt.topology))
    return [{"text": r["text"], "passed": r["passed"]} for r in report["objectives"]]


def minutes(content):
    """A planning estimate from the amount of work, not a measurement."""
    return 5 * round((4 + 2 * len(content["objectives"])) / 5)


def summary(attempt):
    """What happened in a passed attempt, from its stored submissions."""
    submissions = list(attempt.submissions.all())
    failed = [s for s in submissions if not s.passed]
    missed = list(dict.fromkeys(r["text"] for s in failed for r in s.results["objectives"] if not r["passed"]))
    order = list(catalogue.ALL_LABS)
    at = order.index(attempt.slug)
    passed = set(attempt.learner.lab_attempts.exclude(completed_at=None).values_list("slug", flat=True))
    following = next((s for s in order[at + 1:] + order[:at] if s not in passed), None)
    helped = failed or attempt.hints_used or attempt.solution_viewed or attempt.live_checked
    revision = [{"title": m["title"], "url": reverse("module", args=[code])}
                for code, m in MODULES.items() if attempt.slug in m["labs"]] if helped else []
    if helped and not revision:   # labs no module lists point at the topics they rest on
        revision = [{"title": kinds.ALL_TOPICS[t], "url": reverse("module", args=[t]) if t in MODULES
                     else reverse("knowledge_map")} for t in catalogue.ALL_LABS[attempt.slug].topics]
    return {
        "achieved": sum(r["passed"] for r in submissions[-1].results["objectives"]) if submissions else 0,
        "incorrect": len(failed), "missed": missed, "hints": attempt.hints_used,
        "seconds": int((attempt.completed_at - attempt.started_at).total_seconds()),
        "concepts": list(catalogue.ALL_LABS[attempt.slug].objectives), "revision": revision,
        "next": {"slug": following, "title": catalogue.ALL_LABS[following].title} if following else None,
        "solution_viewed": attempt.solution_viewed, "live": attempt.live_checked,
    }


def state(attempt):
    """What the workspace may show. Answers and unreleased explanations are left out."""
    lab, content = catalogue.ALL_LABS[attempt.slug], built(attempt)
    guided = attempt.mode == Mode.GUIDED
    latest = attempt.submissions.last()
    released = attempt.solution_viewed or (attempt.completed_at and attempt.explanation)
    return {
        "attempt": attempt.pk, "slug": attempt.slug, "title": lab.title, "mode": attempt.mode,
        "objectives_learning": list(lab.objectives), "brief": content["brief"],
        "steps": content["steps"] if guided else [],
        "difficulty": getattr(lab, "difficulty", ""), "addressing": content.get("addressing", []),
        "hints": content["hints"][:attempt.hints_used], "hint_total": len(content["hints"]),
        "tasks": [o["text"] for o in content["objectives"] if o["type"] != "question"],
        "questions": [{"id": o["id"], "text": o["text"], "choices": _shuffled(o, attempt.seed)}
                      for o in content["objectives"] if o["type"] == "question"],
        "results": latest.results["objectives"] if latest else None,
        "answers": latest.results["answers"] if latest else {},
        "passed": bool(attempt.completed_at), "success": attempt.success,
        "checks": attempt.submissions.count(),
        "explanation": attempt.explanation,
        "minutes": minutes(content),
        "devices": [{"name": d["name"], "type": DEVICE_TYPES[d["type"]].label} for d in content["start"]["devices"]],
        "cables": len(content["start"]["links"]),
        "live_allowed": attempt.mode in (Mode.GUIDED, Mode.ASSISTED) and not attempt.completed_at,
        "live_used": attempt.live_checked,
        "summary": summary(attempt) if attempt.completed_at else None,
        "can_reveal": guided and not attempt.completed_at and not attempt.solution_viewed,
        "worked": content["explanation"] if released else [],
    }


def _shuffled(objective, seed):
    choices = list(objective["choices"])
    random.Random(f"{seed}{objective['id']}").shuffle(choices)
    return choices
