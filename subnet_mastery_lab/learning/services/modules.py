"""Module status, the predict-then-simulate step and module assessments."""

import random

from django.db import transaction
from django.utils import timezone

from simulator.services import scenes, simulation
from simulator.services.network import Network

from .. import learning_config as config
from ..models import ModuleProgress, PracticeSession, QuestionAttempt
from ..networking import MODULES
from . import kinds
from . import progress_tracker as tracker
from . import retention_tracker as retention

COMPLETED, AVAILABLE, LOCKED = "completed", "available", "locked"


def rows(learner, attempts=None):
    """Every module with its status and the topic statistics behind it."""
    if attempts is None:
        attempts = tracker.answered_attempts(learner)
    stats = {r["slug"]: r for r in tracker.topic_progress(learner, attempts, kinds.NETWORK_TOPICS)}
    progress = {p.code: p for p in learner.modules.all()}
    done = {code for code in MODULES
            if (code in progress and progress[code].completed_at) or stats[code]["status"] == retention.MASTERED}
    out = []
    for code, module in MODULES.items():
        missing = [MODULES[c]["title"] for c in module["requires_codes"] if c not in done]
        status = COMPLETED if code in done else LOCKED if missing else AVAILABLE
        out.append({"code": code, "number": module["number"], "title": module["title"], "status": status,
                    "needs": missing, "progress": progress.get(code), "stats": stats[code]})
    return out


def next_module(learner, module_rows=None):
    module_rows = module_rows or rows(learner)
    return next((r for r in module_rows if r["status"] == AVAILABLE), None)


def opened(learner, code):
    return ModuleProgress.objects.get_or_create(learner=learner, code=code)[0]


# --- observe and predict --------------------------------------------------------

def scenario(code):
    """The prediction posed for a module's example network, answered by the simulator."""
    name, caption = MODULES[code]["scene"], MODULES[code]["caption"]
    document = scenes.SCENES[name]()
    net = Network(document)
    hosts = [d for d in document["devices"] if net.kind(d["id"]).is_host]
    source = hosts[0]
    return {"document": document, "caption": caption, "source": source,
            "options": [(d["id"], d["name"]) for d in hosts[1:]]}


def predict(learner, code, chosen):
    """Which hosts receive the source's broadcast? Returns the truth and why."""
    data = scenario(code)
    document, source = data["document"], data["source"]
    net = Network(document)
    reached, _, blocked, _ = net.reach(source["id"], "Eth0")
    receivers = {d for d, _ in reached}
    right = {value for value, _ in data["options"] if value in receivers}
    row = opened(learner, code)
    row.predictions += 1
    row.predictions_right += set(chosen) == right
    row.save(update_fields=["predictions", "predictions_right"])
    names = {d["id"]: d["name"] for d in document["devices"]}
    target = next((d for d in document["devices"] if d["id"] == (sorted(right) or [data["options"][0][0]])[0]))
    result, _ = simulation.ping(document, None, source["id"], target["interfaces"][0]["ip"])
    return {
        "correct": set(chosen) == right,
        "receivers": [names[d] for d in sorted(right)],
        "router_hears": [f"{names[d]} {port}" for d, port in sorted(reached) if net.kind(d).routes],
        "blocked": list(dict.fromkeys(blocked))[:4],
        "target": names[target["id"]],
        "ping_ok": result["success"],
        "events": [e["text"] for e in result["events"]][:40],
    }


# --- assessment -----------------------------------------------------------------

def current_assessment(learner, code):
    return learner.sessions.filter(mode=PracticeSession.Mode.ASSESS, completed_at=None,
                                   attempts__qtype=code).first()


@transaction.atomic
def start_assessment(learner, code, seed=None):
    """A short set of different questions, least recently seen first. No help, no retries."""
    session = current_assessment(learner, code)
    if session:
        return session
    rng = random.Random(seed) if seed is not None else random.SystemRandom()
    history = list(QuestionAttempt.objects.filter(session__learner=learner, qtype=code)
                   .order_by("-pk").values_list("params", "is_correct"))
    seen = [p.get("q") for p, _ in history]
    last = {}
    for params, correct in history:          # newest first, so the first one wins
        last.setdefault(params.get("q"), correct)
    keys = list(MODULES[code]["bank"])
    rng.shuffle(keys)
    # Missed last time, then never asked, then answered correctly the longest ago.
    keys.sort(key=lambda k: (0, 0) if last.get(k) is False else (2, -seen.index(k)) if k in seen else (1, 0))
    session = PracticeSession.objects.create(learner=learner, mode=PracticeSession.Mode.ASSESS)
    for position, key in enumerate(keys[:config.MODULE_QUESTIONS], start=1):
        draft = kinds.Draft(code, "0.0.0.0", 0, {"q": key})
        tracker._add_attempt(session, draft, position, "beginner", "assess")
    return session


def score(session):
    """Percentage once every question is closed, else None. Records the best result."""
    attempts = list(session.attempts.all())
    # An assessment ended early has too few answers to count either way.
    if len(attempts) < config.MODULE_QUESTIONS or any(a.is_open for a in attempts):
        return None
    percent = round(100 * sum(bool(a.is_correct) for a in attempts) / len(attempts))
    row = opened(session.learner, attempts[0].qtype)
    row.best_score = max(percent, row.best_score or 0)
    if percent >= config.MODULE_PASS and not row.completed_at:
        row.completed_at = timezone.now()
    row.save(update_fields=["best_score", "completed_at"])
    return percent
