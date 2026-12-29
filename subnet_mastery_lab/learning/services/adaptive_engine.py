"""Deterministic choice of difficulty and of what to study next.

Pure functions over records already loaded from the database, so every reason
shown to the learner can be traced to those records.
"""

from .. import learning_config as config
from . import kinds
from . import retention_tracker as retention
from .question_generator import ADVANCED, BEGINNER, DIFFICULTIES, INTERMEDIATE, PREFIXES

# Curriculum order, and what each topic builds on.
ORDER = ("binary", "cidr", "mask", "network", "broadcast", "hosts", "boundaries", "mixed",
         "vlsm", "summary", "trouble")
# Only suggested once their foundations have been shown, unless already under way.
ADVANCED_TOPICS = ("vlsm", "summary", "trouble")
PREREQUISITES = {
    "binary": (), "cidr": ("binary",), "mask": ("cidr",), "network": ("mask",),
    "broadcast": ("network",), "hosts": ("broadcast",), "boundaries": ("network",),
    "mixed": ("network", "broadcast", "hosts"),
    "vlsm": ("mask", "network", "broadcast", "hosts"), "summary": ("cidr", "mask", "network"),
    "trouble": ("mask", "network", "hosts"),
}

DUE, ERRORS, DIAGNOSTIC, UNPROVEN, NEXT, IMPROVE, MAINTAIN, LATER = range(8)


def in_sentence(title):
    """A topic title for use mid-sentence, keeping acronyms such as CIDR."""
    return title if title[:2].isupper() else title[0].lower() + title[1:]


def _count(number, noun):
    return f"{number} {noun}{'' if number == 1 else 's'}"


def confident(attempt):
    """Independent and not flagged as a guess: the only kind of answer that promotes."""
    return attempt.independent and not attempt.unsure


def difficulty(attempts, diagnostic_percent=None):
    """Replay one topic's answers, moving at most one level per full window.

    A success on a harder question also counts towards promotion, and a miss on
    an easier one towards demotion. The other two cases say nothing about the level.
    """
    level = DIFFICULTIES.index(INTERMEDIATE if diagnostic_percent == 100 else BEGINNER)
    window = []
    for attempt in attempts:
        asked, good = DIFFICULTIES.index(attempt.difficulty), confident(attempt)
        if (asked > level and not good) or (asked < level and good):
            continue
        window = (window + [confident(attempt)])[-config.DIFFICULTY_WINDOW:]
        rate = sum(window) / len(window)
        if len(window) >= config.PROMOTE_MIN_ANSWERS and rate >= config.PROMOTE_RATE and level < 2:
            level, window = level + 1, []
        elif len(window) >= config.DEMOTE_MIN_ANSWERS and rate <= config.DEMOTE_RATE and level > 0:
            level, window = level - 1, []
    return DIFFICULTIES[level]


def band_of(prefix):
    """The difficulty that generates a given prefix, if exactly one band does."""
    return next((d for d in (BEGINNER, INTERMEDIATE, ADVANCED) if prefix in PREFIXES[d]), None)


def shown(slug, rows_by_slug, diagnostic_by_topic):
    """Independent ability already demonstrated, in practice or with a clean diagnostic."""
    right, total = diagnostic_by_topic.get(slug, [0, 0])
    return rows_by_slug[slug]["independent_ok"] or bool(total) and right == total


def _improving(attempts):
    if len(attempts) < 8:
        return False
    recent, before = attempts[-4:], attempts[-8:-4]
    return sum(a.independent for a in recent) > sum(a.independent for a in before)


def _judge(slug, row, attempts, is_due, diagnostic):
    """(tier, sub-score, reason) for one topic, or None if there is nothing to suggest yet."""
    title = kinds.ALL_TOPICS[slug]
    name = in_sentence(title)
    if is_due:
        return DUE, 0, f"{title}: a scheduled review is due."
    recent = attempts[-config.RECENT_WINDOW:]
    wrong = sum(not a.is_correct for a in recent)
    if wrong >= config.REPEATED_ERRORS:
        return ERRORS, -wrong, f"You missed {wrong} of your last {len(recent)} {name} questions."
    unsure = sum(a.unsure for a in recent)
    if unsure >= config.REPEATED_UNSURE:
        return ERRORS, -unsure, f"You marked {unsure} of your last {len(recent)} {name} answers as unsure."
    if attempts:
        rolling = row["rolling"]
        if row["status"] == retention.MASTERED:
            return MAINTAIN, 0, f"{title} is mastered; an occasional question keeps it fresh."
        if not any(a.independent for a in attempts):
            return UNPROVEN, 0, f"You have not yet demonstrated {name} without help."
        if row["status"] in (retention.LEARNING, retention.NEEDS_REVIEW):
            if len(attempts) < config.PROFICIENT_ATTEMPTS and rolling >= config.PROFICIENT_ACCURACY:
                return (UNPROVEN, rolling,
                        f"Only {_count(len(attempts), name + ' answer')} so far: not enough to judge yet.")
            trend = " and improving" if _improving(attempts) else ""
            seen = _count(min(len(attempts), config.ACCURACY_WINDOW), name + " answer")
            return UNPROVEN, rolling, f"Independent accuracy is {rolling}% over your last {seen}{trend}."
        note = "is improving" if _improving(attempts) else f"is {rolling}%"
        return IMPROVE, rolling, f"Your independent accuracy with {name} {note}; keep building evidence."
    if diagnostic is not None and diagnostic[0] < diagnostic[1]:
        missed = diagnostic[1] - diagnostic[0]
        return (DIAGNOSTIC, -missed / diagnostic[1],
                f"You missed {missed} of {diagnostic[1]} {name} questions in the diagnostic.")
    return None


def priorities(rows, attempts, due_topics, diagnostic_by_topic):
    """Topics in the order they are worth studying.

    ``rows`` are topic_progress rows, ``attempts`` all scored answers oldest
    first, ``diagnostic_by_topic`` {topic: [correct, total]} or {}.
    """
    by_row = {r["slug"]: r for r in rows}
    ranked = []
    for position, slug in enumerate(ORDER):
        mine = [a for a in attempts if a.topic == slug]
        base = diagnostic_by_topic.get(slug)
        percent = round(100 * base[0] / base[1]) if base and base[1] else None
        judged = _judge(slug, by_row[slug], mine, slug in due_topics, base)
        if judged is None:
            unready = [p for p in PREREQUISITES[slug]
                       if not by_row[p]["initial"] and diagnostic_by_topic.get(p, [0, 0])[0] == 0]
            # A topic aced in the diagnostic but never practised waits behind everything new.
            tier = NEXT if percent != 100 else IMPROVE
            name = in_sentence(kinds.ALL_TOPICS[slug])
            reason = (f"Next in the curriculum: you have not practised {name} yet."
                      if percent != 100 else
                      f"You passed this in the diagnostic but have not practised {name}.")
            judged = tier, len(unready), reason
            locked = [p for p in PREREQUISITES[slug] if not shown(p, by_row, diagnostic_by_topic)]
            if slug in ADVANCED_TOPICS and locked:
                needs = ", ".join(in_sentence(kinds.ALL_TOPICS[p]) for p in locked)
                judged = LATER, len(locked), f"Opens once you can do these without help: {needs}."
        tier, score, reason = judged
        ranked.append((tier, score, position, {
            "topic": slug, "title": kinds.ALL_TOPICS[slug], "tier": tier, "reason": reason,
            "difficulty": difficulty(mine, percent),
        }))
    ranked.sort(key=lambda item: item[:3])
    return [item[3] for item in ranked]
