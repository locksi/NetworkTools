"""Randomised question generation.

A question is fully described by (qtype, ip, prefix, hosts_needed). Answers
are never stored or sent to the browser; they are recomputed by the subnet
engine when an answer is checked (see ``answer_validator``).
"""

import random
from dataclasses import dataclass

from . import subnet_engine as engine

BEGINNER, INTERMEDIATE, ADVANCED = "beginner", "intermediate", "advanced"
DIFFICULTIES = (BEGINNER, INTERMEDIATE, ADVANCED)

# qtype -> (topic slug, label)
QTYPES = {
    "network": ("network", "Network address"),
    "broadcast": ("broadcast", "Broadcast address"),
    "hosts": ("hosts", "Usable host count"),
    "mask": ("mask", "CIDR to subnet mask"),
    "prefix": ("mask", "Subnet mask to CIDR"),
    "host_bits": ("cidr", "Host bits"),
    "total": ("cidr", "Total addresses"),
    "block_size": ("cidr", "Block size"),
    "fit_hosts": ("hosts", "Subnet for a host requirement"),
}

TOPICS = {
    "cidr": "CIDR interpretation",
    "mask": "Subnet masks",
    "network": "Network addresses",
    "broadcast": "Broadcast addresses",
    "hosts": "Usable host counts",
}

PREFIXES = {
    BEGINNER: (24, 25, 26),
    INTERMEDIATE: (27, 28, 29, 30),
    ADVANCED: (10, 11, 12, 13, 14, 15, 17, 18, 19, 20, 21, 22, 23),
}

# Questions about prefixes alone have few possible values, so they use wider pools.
PREFIX_ONLY = {
    BEGINNER: (8, 16, 24, 25, 26, 27),
    INTERMEDIATE: (19, 20, 21, 22, 23, 27, 28, 29, 30),
    ADVANCED: (9, 10, 11, 12, 13, 14, 15, 17, 18, 19, 20, 21, 22, 23),
}

DIAGNOSTIC_PLAN = (
    ("host_bits", BEGINNER),
    ("mask", BEGINNER),
    ("network", BEGINNER),
    ("broadcast", BEGINNER),
    ("hosts", BEGINNER),
    ("total", INTERMEDIATE),
    ("prefix", INTERMEDIATE),
    ("network", INTERMEDIATE),
    ("broadcast", INTERMEDIATE),
    ("hosts", INTERMEDIATE),
    ("network", ADVANCED),
    ("broadcast", ADVANCED),
)


@dataclass(frozen=True)
class Question:
    qtype: str
    ip: str
    prefix: int
    difficulty: str
    hosts_needed: int | None = None

    @property
    def topic(self):
        return QTYPES[self.qtype][0]

    @property
    def key(self):
        """What makes two questions feel identical to the learner."""
        if self.qtype in ("network", "broadcast"):
            return (self.qtype, self.ip, self.prefix)
        if self.qtype == "fit_hosts":
            return (self.qtype, self.hosts_needed)
        return (self.qtype, self.prefix)


def _random_ip(rng, difficulty):
    if difficulty == BEGINNER:
        return f"192.168.{rng.randint(0, 255)}.{rng.randint(1, 254)}"
    if difficulty == INTERMEDIATE:
        head = rng.choice(("192.168", f"172.{rng.randint(16, 31)}", f"10.{rng.randint(0, 255)}"))
        return f"{head}.{rng.randint(0, 255)}.{rng.randint(1, 254)}"
    head = rng.choice((f"10.{rng.randint(0, 255)}", f"172.{rng.randint(16, 31)}"))
    return f"{head}.{rng.randint(0, 255)}.{rng.randint(1, 254)}"


def _build(qtype, difficulty, rng):
    if qtype in ("network", "broadcast"):
        prefix = rng.choice(PREFIXES[difficulty])
        # Always show a host address, so the answer is never already on screen.
        while True:
            ip = _random_ip(rng, difficulty)
            if engine.calculate(ip, prefix).role_of(ip) == "usable host address":
                return Question(qtype, ip, prefix, difficulty)

    ip = _random_ip(rng, difficulty)
    if qtype == "fit_hosts":
        low, high = {BEGINNER: (3, 200), INTERMEDIATE: (3, 1000), ADVANCED: (200, 8000)}[difficulty]
        hosts = rng.randint(low, high)
        return Question(qtype, ip, engine.smallest_prefix_for_hosts(hosts), difficulty, hosts)

    pool = PREFIX_ONLY[difficulty]
    if qtype == "block_size":
        pool = tuple(p for p in pool if p % 8)  # whole-octet masks make this trivial
    if qtype == "hosts" and difficulty == ADVANCED:
        pool = pool + (31, 32)
    return Question(qtype, ip, rng.choice(pool), difficulty)


def generate(qtype, difficulty, rng=None, avoid=()):
    """Return a new question, avoiding recently used keys where possible."""
    if qtype not in QTYPES:
        raise ValueError(f"Unknown question type: {qtype}")
    if difficulty not in DIFFICULTIES:
        raise ValueError(f"Unknown difficulty: {difficulty}")
    rng = rng or random.SystemRandom()
    avoid = set(avoid)
    for _ in range(60):
        question = _build(qtype, difficulty, rng)
        if question.key not in avoid:
            break
    return question


def diagnostic_questions(rng=None):
    rng = rng or random.SystemRandom()
    seen, questions = [], []
    for qtype, difficulty in DIAGNOSTIC_PLAN:
        question = generate(qtype, difficulty, rng, avoid=seen)
        seen.append(question.key)
        questions.append(question)
    return questions


def mixed_qtypes(count, rng=None):
    """A shuffled list of question types covering every topic as evenly as possible."""
    rng = rng or random.SystemRandom()
    chosen = []
    topics = list(TOPICS)
    while len(chosen) < count:
        rng.shuffle(topics)
        for topic in topics:
            chosen.append(rng.choice([q for q, (t, _) in QTYPES.items() if t == topic]))
    return chosen[:count]
