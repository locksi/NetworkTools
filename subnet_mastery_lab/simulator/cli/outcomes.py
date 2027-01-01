"""How a command line went, and what a mistake says about the person who made it.

A mistyped word and a command entered in the wrong mode both fail, but only the
second shows something still to be learned. Practical competency is measured from
these outcomes, so they are decided in one place.
"""

from . import grammar, registry

OK = "ok"
TYPO = "typo"                   # a slip of the fingers: the intended word is recognisable
AMBIGUOUS = "ambiguous"         # shortened too far
INCOMPLETE = "incomplete"       # right so far, but something is missing
UNKNOWN = "unknown"             # not a command of this device, and not close to one
MODE = "mode"                   # a good command, in the wrong mode
DEVICE = "device"               # a good command, for another kind of device
VALUE = "value"                 # a value of the wrong kind, form or range
REFUSED = "refused"             # well formed, but the configuration it asks for is not valid
UNMODELLED = "unmodelled"       # a real command that this simulator does not offer

SLIPS = (TYPO, AMBIGUOUS)
RECALL = (INCOMPLETE, UNKNOWN)
CONCEPT = (MODE, DEVICE, VALUE, REFUSED)
TITLES = {OK: "Accepted", TYPO: "Typing mistake", AMBIGUOUS: "Shortened too far", INCOMPLETE: "Incomplete",
          UNKNOWN: "Not recognised", MODE: "Wrong mode", DEVICE: "Wrong kind of device", VALUE: "Wrong value",
          REFUSED: "Refused by the device", UNMODELLED: "Not simulated"}


def distance(a, b):
    """Edits that turn one word into the other; swapping two neighbours counts as one."""
    rows = [list(range(len(b) + 1))]
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            best = min(rows[-1][j] + 1, row[j - 1] + 1, rows[-1][j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                best = min(best, rows[-2][j - 2] + 1)
            row.append(best)
        rows.append(row)
    return rows[-1][-1]


def nearest(text, words):
    """The keyword most likely meant by a mistyped one, or "". Short words allow one edit, longer ones two."""
    text = text.lower()
    limit = 0 if len(text) < 3 else 1 if len(text) < 6 else 2
    scored = sorted((min(distance(text, w), distance(text, w[:len(text)]) + (0.5 if len(w) > len(text) else 0)), w)
                    for w in words)
    return scored[0][1] if scored and scored[0][0] <= limit + 0.5 and scored[0][0] > 0 else ""


def elsewhere(session, device, line):
    """(modes of this device, device types) in which the whole line would be accepted."""
    profile = registry.PROFILES[session.profile]

    def works(mode, kind):
        try:
            return registry.tree(session.profile, mode, kind).match(line, device, profile.abbreviates)
        except (grammar.Problem, KeyError, StopIteration):
            return None

    modes = [(m, found) for m in profile.modes if m != session.mode and (found := works(m, device["type"]))]
    if modes:
        return modes, []
    others = []
    for kind in registry.DEVICE_TYPES:
        if kind != device["type"] and session.profile in registry.shells(registry.DEVICE_TYPES[kind]):
            found = next((f for m in profile.modes if (f := works(m, kind))), None)
            if found:
                others.append((kind, found))
    return [], others


def judge(session, device, line, problem):
    """(outcome, explanation) for a line that did not match."""
    if problem.kind == "ambiguous":
        options = list(problem.near)
        return AMBIGUOUS, f"“{problem.token}” could be {', '.join(options[:-1])} or {options[-1]}. Type more letters."
    if problem.kind == "incomplete":
        if problem.reason:
            return INCOMPLETE, problem.reason
        nexts = ", ".join(problem.near[:6])
        return INCOMPLETE, f"Something must follow{f', such as {nexts}' if nexts else ''}. Type ? after a space to see what."
    modes, kinds = elsewhere(session, device, line)
    profile = registry.PROFILES[session.profile]
    if modes:
        mode = profile.modes[modes[0][0]]
        return MODE, (f"“{modes[0][1].command.syntax[0]}” belongs to {mode.title}"
                      f"{f'. To get there: {mode.enter}' if mode.enter else ''}.")
    if kinds:
        label = registry.DEVICE_TYPES[kinds[0][0]].label.lower()
        return DEVICE, f"That command exists on a {label}, not on this {registry.DEVICE_TYPES[device['type']].label.lower()}."
    if problem.code == "extra":
        return VALUE, "The command was complete before this point; the rest is not expected."
    if problem.reason:
        return VALUE, problem.reason
    meant = nearest(problem.token, problem.near)
    if meant:
        return TYPO, f"“{problem.token}” looks like a mistyped “{meant}”."
    return UNKNOWN, "No command here starts like that. Type ? to list what is available in this mode."
