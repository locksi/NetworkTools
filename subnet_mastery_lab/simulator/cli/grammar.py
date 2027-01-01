"""Matching a typed line against the registered syntax.

Patterns are written as documentation writes them::

    switchport trunk allowed vlan {add|remove|except} <vlans>
    show interfaces [<interface>] status

Words are keywords, ``<name>`` is an argument, ``[...]`` is optional and ``{a|b}`` is a
choice. All patterns of a mode form one tree, which answers the three things a command
line needs: what a line means, what may come next (?) and how to finish a word (Tab).
"""

import re
from dataclasses import dataclass, field

MAX_LINE = 400          # characters in one line
PART = re.compile(r"<[a-z_]+>|[\[\]{}|]|[^\s\[\]{}|<>]+")


@dataclass(frozen=True)
class Token:
    text: str
    at: int             # column where it starts


def tokens(line):
    return [Token(m.group(), m.start()) for m in re.finditer(r"\S+", line)]


class Problem(Exception):
    """A line that does not match. ``at`` is the column where it stopped making sense."""

    def __init__(self, kind, at=0, token="", near=(), reason="", code="", command=None):
        super().__init__(reason or kind)
        self.kind = kind            # "invalid", "incomplete" or "ambiguous"
        self.at, self.token = at, token
        self.near = tuple(near)     # keywords that would have been accepted here
        self.reason = reason        # why a value was not accepted, in plain words
        self.code = code            # what sort of misunderstanding a wrong value shows
        self.command = command


class BadValue(Exception):
    """An argument that is not acceptable: raised by argument types."""

    def __init__(self, reason="", code="value", token=0, incomplete=False):
        super().__init__(reason)
        self.reason, self.code = reason, code
        self.token = token          # which of the argument's words is wrong, counted from its first
        self.incomplete = incomplete


@dataclass(frozen=True)
class Arg:
    """One kind of argument: how it is read, and how ? describes it."""
    show: str                       # "<1-4094>", "A.B.C.D", "WORD", "LINE"
    help: str
    read: object                    # (texts, device) -> (number of words used, value); raises BadValue
    offers: object = None           # (prefix, device) -> [(text, help)] for ? and Tab
    name: str = ""                  # for documentation
    rest: bool = False              # takes the remainder of the line, spaces included


@dataclass
class Match:
    command: object
    args: dict
    words: tuple                    # the keywords in full
    negated: bool = False

    def __getitem__(self, key):
        return self.args[key]

    def get(self, key, default=None):
        return self.args.get(key, default)

    def has(self, word):
        return word in self.words


# --- patterns ---------------------------------------------------------------------

def placeholders(pattern):
    return set(re.findall(r"<([a-z_]+)>", pattern))


def expand(pattern):
    """Every plain sequence a pattern stands for, as tuples of words and "<argument>"s."""
    parts = PART.findall(pattern)
    at = 0

    def sequence(stop):
        nonlocal at
        found = [()]
        while at < len(parts) and parts[at] not in stop:
            part = parts[at]
            at += 1
            if part == "[":
                inner = sequence("]")
                at += 1
                found = [f + i for f in found for i in [()] + inner]
            elif part == "{":
                inner = []
                while True:
                    inner += sequence("|}")
                    at += 1
                    if parts[at - 1] == "}":
                        break
                found = [f + i for f in found for i in inner]
            else:
                found = [f + (part,) for f in found]
        return found

    result = sequence("")
    if at != len(parts):
        raise ValueError(f"unbalanced pattern: {pattern}")
    return list(dict.fromkeys(result))


@dataclass
class Node:
    words: dict = field(default_factory=dict)       # keyword -> Node
    help: dict = field(default_factory=dict)        # keyword -> text
    args: list = field(default_factory=list)        # [(argument name, Arg, Node)]
    secret: set = field(default_factory=set)        # keywords that work but are not listed by ?
    command: object = None                          # what runs if the line ends here
    negated: bool = False


class Tree:
    def __init__(self, commands):
        self.root = Node()
        for command in commands:
            for form in command.syntax:
                self._add(command, expand(form), False)
            for form in command.no:
                self._add(command, [("no",) + path for path in expand(form)], True)

    def _add(self, command, paths, negated):
        for path in paths:
            node = self.root
            for position, part in enumerate(path):
                if part.startswith("<"):
                    name = part[1:-1]
                    kind = command.args[name]
                    found = next((n for a, k, n in node.args if a == name and k is kind), None)
                    if found is None:
                        found = Node()
                        node.args.append((name, kind, found))
                    node = found
                else:
                    last = position == len(path) - 1
                    text = command.words.get(part) or (command.summary if last and not negated else "")
                    if part == "no" and position == 0:
                        text = "Negate a command or set its defaults"
                    if text:
                        node.help.setdefault(part, text)
                    if not command.hidden:
                        node.secret.discard(part)
                    elif part not in node.words:
                        node.secret.add(part)
                    node = node.words.setdefault(part, Node())
            if node.command is not None and node.command is not command:
                raise ValueError(f"{command.id} and {node.command.id} both claim “{' '.join(path)}”")
            node.command, node.negated = command, negated

    # --- reading a line -------------------------------------------------------------

    def match(self, line, device, abbreviates="all"):
        """The command a line stands for. Raises Problem."""
        found = tokens(line)
        node, words, args = self._walk(found, device, abbreviates, line)
        if node.command is None:
            end = len(line.rstrip())
            raise Problem("incomplete", end, near=sorted(node.words), command=_only(node))
        return Match(node.command, args, tuple(words), node.negated)

    def _walk(self, found, device, abbreviates, line):
        node, words, args, at = self.root, [], {}, 0
        while at < len(found):
            token = found[at]
            word = _keyword(node, token.text, abbreviates == "all" or abbreviates == "options" and at > 0)
            if isinstance(word, str):
                node = node.words[word]
                words.append(word)
                at += 1
                continue
            problem = None
            for name, kind, after in node.args:
                texts = [t.text for t in found[at:]]
                if kind.rest:
                    texts = [line[token.at:].rstrip()]
                try:
                    used, value = kind.read(texts, device)
                except BadValue as bad:
                    wrong = min(at + bad.token, len(found) - 1)
                    column = len(line.rstrip()) if bad.incomplete else found[wrong].at
                    problem = problem or Problem("incomplete" if bad.incomplete else "invalid", column,
                                                 found[wrong].text, sorted(node.words), bad.reason, bad.code,
                                                 _only(after) or after.command)
                    continue
                args[name] = value
                at = len(found) if kind.rest else at + used
                node = after
                break
            else:
                if word:        # several keywords start like this
                    raise Problem("ambiguous", token.at, token.text, word)
                raise problem or Problem("invalid", token.at, token.text, sorted(node.words),
                                         "" if node.words or node.args else "Nothing more is expected here.",
                                         "" if node.words or node.args else "extra", command=node.command)
        return node, words, args

    # --- helping with a line ----------------------------------------------------------

    def options(self, line, device, abbreviates="all"):
        """What ? shows for the text before the cursor: (rows of (text, help), words only?)."""
        found = tokens(line)
        partial = ""
        if found and not line[-1:].isspace():
            partial = found.pop().text
        node, _, _ = self._walk(found, device, abbreviates, line[:found[-1].at + len(found[-1].text)] if found else "")
        rows = [(word, node.help.get(word, "")) for word in sorted(node.words)
                if word.startswith(partial.lower()) and word not in node.secret]
        for _, kind, _ in node.args:
            if kind.offers:
                rows += kind.offers(partial, device)
            elif partial:
                try:
                    kind.read([partial], device)
                    rows.append((kind.show, kind.help))
                except BadValue as bad:
                    if bad.incomplete:
                        rows.append((kind.show, kind.help))
            else:
                rows.append((kind.show, kind.help))
        rows = list(dict.fromkeys(rows))
        if not partial and node.command is not None:
            rows.append(("<cr>", ""))
        return rows, bool(partial)

    def complete(self, line, device, abbreviates="all"):
        """The line with its last word finished, when only one thing can be meant."""
        found = tokens(line)
        if not found or line[-1:].isspace():
            return line
        partial = found.pop()
        try:
            node, _, _ = self._walk(found, device, abbreviates,
                                    line[:found[-1].at + len(found[-1].text)] if found else "")
        except Problem:
            return line
        choices = [w for w in node.words if w.startswith(partial.text.lower())]
        for _, kind, _ in node.args:
            if kind.offers:
                choices += [text for text, _ in kind.offers(partial.text, device) if not text.startswith("<")]
        if partial.text.lower() in choices:
            choices = [partial.text.lower()]
        if len(set(choices)) != 1:
            return line
        return f"{line[:partial.at]}{choices[0]} "


def _keyword(node, text, abbreviate):
    """The keyword meant, or a list of candidates when there are none or several."""
    text = text.lower()
    if text in node.words:
        return text
    starts = sorted(w for w in node.words if w.startswith(text)) if abbreviate else []
    return starts[0] if len(starts) == 1 else starts


def _only(node):
    """The command below a node if there is just one, so that an explanation can name it."""
    found, waiting = set(), [node]
    while waiting:
        item = waiting.pop()
        if item.command is not None:
            found.add(item.command.id)
            command = item.command
        waiting += list(item.words.values()) + [n for _, _, n in item.args]
        if len(found) > 1:
            return None
    return command if found else None


def expanded(match, line):
    """The line with its keywords written out in full."""
    words = iter(match.words)
    out, current = [], next(words, None)
    for token in tokens(line):
        if current is not None and current.startswith(token.text.lower()):
            out.append(current)
            current = next(words, None)
        else:
            out.append(token.text)
    return " ".join(out)
