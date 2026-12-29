"""Registry of every question type."""

import random

from .. import question_generator as generator
from ...networking import TOPICS as NETWORK_TOPICS
from . import binary, puzzles, routing, subnets, switching, troubleshoot, vlsm
from .core import CoreKind

REGISTRY = {kind.code: kind for kind in (
    *(CoreKind(code) for code in generator.QTYPES), *binary.KINDS, *subnets.KINDS, *puzzles.KINDS,
    *vlsm.KINDS, *routing.KINDS, *troubleshoot.KINDS, *switching.KINDS,
)}

# generator.TOPICS stays the five diagnostic topics; these are practised but not diagnosed.
EXTRA_TOPICS = {
    "binary": "Binary and IPv4 basics",
    "boundaries": "Boundaries and membership",
    "mixed": "Multi-step puzzles",
    "vlsm": "VLSM and network design",
    "summary": "Route summarisation",
    "trouble": "Network troubleshooting",
}
SUBNET_TOPICS = {**generator.TOPICS, **EXTRA_TOPICS}
ALL_TOPICS = {**SUBNET_TOPICS, **NETWORK_TOPICS}


def get(code):
    return REGISTRY[code]


class Draft:
    """An unsaved question, used for generation and worked examples."""

    def __init__(self, qtype, ip, prefix, params=None, hosts_needed=None):
        self.qtype, self.ip, self.prefix = qtype, ip, prefix
        self.params, self.hosts_needed = params or {}, hosts_needed


def new_question(code, difficulty, rng=None, avoid=()):
    if code not in REGISTRY:
        raise ValueError(f"Unknown question type: {code}")
    if difficulty not in generator.DIFFICULTIES:
        raise ValueError(f"Unknown difficulty: {difficulty}")
    rng = rng or random.SystemRandom()
    kind, avoid = get(code), set(avoid)
    for _ in range(60):
        draft = Draft(code, **kind.generate(difficulty, rng))
        if kind.key(draft) not in avoid:
            break
    return draft
