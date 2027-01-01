"""Runs command lines against a topology document.

Every line works on a copy of one device. If the handler refuses, or the result is not
a valid configuration, the device is put back as it was, so a line either takes effect
completely or not at all.
"""

import copy
from dataclasses import dataclass, field

from ..services import runtime, topology
from ..services.devices import DEVICE_TYPES
from ..services.network import Network
from . import grammar, names, outcomes, registry
from .session import Session

MAX_LINES = 300         # lines in one paste
MAX_OUTPUT = 4000       # lines one request may print


class Refused(Exception):
    """A well formed command that the device will not carry out. ``lines`` is what it prints."""

    def __init__(self, *lines, reason="", outcome=outcomes.REFUSED):
        super().__init__(lines[0] if lines else reason)
        self.lines, self.reason, self.outcome = lines, reason, outcome


class Context:
    """All that a handler can see and do: one device, its network, its terminal."""

    def __init__(self, document, state, session):
        self.document, self.session = document, session
        self._state, self._net = state, None
        self.changed = False        # the configuration, so the document must be validated again
        self.learned = False        # tables or timers, so the browser needs the new state
        self.links = False          # something that can take an interface up or down
        self.output, self.logs, self.notes, self.runs = [], [], [], []
        self.clear = self.closed = False
        self.archive = ""           # why the configuration before this line should be kept

    # --- the device and its network --------------------------------------------------
    @property
    def device(self):
        return next(d for d in self.document["devices"] if d["id"] == self.session.device)

    @property
    def kind(self):
        return DEVICE_TYPES[self.device["type"]]

    def replace(self, device):
        at = next(i for i, d in enumerate(self.document["devices"]) if d["id"] == device["id"])
        self.document["devices"][at] = device

    @property
    def net(self):
        """The network as it is now, with the spanning tree states of this moment."""
        if self._net is None:
            self._net = Network(self.document)
            self._state = runtime.reconcile(self._state, self._net)
            runtime.expire(self._state)
        return self._net

    @property
    def state(self):
        """Learned tables and timers. Assign to it after running traffic."""
        self.net
        return self._state

    @state.setter
    def state(self, value):
        self._state, self.learned = value, True

    def port(self, name):
        return next(i for i in self.device["interfaces"] if i["name"] == name)

    # --- what a handler does ----------------------------------------------------------
    def print(self, *lines):
        for text in lines:
            self.output += str(text).split("\n")

    def log(self, text):
        self.logs.append(text)

    def note(self, text):
        """The simulator speaking, not the device."""
        self.notes.append(text)

    def change(self, links=False):
        """Say that the configuration was changed; ``links`` if interfaces may go up or down."""
        self.changed, self.links = True, self.links or links
        self._net = None

    def play(self, title, destination, result, kind="ping"):
        """Hand the packets of a ping or a trace to the event list and the animation."""
        self.runs.append({"title": title, "kind": kind, "source": self.session.device, "destination": destination,
                          "result": result})

    def ask(self, question, key, default=""):
        """Ask the operator something. The next line is the answer, given to ``answers[key]``."""
        self.session.asking = {"question": question, "key": key, "default": default}


@dataclass
class Result:
    session: Session
    document: dict
    state: dict
    entries: list = field(default_factory=list)
    runs: list = field(default_factory=list)
    records: list = field(default_factory=list)     # (mode, command, outcome, line) of everything entered
    archives: list = field(default_factory=list)    # (reason, earlier configuration)
    changed: bool = False
    learned: bool = False
    closed: bool = False


class Shell:
    """The behaviour every command line shares. Profiles override the wording and the extras."""

    def __init__(self, profile):
        self.profile = profile
        self.answers = {}       # question key -> handler(ctx, text)

    def start(self, device):
        return Session(device=device["id"], profile=self.profile.code, mode=self.profile.start)

    def banner(self, device):
        return []

    def prompt(self, session, device):
        if session.asking:
            return session.asking["question"]
        return self.profile.modes[session.mode].prompt.format(name=names.hostname(device))

    def tree(self, mode, device):
        return registry.tree(self.profile.code, mode, device["type"])

    def parse(self, session, device, line):
        """(match, output filter or None). Raises Problem."""
        return self.tree(session.mode, device).match(line, device, self.profile.abbreviates), None

    def bare(self, session, line):
        """The line without anything that only shapes its output, for looking it up elsewhere."""
        return line

    def help(self, session, device, line):
        rows, _ = self.tree(session.mode, device).options(line, device, self.profile.abbreviates)
        return two_columns(rows)

    def complete(self, session, device, line):
        return self.tree(session.mode, device).complete(line, device, self.profile.abbreviates)

    def reject(self, session, device, line, problem):
        """What the device prints for a line it does not understand."""
        return ["Unknown command."]

    def check(self, session, device):
        """Leave a mode whose subject has disappeared, for instance removed in the editor."""

    def settle(self, ctx, before):
        """After a change: messages about interfaces that went up or down."""


SHELLS = {}


def shell(profile):
    return SHELLS[profile]


def two_columns(rows, indent=2):
    if not rows:
        return []
    width = max(len(text) for text, _ in rows) + 2
    return [f"{' ' * indent}{text:<{width}}{about}".rstrip() for text, about in rows]


def find(document, device_id):
    return next((d for d in document["devices"] if d["id"] == device_id), None)


def run(session, document, state, lines):
    """Enter lines one after another. The document given is not modified."""
    result = Result(session, copy.deepcopy(document), state)
    for line in lines[:MAX_LINES]:
        entry = _line(result, line)
        result.entries.append(entry)
        if result.closed or sum(len(e["output"]) for e in result.entries) > MAX_OUTPUT:
            break
    return result


def _line(result, line):
    session, device = result.session, find(result.document, result.session.device)
    kit = shell(session.profile)
    kit.check(session, device)
    entry = {"prompt": kit.prompt(session, device), "line": line, "output": [], "log": [], "outcome": outcomes.OK,
             "clear": False, "note": "", "explain": None}
    if not device["power"]:
        entry.update(outcome=outcomes.REFUSED, note=f"{device['name']} is switched off. Turn it on to use its "
                                                    "command line.")
        return entry
    ctx = Context(result.document, result.state, session)
    before, mode, targets = copy.deepcopy(device), session.mode, list(session.targets)

    def put_back():
        ctx.replace(before)
        ctx.changed, ctx._net = False, None
        session.mode, session.targets = mode, targets

    command, tip = "", ""
    try:
        if session.asking:
            question, session.asking = session.asking, None
            kit.answers[question["key"]](ctx, line.strip() or question["default"])
        elif line.strip() and not (line.lstrip().startswith("!") and session.profile == "ios"):
            session.remember(line)
            if len(line) > grammar.MAX_LINE:
                raise Refused("% Line too long.", reason=f"A line holds at most {grammar.MAX_LINE} characters.")
            match, shaped = kit.parse(session, device, line)
            command = match.command.id
            match.command.handler(ctx, match)
            if shaped:
                ctx.output = shaped(ctx.output)
            entry["explain"] = _explained(ctx, match, line)
        if ctx.changed:
            topology.revise(ctx.document, ctx.device)
            ctx._net = None
            if ctx.links:
                kit.settle(ctx, before)
    except grammar.Problem as problem:
        entry["outcome"], tip = outcomes.judge(session, device, kit.bare(session, line), problem)
        command = problem.command.id if problem.command else ""
        ctx.output = kit.reject(session, device, line, problem)
    except Refused as refusal:
        put_back()
        entry["outcome"], tip = refusal.outcome, refusal.reason
        ctx.output += refusal.lines
    except topology.TopologyError as problem:
        put_back()
        entry["outcome"], tip = outcomes.REFUSED, str(problem)
        ctx.output = [f"% {problem}"] if session.profile == "ios" else [str(problem)]
    if tip:
        entry["explain"] = {"title": outcomes.TITLES[entry["outcome"]], "points": [tip], "command": command}
    entry.update(output=ctx.output, log=ctx.logs, note=" ".join(ctx.notes), clear=ctx.clear)
    if line.strip():
        result.records.append((mode, command, entry["outcome"], line.strip()[:200]))
    if ctx.changed or ctx.learned or ctx._net is not None:
        result.state = ctx.state
    if ctx.archive:
        result.archives.append((ctx.archive, topology.snapshot(before)))
    result.changed |= ctx.changed
    result.learned |= ctx.learned
    result.closed |= ctx.closed
    result.runs += ctx.runs
    return entry


def _explained(ctx, match, line):
    """What the command means here. The caller decides whether it may be shown."""
    command = match.command
    points = [command.summary + "."]
    if command.explain:
        points += [p for p in command.explain(ctx, match) if p]
    return {"title": grammar.expanded(match, line), "points": points, "command": command.id}


def open_session(document, device_id):
    """A new session on a device, with what it prints on connection."""
    device = find(document, device_id)
    if device is None:
        raise topology.TopologyError("That device is no longer in the topology.")
    kit = shell(registry.shell_of(device))
    return kit.start(device), kit.banner(device)


def helped(session, document, line):
    """The answer to ? at the end of ``line``."""
    device = find(document, session.device)
    kit = shell(session.profile)
    kit.check(session, device)
    if session.asking or not device["power"]:
        return []
    try:
        return kit.help(session, device, line)
    except grammar.Problem as problem:
        if problem.kind == "ambiguous":
            return [f'% Ambiguous command:  "{line.strip()}"']
        return ["% Unrecognized command"]


def completed(session, document, line):
    device = find(document, session.device)
    kit = shell(session.profile)
    kit.check(session, device)
    return line if session.asking or not device["power"] else kit.complete(session, device, line)


def prompt(session, document):
    return shell(session.profile).prompt(session, find(document, session.device))
