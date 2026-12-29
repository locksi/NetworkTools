"""Proficiency, mastery and retention, derived from stored answers and reviews.

Three things are kept apart:
* initial understanding: you have answered correctly, help allowed;
* independent proficiency: accurate without help on fresh questions;
* retained proficiency: recalled independently in a review a day or more later.
"""

import re

from django.utils import timezone

from .. import learning_config as config
from .spaced_repetition import is_overdue

NETWORK_TOPIC = re.compile(r"net\d\d")   # not the subnetting topic "network"
NOT_STARTED, LEARNING, PROFICIENT = "Not Started", "Learning", "Proficient"
PENDING, MASTERED, NEEDS_REVIEW = "Retention Pending", "Mastered", "Needs Review"

NOT_DEMONSTRATED, DEVELOPING, RETAINING = "Not Yet Demonstrated", "Developing", "Retaining"
STRONG, OVERDUE = "Strong Retention", "Review Overdue"


def percent(part, whole):
    return round(100 * part / whole) if whole else None


def _accuracy(window):
    return percent(sum(a.independent for a in window), len(window))


def _was_proficient(attempts):
    for end in range(config.PROFICIENT_ATTEMPTS, len(attempts) + 1):
        if _accuracy(attempts[max(0, end - config.ACCURACY_WINDOW):end]) >= config.PROFICIENT_ACCURACY:
            return True
    return False


def unmet_mastery(attempts, schedule):
    """What still stands between this topic and 'Mastered', in plain words."""
    window = attempts[-config.ACCURACY_WINDOW:]
    zone = timezone.get_current_timezone()
    days = {a.answered_at.astimezone(zone).date() for a in window if a.independent}
    missing = []
    if len(attempts) < config.MASTERY_ATTEMPTS:
        missing.append(f"{config.MASTERY_ATTEMPTS - len(attempts)} more answered questions")
    if (_accuracy(window) or 0) < config.MASTERY_ACCURACY:
        missing.append(f"{config.MASTERY_ACCURACY}% independent accuracy over the last {config.ACCURACY_WINDOW}")
    if attempts and NETWORK_TOPIC.fullmatch(attempts[0].topic):
        # Repeating one memorised question proves nothing about the topic.
        distinct = len({a.params.get("q") for a in attempts if a.independent})
        if distinct < config.MASTERY_DISTINCT_QUESTIONS:
            missing.append(f"{config.MASTERY_DISTINCT_QUESTIONS - distinct} more different questions answered "
                           "without help")
    if len(days) < config.MASTERY_DAYS:
        missing.append("independent answers on another day")
    successes = schedule.successes if schedule else 0
    if successes < config.MASTERY_DELAYED_SUCCESSES:
        missing.append(f"{config.MASTERY_DELAYED_SUCCESSES - successes} more successful scheduled reviews")
    if not schedule or schedule.longest_delay < config.MASTERY_LONG_DELAY:
        missing.append(f"a successful review at least {config.MASTERY_LONG_DELAY.days} days after you began")
    if schedule and schedule.consecutive_failures:
        missing.append("a successful review since your last miss")
    return missing


def state(attempts, schedule):
    if not attempts:
        return NOT_STARTED
    rolling = _accuracy(attempts[-config.ACCURACY_WINDOW:])
    repeatedly_failed = bool(schedule) and schedule.consecutive_failures >= config.REPEATED_FAILURES
    if _was_proficient(attempts) and (rolling < config.WEAKENED_ACCURACY or repeatedly_failed):
        return NEEDS_REVIEW
    if not unmet_mastery(attempts, schedule):
        return MASTERED
    if len(attempts) >= config.MASTERY_ATTEMPTS and rolling >= config.MASTERY_ACCURACY:
        return PENDING
    if len(attempts) >= config.PROFICIENT_ATTEMPTS and rolling >= config.PROFICIENT_ACCURACY:
        return PROFICIENT
    return LEARNING


def retention(schedule, now=None):
    """A label for the evidence so far, not a probability of remembering."""
    if schedule is None:
        return NOT_DEMONSTRATED
    if is_overdue(schedule, now):
        return OVERDUE
    if not schedule.successes:
        return NOT_DEMONSTRATED
    if schedule.consecutive_failures or schedule.longest_delay < config.RETAINED_DELAY or schedule.successes < 2:
        return DEVELOPING
    if schedule.successes >= config.STRONG_SUCCESSES and schedule.longest_delay >= config.STRONG_DELAY:
        return STRONG
    return RETAINING


def assess(attempts, schedule, now=None):
    status = state(attempts, schedule)
    return {
        "status": status,
        "retention": retention(schedule, now),
        "initial": any(a.is_correct for a in attempts),
        "independent_ok": status in (PROFICIENT, PENDING, MASTERED),
        "retained": bool(schedule) and schedule.successes > 0 and not schedule.consecutive_failures
        and schedule.longest_delay >= config.RETAINED_DELAY,
        "missing": unmet_mastery(attempts, schedule) if attempts and status != MASTERED else [],
        "schedule": schedule,
    }
