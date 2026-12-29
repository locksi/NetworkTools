"""Lab attempts: starting, verifying once per distinct state, and recording help."""

import random

from django.db import transaction
from django.utils import timezone

from learning.services import spaced_repetition as spacing

from ..models import NetworkLabAttempt, NetworkLabSubmission, NetworkTopology
from . import catalogue, grading, store, topology

Mode = NetworkLabAttempt.Mode


def built(attempt):
    return catalogue.ALL_LABS[attempt.slug].build(attempt.seed)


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
    row = store.create(learner, lab.title, lab.build(seed)["start"], lab.summary, NetworkTopology.Kind.LAB)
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
        unaided = first and not attempt.hints_used and not attempt.solution_viewed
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
    store.save(attempt.topology, built(attempt)["start"])
    attempt.topology.runs.all().delete()
    NetworkTopology.objects.filter(pk=attempt.topology_id).update(runtime={})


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
        "can_reveal": guided and not attempt.completed_at and not attempt.solution_viewed,
        "worked": content["explanation"] if released else [],
    }


def _shuffled(objective, seed):
    choices = list(objective["choices"])
    random.Random(f"{seed}{objective['id']}").shuffle(choices)
    return choices
