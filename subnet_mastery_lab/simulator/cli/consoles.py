"""Terminals as the web application sees them: stored sessions, recorded commands, kept configurations.

A session belongs to one network and is found by an unguessable token, so a command can
never reach a device of another network. In a command-line-only exercise each request
locks the stored network, checks its revision and stores the result; elsewhere the
browser holds the working copy, as it does for changes made in the editor.
"""

import secrets

from django.db import transaction

from ..models import CliSession, CommandRecord, ConfigArchive, NetworkTopology
from ..services import configuration, restrictions, store, topology
from ..services.devices import DEVICE_TYPES
from . import executor, grammar, registry
from .ios import render
from .session import Session

MAX_SESSIONS = 16           # open terminals per network; the oldest gives way
KEEP_RECORDS = 5000         # commands kept per learner
KEEP_ARCHIVES = 10          # earlier configurations kept per device


class Gone(Exception):
    """The session does not exist any more, for instance because its device was deleted."""


def _describe(row, document):
    session = Session.from_dict(row.state)
    device = executor.find(document, row.device)
    return {"session": row.token, "device": row.device, "title": device["name"], "profile": session.profile,
            "prompt": executor.prompt(session, document), "mode": session.mode, "history": session.history,
            "length": session.length}


def opened(row, document):
    """Sessions to offer again after the page was reloaded."""
    have = {d["id"] for d in document["devices"]}
    return [_describe(s, document) for s in row.cli_sessions.all() if s.device in have]


def start(row, document, device_id):
    session, banner = executor.open_session(document, str(device_id))
    existing = list(row.cli_sessions.values_list("pk", flat=True))
    CliSession.objects.filter(pk__in=existing[:max(0, len(existing) + 1 - MAX_SESSIONS)]).delete()
    saved = CliSession.objects.create(topology=row, token=secrets.token_hex(16), device=session.device,
                                      state=session.as_dict())
    return {**_describe(saved, document), "banner": banner}


def _find(row, token, document):
    saved = row.cli_sessions.filter(token=str(token)[:32]).first()
    device = saved and executor.find(document, saved.device)
    if not device:      # closed, or its device was deleted; undoing that brings the session back
        raise Gone
    session = Session.from_dict(saved.state)
    if registry.shell_of(device) != session.profile:        # the operating system was changed in the editor
        session = executor.shell(registry.shell_of(device)).start(device)
    return saved, session


def close(row, token):
    row.cli_sessions.filter(token=str(token)[:32]).delete()


def _lines(body):
    lines = body.get("lines")
    if not isinstance(lines, list) or not lines or not all(isinstance(x, str) for x in lines):
        raise topology.TopologyError("Send the command lines as a list of text.")
    if len(lines) > executor.MAX_LINES:
        raise topology.TopologyError(f"At most {executor.MAX_LINES} lines can be pasted at once.")
    # One line per entry, whatever line endings or control characters were pasted.
    return ["".join(c if c.isprintable() else " " for c in line)[:grammar.MAX_LINE + 1] for line in lines]


def assist(row, document, body):
    """The ? and Tab keys."""
    _, session = _find(row, body.get("session"), document)
    line = str(body.get("line", ""))[:grammar.MAX_LINE]
    if body.get("action") == "complete":
        return {"line": executor.completed(session, document, line)}
    return {"output": executor.helped(session, document, line)}


@transaction.atomic
def run(row, document, body, rules):
    """Run command lines. Returns (answer, document, runtime state, whether the state moved)."""
    row_now = NetworkTopology.objects.select_for_update().get(pk=row.pk)
    if rules.cli_only or isinstance(body.get("revision"), int):
        if body.get("revision") != row_now.revision:
            raise store.Conflict
    saved, session = _find(row, body.get("session"), document)
    result = executor.run(session, document, row_now.runtime, _lines(body))
    if result.changed and rules.ended:
        raise restrictions.Forbidden("Time is up. The configuration can no longer be changed.", "ended")
    answer = {"entries": result.entries, "closed": result.closed, "changed": result.changed, "runs": result.runs}
    if result.changed:
        final = topology.normalise(result.document)
        if rules.cli_only:
            final = store.save(row, final, row_now.revision)
            answer["revision"] = row.revision
        answer["document"] = final
    else:
        final = document
    if not rules.explain:
        for entry in result.entries:
            entry["explain"] = None
    saved.state = result.session.as_dict()
    saved.save(update_fields=["state", "updated_at"])
    answer.update(prompt=executor.prompt(result.session, final), mode=result.session.mode,
                  length=result.session.length)
    _record(row, executor.find(final, session.device), session.profile, result.records, rules.context)
    for reason, config in result.archives:
        keep(row, session.device, reason, config)
    return answer, final, result.state, result.changed or result.learned


def _record(row, device, profile, records, context):
    CommandRecord.objects.bulk_create([
        CommandRecord(learner=row.learner, topology=row, context=context[:40], device_type=device["type"],
                      profile=profile, mode=mode, command=command[:60], outcome=outcome, line=line)
        for mode, command, outcome, line in records])
    mine = CommandRecord.objects.filter(learner=row.learner)
    surplus = mine.count() - KEEP_RECORDS
    if surplus > 0:
        mine.filter(pk__in=list(mine.values_list("pk", flat=True)[:surplus])).delete()


# --- configurations ---------------------------------------------------------------------

def keep(row, device_id, reason, config):
    """Remember an earlier configuration, unless it is the one remembered last."""
    mine = ConfigArchive.objects.filter(topology=row, device=device_id)
    newest = mine.first()
    if newest and newest.config == config:
        return
    ConfigArchive.objects.create(topology=row, device=device_id, reason=reason, config=config)
    ConfigArchive.objects.filter(pk__in=list(mine.values_list("pk", flat=True)[KEEP_ARCHIVES:])).delete()


def report(row, document, device_id):
    """Everything the configuration page of one device shows."""
    device = executor.find(document, str(device_id))
    if not device or not configuration.has_startup(device):
        raise topology.TopologyError("Choose a router or a switch.")
    kind, saved = DEVICE_TYPES[device["type"]], device.get("startup")
    return {
        "device": device["id"], "status": configuration.status(device), "running": render.text(device, kind),
        "startup": render.text(saved, kind) if saved else None,
        "diff": render.difference(saved, device, kind) if saved else [],
        "archives": [{"id": a.pk, "reason": a.reason, "when": a.created_at.isoformat(),
                      "text": render.text(a.config, kind)}
                     for a in ConfigArchive.objects.filter(topology=row, device=device["id"])],
    }


def manage(row, document, body):
    """An action on a device's configurations from the editor. Returns the changed document."""
    device = executor.find(document, str(body.get("device")))
    if not device or not configuration.has_startup(device):
        raise topology.TopologyError("Choose a router or a switch.")
    action, before = body.get("action"), topology.snapshot(device)
    if action == "save":
        if device.get("startup") is not None and device["startup"] != before:
            keep(row, device["id"], "startup before saving", device["startup"])
        configuration.save(device)
    elif action == "erase":
        if device.get("startup") is not None:
            keep(row, device["id"], "startup before erasing", device["startup"])
        configuration.erase(device)
    elif action in ("restore", "reload", "rollback"):
        if action == "restore" and device.get("startup") is None:
            raise topology.TopologyError("Nothing has been saved on this device yet.")
        keep(row, device["id"], f"running before {action}", before)
        if action == "rollback":
            archive = ConfigArchive.objects.filter(topology=row, device=device["id"], pk=body.get("archive") or 0).first()
            if not archive:
                raise topology.TopologyError("That earlier configuration is no longer kept.")
            fresh = configuration.restored(device, archive.config)
        else:
            fresh = configuration.reloaded(document, device)
        document["devices"] = [fresh if d["id"] == device["id"] else d for d in document["devices"]]
    else:
        raise topology.TopologyError("Unknown configuration action.")
    return topology.normalise(document)
