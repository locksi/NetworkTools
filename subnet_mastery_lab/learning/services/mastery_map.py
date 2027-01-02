"""The whole-platform picture: mastery by area, practical competency, what next.

Everything is derived from stored answers, lab submissions and troubleshooting
attempts. Topics that are not built yet are shown on the map but never counted.
"""

from collections import Counter

from django.utils import timezone

from simulator.services import fault_runs
from simulator.services.catalogue import ALL_LABS

from ..models import ConceptMistake
from ..networking import MODULES
from . import adaptive_engine as adaptive
from . import answer_validator as validator
from . import kinds, modules
from . import progress_tracker as tracker
from . import retention_tracker as retention
from . import spaced_repetition as spacing

# Evidence is worth more the longer it has lasted. A passed assessment is worth
# at least half; full credit needs delayed reviews and, where labs exist, one done alone.
CREDIT = {retention.MASTERED: 1.0, retention.PENDING: 0.75, retention.PROFICIENT: 0.5,
          retention.NEEDS_REVIEW: 0.25, retention.LEARNING: 0.25, retention.NOT_STARTED: 0.0}
PRACTICAL_PENDING = "Practical Pending"
ROUTING_MODULES = ("net12", "net13", "net14")
FUTURE = (("OSPF", ("Layer 3 switching",)), ("RIP", ("Layer 3 switching",)), ("DHCP", ("Inter-VLAN routing",)),
          ("DNS", ("Inter-VLAN routing",)), ("NAT and PAT", ("Inter-VLAN routing",)),
          ("Access control lists", ("Inter-VLAN routing",)), ("IPv6", ("Subnet masks",)),
          ("Wireless networking", ("VLAN fundamentals",)))


def _streak_of(attempts):
    count = 0
    for attempt in reversed(attempts):
        if not attempt.independent:
            break
        count += 1
    return count


def module_report(learner, attempts=None, lab_attempts=None):
    """One row per module with every tracked measure."""
    if attempts is None:
        attempts = tracker.answered_attempts(learner)
    if lab_attempts is None:
        lab_attempts = list(learner.lab_attempts.all())
    passed_alone = {a.slug for a in lab_attempts if a.completed_at and a.success == "independent"}
    passed = {a.slug for a in lab_attempts if a.completed_at}
    mistakes = {}
    for topic, category in ConceptMistake.objects.filter(attempt__session__learner=learner) \
            .values_list("attempt__topic", "category"):
        mistakes.setdefault(topic, Counter())[category] += 1
    rows = modules.rows(learner, attempts)
    for row in rows:
        code, stats = row["code"], row["stats"]
        mine = [a for a in attempts if a.topic == code]
        timed = [a.seconds for a in mine if a.seconds is not None]
        labs = MODULES[code]["labs"]
        practical = {"total": len(labs), "passed": sum(s in passed for s in labs),
                     "independent": sum(s in passed_alone for s in labs)}
        label = stats["status"]
        if label == retention.MASTERED and labs and not practical["independent"]:
            label = PRACTICAL_PENDING
        credit = CREDIT.get(label, 0.75)
        if row["progress"] and row["progress"].completed_at:
            credit = max(credit, 0.5)
        repeated = [(validator.MISTAKES.get(k, k), n) for k, n in mistakes.get(code, Counter()).items() if n > 1]
        schedule = stats["schedule"]
        row.update(
            label=label, credit=credit, practical=practical,
            attempted=stats["attempted"], accuracy=stats["independent_accuracy"],
            seconds=round(sum(timed) / len(timed)) if timed else None,
            streak=_streak_of(mine), hints=sum(a.help_used for a in mine),
            recurring=sorted(repeated, key=lambda pair: -pair[1]),
            retention=stats["retention"], due_at=schedule.due_at if schedule else None,
        )
    return rows


def _percent(values):
    return round(100 * sum(values) / len(values)) if values else 0


def overview(learner):
    spacing.sync(learner)
    attempts = tracker.answered_attempts(learner)
    lab_attempts = list(learner.lab_attempts.all())
    subnet = tracker.topic_progress(learner, attempts)
    report = module_report(learner, attempts, lab_attempts)
    subnet_credit = [CREDIT.get(t["status"], 0) for t in subnet]
    switching = [r["credit"] for r in report if r["code"] not in ROUTING_MODULES]
    routing = [r["credit"] for r in report if r["code"] in ROUTING_MODULES]
    passed = {a.slug for a in lab_attempts if a.completed_at and a.slug in ALL_LABS}
    counted = {s for s, lab in ALL_LABS.items() if not getattr(lab, "cli_only", False)}  # versions count once
    due = spacing.due(learner)
    trouble = fault_runs.summary(learner)

    due_codes = {s.topic for s in due}
    revision = []
    for schedule in due:
        revision.append({"title": kinds.ALL_TOPICS[schedule.topic], "why": "A scheduled review is due."})
    for row in report:
        if row["code"] in due_codes:
            continue
        if row["label"] == retention.NEEDS_REVIEW:
            revision.append({"title": row["title"], "why": "Your recent accuracy has fallen."})
        elif row["recurring"]:
            name, count = row["recurring"][0]
            revision.append({"title": row["title"], "why": f"Repeated mistake ({count} times): {name}."})

    next_module = modules.next_module(learner, report)
    next_lab = None
    for row in report:
        if row["status"] == modules.LOCKED or not row["attempted"] and not row["progress"]:
            continue
        slug = next((s for s in MODULES[row["code"]]["labs"] if s not in passed), None)
        if slug:
            next_lab = ALL_LABS[slug]
            break

    daily = []
    if due:
        daily.append({"text": f"Clear {len(due)} due review{'s' if len(due) != 1 else ''}.", "url": "review"})
    if next_module:
        daily.append({"text": f"Study module {next_module['number']}: {next_module['title']}.",
                      "url": "module", "arg": next_module["code"]})
    if next_lab:
        daily.append({"text": f"Practise it: {next_lab.title}.", "url": "labs"})
    elif not next_module:
        daily.append({"text": "Keep sharp with a troubleshooting scenario.", "url": "troubleshoot"})

    recent = [{"when": a.completed_at or a.started_at, "title": ALL_LABS[a.slug].title,
               "outcome": f"passed ({a.success})" if a.completed_at else "in progress"}
              for a in lab_attempts if a.slug in ALL_LABS]
    recent += [{"when": a.solved_at or a.started_at, "title": f"{a.level.title()} troubleshooting",
                "outcome": "solved" if a.solved_at else "given up" if a.gave_up else "in progress"}
               for a in learner.troubleshooting.all()]
    recent.sort(key=lambda item: item["when"], reverse=True)

    retained = Counter(t["retention"] for t in subnet + [r["stats"] for r in report] if t["attempted"])
    return {
        "overall": _percent(subnet_credit + switching + routing),
        "domains": [("Subnetting", _percent(subnet_credit)), ("Switching", _percent(switching)),
                    ("Routing", _percent(routing))],
        "modules": report,
        "modules_completed": sum(r["status"] == modules.COMPLETED for r in report),
        "labs_passed": len(passed & counted), "labs_total": len(counted),
        "troubleshooting": trouble,
        "revision": revision[:6],
        "next_module": next_module,
        "daily": daily,
        "retention": sorted(retained.items()),
        "recent": recent[:6],
        "streak": tracker.activity_streak(learner),
        "today": timezone.localdate(),
    }


NOT_STARTED, IN_PROGRESS, PRACTISED = "Not started", "In progress", "Practised"
PROFICIENT, MASTERED, REVIEW, LOCKED, LATER = "Proficient", "Mastered", "Review required", "Locked", "Future"
STATES = (NOT_STARTED, IN_PROGRESS, PRACTISED, PROFICIENT, MASTERED, REVIEW, LOCKED, LATER)
PRACTISED_AFTER = 5  # answers
SUBNET_ABOUT = {
    "binary": "How an IPv4 address is 32 bits written as four decimal octets.",
    "cidr": "What the number after the slash says about network and host bits.",
    "mask": "Converting between prefix lengths and dotted decimal masks.",
    "network": "Finding the first address of the block an address belongs to.",
    "broadcast": "Finding the last address of a block, which reaches every host in it.",
    "hosts": "How many addresses in a block can be given to hosts.",
    "boundaries": "Where blocks start and whether two addresses share one.",
    "mixed": "Problems that need several of these steps in a row.",
    "vlsm": "Dividing a network into blocks of different sizes without waste or overlap.",
    "summary": "Describing several adjacent networks with one shorter prefix.",
    "trouble": "Finding what is wrong with an addressing plan or host configuration.",
}


def _state(label, attempted, opened, unlocked, due):
    if due or label == retention.NEEDS_REVIEW:
        return REVIEW
    if label == retention.MASTERED:
        return MASTERED
    if label in (retention.PROFICIENT, retention.PENDING, PRACTICAL_PENDING):
        return PROFICIENT
    if attempted >= PRACTISED_AFTER:
        return PRACTISED
    if attempted or opened:
        return IN_PROGRESS
    return NOT_STARTED if unlocked else LOCKED


def knowledge_map(learner):
    """Topics arranged in levels, each level building on the ones before.

    ``status`` says whether a topic is open to study; ``state`` says how far the evidence goes.
    """
    attempts = tracker.answered_attempts(learner)
    subnet = {t["slug"]: t for t in tracker.topic_progress(learner, attempts)}
    report = module_report(learner, attempts)
    passed = set(learner.lab_attempts.exclude(completed_at=None).values_list("slug", flat=True))
    due = {s.topic for s in spacing.due(learner)}
    nodes = {}
    for slug in adaptive.ORDER:
        stats, needs = subnet[slug], adaptive.PREREQUISITES[slug]
        unlocked = all(subnet[p]["initial"] for p in needs)
        status = "completed" if stats["independent_ok"] else "available" if unlocked else "locked"
        state = _state(stats["status"], stats["attempted"], False, unlocked, slug in due)
        nodes[slug] = {"id": slug, "title": kinds.ALL_TOPICS[slug], "needs": list(needs), "status": status,
                       "area": "Subnetting", "url": "curriculum", "arg": None, "state": state,
                       "credit": CREDIT.get(stats["status"], 0), "about": SUBNET_ABOUT.get(slug, ""),
                       "done": stats["independent_ok"], "labs": [], "answers": stats["attempted"]}
    for row in report:
        code = row["code"]
        needs = list(MODULES[code]["requires_codes"])
        if code == "net12":
            needs.append("mask")    # routing between VLANs rests on subnet masks
        status = row["status"]
        state = _state(row["label"], row["attempted"], bool(row["progress"]), status != modules.LOCKED, code in due)
        completed = status == modules.COMPLETED
        if completed and state not in (MASTERED, REVIEW):
            state = PROFICIENT
        nodes[code] = {"id": code, "title": row["title"], "needs": needs, "status": status,
                       "area": "Routing" if code in ROUTING_MODULES else "Switching",
                       "url": "module", "arg": code, "state": state, "credit": row["credit"],
                       "about": MODULES[code]["beginner"], "done": completed, "answers": row["attempted"],
                       "labs": [{"slug": s, "title": ALL_LABS[s].title, "passed": s in passed}
                                for s in MODULES[code]["labs"]]}
    titles = {n["title"]: key for key, n in nodes.items()}
    for title, needs in FUTURE:
        nodes[title] = {"id": title, "title": title, "needs": [titles[t] for t in needs if t in titles],
                        "status": "future", "area": "Later milestone", "url": "", "arg": None, "state": LATER,
                        "credit": 0, "about": "Not built yet. It is shown for direction and never counted.",
                        "done": False, "labs": [], "answers": 0}
    depth = {}

    def level(key):
        if key not in depth:
            depth[key] = 0
            depth[key] = 1 + max((level(p) for p in nodes[key]["needs"]), default=-1)
        return depth[key]

    levels = {}
    for key, node in nodes.items():
        node["needs_titles"] = [nodes[p]["title"] for p in node["needs"]]
        node["level"] = level(key)
        levels.setdefault(node["level"], []).append(node)
    return [levels[n] for n in sorted(levels)]


def recommended_path(nodes):
    """The topic to do next and the unfinished topics that lead to it, in study order."""
    order = [n for n in nodes if n["state"] != LATER and not n["done"]]
    target = next((n for n in order if n["state"] == REVIEW), None) \
        or next((n for n in order if n["url"] == "module" and n["status"] != modules.LOCKED), None) \
        or next((n for n in order if n["status"] != "locked"), None)
    if not target:
        return {"next": None, "path": []}
    by_id, chain = {n["id"]: n for n in nodes}, []

    def walk(key):
        for need in by_id[key]["needs"]:
            walk(need)
        if key not in chain and not by_id[key]["done"]:
            chain.append(key)

    walk(target["id"])
    if target["id"] not in chain:
        chain.append(target["id"])
    return {"next": target["id"], "path": chain}
