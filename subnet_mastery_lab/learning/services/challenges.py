"""Challenge definitions and results."""

import random

from django.db import transaction

from ..models import ChallengeResult, PracticeSession
from . import progress_tracker as tracker

CHALLENGES = {
    "boundary": {
        "title": "Boundary challenge",
        "description": "Five addresses. Pick the range that is really the subnet containing each one.",
        "questions": lambda rng: ["range_pick"] * 5,
    },
    "binary": {
        "title": "Binary conversion challenge",
        "description": "Five conversions in both directions.",
        "questions": lambda rng: ["dec2bin", "bin2dec", "dec2bin", "bin2dec", rng.choice(("dec2bin", "ip2bin"))],
    },
    "same-network": {
        "title": "Same-network challenge",
        "description": "Five pairs of addresses. Same network or different?",
        "questions": lambda rng: ["same_network"] * 5,
    },
    "table": {
        "title": "Subnet table challenge",
        "description": "Two subnet tables with missing cells. Every cell is graded.",
        "questions": lambda rng: ["table"] * 2,
    },
    "mixed": {
        "title": "Mixed logic challenge",
        "description": "One of each puzzle: find the network, table, same network, arrange, spot the error, boundary.",
        "questions": lambda rng: rng.sample(["network", "table", "same_network", "arrange", "spot", "range_pick"], 6),
    },
    "vlsm": {
        "title": "VLSM planning challenge",
        "description": "Fit the departments, minimise waste, find an overlap, repair a plan, judge capacity.",
        "questions": lambda rng: ["vlsm_plan", "vlsm_min", "vlsm_overlap", "vlsm_repair", "vlsm_fit"],
    },
    "summarise": {
        "title": "Route summarisation challenge",
        "description": "Exact summaries, impossible ones, and overbroad covering routes.",
        "questions": lambda rng: ["sum_exact", "sum_possible", "sum_cover", "sum_exact", "sum_possible"],
    },
    "troubleshoot": {
        "title": "Troubleshooting challenge",
        "description": "Masks, gateways, point-to-point links and telling addressing faults from others.",
        "questions": lambda rng: ["ts_mask", "ts_gateway", "ts_p2p", "ts_cause", "ts_mask"],
    },
}


def current(learner):
    return learner.sessions.filter(mode=PracticeSession.Mode.CHALLENGE, completed_at=None).first()


@transaction.atomic
def start(learner, slug, difficulty):
    """Resume the unfinished challenge, or create a new run."""
    session = current(learner)
    if session:
        return session
    qtypes = CHALLENGES[slug]["questions"](random.SystemRandom())
    session = PracticeSession.objects.create(
        learner=learner, mode=PracticeSession.Mode.CHALLENGE, difficulty=difficulty)
    tracker.add_questions(session, qtypes, difficulty)
    ChallengeResult.objects.create(session=session, slug=slug, difficulty=difficulty, total=len(qtypes))
    return session


@transaction.atomic
def quit_challenge(session):
    """Abandon a run: no score is saved, answered questions stay in the mistake log."""
    ChallengeResult.objects.filter(session=session, completed_at=None).delete()
    tracker.end_recall(session)


def results(learner, limit=None):
    query = ChallengeResult.objects.filter(
        session__learner=learner, completed_at__isnull=False).select_related("session")
    rows = [{"result": r, "title": CHALLENGES[r.slug]["title"]} for r in query[:limit]]
    return rows


def best_scores(learner):
    best = {}
    for row in results(learner):
        r = row["result"]
        key = r.slug
        if key not in best or r.parts_correct / r.parts_total > best[key].parts_correct / best[key].parts_total:
            best[key] = r
    return best
