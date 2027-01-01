"""What an exercise allows. Decided here, and applied by the server to every request.

In a command-line-only exercise the stored document is the authority. The browser may
move devices, and change cables where that is part of the task, but any other difference
it sends is refused, whatever the page happened to offer.
"""

import copy
from dataclasses import dataclass

from django.utils import timezone

from . import store, topology

MOVES = ("x", "y")


class Forbidden(Exception):
    def __init__(self, text, code="cli_only"):
        super().__init__(text)
        self.code = code


@dataclass(frozen=True)
class Policy:
    cli_only: bool = False      # configured only from the command line
    cabling: bool = True        # the editor may connect, disconnect and switch devices on and off
    explain: bool = True        # commands and mistakes may be explained
    ended: bool = False         # a timed exercise that is over: nothing may change any more
    context: str = ""           # the name commands are recorded under


def policy(row):
    from . import catalogue     # the labs use the engine, which must not depend on them

    fault = getattr(row, "fault_attempt", None)
    if fault:
        return Policy(cli_only=fault.cli_only, explain=not fault.open, context="troubleshoot")
    attempt = getattr(row, "lab_attempt", None)
    if not attempt:
        return Policy()
    lab, timed = catalogue.ALL_LABS[attempt.slug], attempt.mode == attempt.Mode.TIMED
    cli_only = timed or getattr(lab, "cli_only", False)
    return Policy(
        cli_only=cli_only, cabling=not cli_only or getattr(lab, "cabling", False), context=attempt.slug,
        explain=attempt.mode in (attempt.Mode.GUIDED, attempt.Mode.ASSISTED) or bool(attempt.completed_at),
        ended=timed and bool(attempt.ended_at or attempt.deadline and timezone.now() >= attempt.deadline))


def _plain(device, physical):
    """A device without what the browser may change."""
    free = MOVES + (("power",) if physical else ())
    return {key: value for key, value in device.items() if key not in free}


def _cables(document):
    return sorted(sorted([link["a"], link["b"]]) for link in document["links"])


def merged(stored, given, cabling):
    """The stored document with the permitted changes of ``given``. Raises Forbidden for any other."""
    mine, theirs = ({d["id"]: d for d in doc["devices"]} for doc in (stored, given))
    if set(mine) != set(theirs):
        raise Forbidden("Devices cannot be added or removed in this exercise.")
    for key, device in mine.items():
        if _plain(device, cabling) != _plain(theirs[key], cabling):
            raise Forbidden(f"This exercise is configured from the command line. Open a terminal on {device['name']} "
                            "to change it.")
    if not cabling and _cables(stored) != _cables(given):
        raise Forbidden("The cabling of this exercise is fixed.")
    result = copy.deepcopy(stored)
    for device in result["devices"]:
        for key in MOVES + (("power",) if cabling else ()):
            device[key] = theirs[device["id"]][key]
    if cabling:
        result["links"] = copy.deepcopy(given["links"])
    return topology.normalise(result)


def working(row, body, rules=None):
    """The document a request is about: the browser's copy, or the server's where that is the authority."""
    rules = rules or policy(row)
    if rules.ended:
        return store.load(row)
    given = topology.normalise(body.get("document"))
    if not rules.cli_only:
        return given
    revision = body.get("revision")
    if isinstance(revision, int) and revision != row.revision:
        raise store.Conflict
    return merged(store.load(row), given, rules.cabling)
