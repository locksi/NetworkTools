"""A command line in the style of Cisco IOS, for the simulated switches and routers.

The syntax, prompts, messages and output formats follow IOS closely enough to carry
over to real equipment. What the commands do is decided by ``simulator.services``.
"""

import re
from functools import partial
from types import MappingProxyType

from ...services.network import DISABLED, UP, Network
from .. import executor, grammar, names, outcomes, registry

EXEC, PRIV, CONFIG = "exec", "priv", "config"
IF, RANGE, SUBIF, VLAN = "config-if", "config-if-range", "config-subif", "config-vlan"
INTERFACE_MODES = (IF, RANGE, SUBIF)
CONFIG_MODES = (CONFIG, IF, RANGE, SUBIF, VLAN)
SHOW = (EXEC, PRIV)
SWITCHES, MULTILAYER, ROUTERS = ("switch", "l3switch"), ("l3switch",), ("router",)
ROUTING = ("router", "l3switch")

ENTER = "enable, then configure terminal"
PROFILE = registry.add_profile(registry.Profile(
    code="ios", title="IOS-style command line", vendor="Cisco IOS style", start=EXEC, questions=True,
    modes=MappingProxyType({m.code: m for m in (
        registry.Mode(EXEC, "user EXEC mode", "{name}>", "this is where a session starts"),
        registry.Mode(PRIV, "privileged EXEC mode", "{name}#", "enable"),
        registry.Mode(CONFIG, "global configuration mode", "{name}(config)#", ENTER),
        registry.Mode(IF, "interface configuration mode", "{name}(config-if)#",
                      f"{ENTER}, then interface and its name", CONFIG),
        registry.Mode(RANGE, "interface range configuration mode", "{name}(config-if-range)#",
                      f"{ENTER}, then interface range and the ports", CONFIG),
        registry.Mode(SUBIF, "subinterface configuration mode", "{name}(config-subif)#",
                      f"{ENTER}, then interface and a name such as gi0/0.10", CONFIG),
        registry.Mode(VLAN, "VLAN configuration mode", "{name}(config-vlan)#", f"{ENTER}, then vlan and its number",
                      CONFIG),
    )})))

ios = partial(registry.command, profile="ios")

INVALID = "% Invalid input detected at '^' marker."
INCOMPLETE = "% Incomplete command."


class Ios(executor.Shell):
    def banner(self, device):
        return ["", f"{names.hostname(device)} con0 is now available", "", "Press RETURN to get started.", ""]

    def check(self, session, device):
        """The editor may have removed what this terminal was configuring."""
        have = {i["name"] for i in device["interfaces"]}
        have |= {f"{s['parent']}.{s['number']}" for s in device.get("subinterfaces", [])}
        have |= {f"Vlan{s['vlan']}" for s in device.get("svis", [])}
        have |= {f"Po{c['id']}" for c in device.get("port_channels", [])}
        if session.mode in INTERFACE_MODES:
            session.targets = [t for t in session.targets if t in have]
        elif session.mode == VLAN:
            known = {str(v["id"]) for v in device.get("vlans", [])}
            session.targets = [t for t in session.targets if t in known]
        if session.mode in INTERFACE_MODES + (VLAN,) and not session.targets:
            session.enter(CONFIG)

    # --- understanding a line ---------------------------------------------------------
    def _here(self, session, line):
        """(mode, line): ``do`` runs the rest of the line in privileged EXEC mode. Columns are kept."""
        found = grammar.tokens(line)
        if session.mode in CONFIG_MODES and found and found[0].text.lower() == "do" and (
                len(found) > 1 or line[-1:].isspace()):
            end = found[0].at + 2
            return PRIV, " " * end + line[end:]
        return session.mode, line

    def bare(self, session, line):
        return self._here(session, line.partition("|")[0])[1]

    def parse(self, session, device, line):
        text, shaped = _shape(line)
        mode, text = self._here(session, text)
        try:
            return self.tree(mode, device).match(text, device), shaped
        except grammar.Problem as problem:
            below = self.profile.modes[mode].falls_back
            if not below:
                raise
            first = problem
        try:
            match = self.tree(below, device).match(text, device)
        except grammar.Problem as problem:
            # Report whichever reading got further.
            clearer = problem.at > first.at or problem.at == first.at and first.kind == "invalid"
            raise (problem if clearer else first) from None
        session.enter(below)        # as IOS does, a global command leaves the submode
        return match, shaped

    def help(self, session, device, line):
        mode, text = self._here(session, line)
        rows, partial_word = self.tree(mode, device).options(text, device)
        if not rows and self.profile.modes[mode].falls_back:
            rows, partial_word = self.tree(self.profile.modes[mode].falls_back, device).options(text, device)
        if not rows:
            return ["% Unrecognized command"]
        if partial_word and len(rows) > 1 or partial_word and not rows[0][1]:
            return _across([text for text, _ in rows])
        return executor.two_columns(rows)

    def complete(self, session, device, line):
        mode, text = self._here(session, line)
        done = self.tree(mode, device).complete(text, device)
        if done == text and self.profile.modes[mode].falls_back:
            done = self.tree(self.profile.modes[mode].falls_back, device).complete(text, device)
        return line if done == text else line[:len(line) - len(line.lstrip())] + done.lstrip() if mode == session.mode \
            else line[:len(text) - len(text.lstrip())] + done.lstrip()

    def reject(self, session, device, line, problem):
        if problem.kind == "ambiguous":
            return [f'% Ambiguous command:  "{line.strip()}"']
        if problem.kind == "incomplete":
            return [INCOMPLETE, ""]
        column = problem.at + _agreed(problem.token, problem.near)
        return [" " * (len(self.prompt(session, device)) + column) + "^", INVALID, ""]

    # --- after a change -----------------------------------------------------------------
    def settle(self, ctx, before):
        """Messages about interfaces that went up or down, as the console shows them."""
        document = dict(ctx.document, devices=[before if d["id"] == before["id"] else d
                                               for d in ctx.document["devices"]])
        old, new, device = Network(document), ctx.net, ctx.session.device
        for name in [i["name"] for i in before["interfaces"]]:
            was, now = old.state(device, name), new.state(device, name)
            if was == now:
                continue
            if now == DISABLED:
                ctx.log(f"%LINK-5-CHANGED: Interface {names.long(name)}, changed state to administratively down")
            elif UP in (was, now) or was == DISABLED:
                ctx.log(f"%LINK-3-UPDOWN: Interface {names.long(name)}, changed state to "
                        f"{'up' if now == UP else 'down'}")
            if UP in (was, now):
                _line_protocol(ctx, name, now == UP)
        channels = [{name: info["up"] for (d, name), info in getattr(view, "channels", {}).items() if d == device}
                    for view in (old, new)]
        logical = [{n: view.l3_up(device, n) for n, i in view.l3(device).items() if i["kind"] != "phys"}
                   for view in (old, new)]
        for was, now in (channels, logical):
            for name in sorted(set(was) | set(now), key=natural):
                if was.get(name, False) != now.get(name, False):
                    _line_protocol(ctx, name, now.get(name, False))


def _line_protocol(ctx, name, up):
    ctx.log(f"%LINEPROTO-5-UPDOWN: Line protocol on Interface {names.long(name)}, changed state to "
            f"{'up' if up else 'down'}")


def natural(name):
    """Sort Port2 before Port10."""
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", str(name))]


def _agreed(token, words):
    """How many letters of a wrong word still matched something; the marker goes after them."""
    token = token.lower()
    return max((next((i for i, (a, b) in enumerate(zip(token, w)) if a != b), min(len(token), len(w)))
                for w in words), default=0) if token and not token[0].isdigit() else 0


def _across(words, width=78):
    """Possible words in columns, as IOS lists them for a partial word."""
    cell = max(len(w) for w in words) + 2
    each = max(1, width // cell)
    return ["".join(f"{w:<{cell}}" for w in words[i:i + each]).rstrip() for i in range(0, len(words), each)]


def _shape(line):
    """Split off an output filter: | include, exclude, begin or section."""
    command, bar, rest = line.partition("|")
    if not bar or not command.strip().lower().startswith(("sh", "do sh")):
        return line, None
    kind, _, text = rest.strip().partition(" ")
    at = len(command) + 2
    choice = [k for k in ("include", "exclude", "begin", "section") if kind and k.startswith(kind.lower())]
    if not kind:
        raise grammar.Problem("incomplete", len(line), near=("begin", "exclude", "include", "section"))
    if len(choice) != 1:
        raise grammar.Problem("invalid", at, kind, ("begin", "exclude", "include", "section"))
    if not text.strip():
        raise grammar.Problem("incomplete", len(line), reason=f"Say what to {choice[0]}.")
    wanted = text.strip()

    def apply(lines):
        if choice[0] == "include":
            return [x for x in lines if wanted in x]
        if choice[0] == "exclude":
            return [x for x in lines if wanted not in x]
        if choice[0] == "begin":
            return lines[next((i for i, x in enumerate(lines) if wanted in x), len(lines)):]
        kept, inside = [], False
        for x in lines:
            inside = wanted in x if x[:1] != " " else inside
            if inside:
                kept.append(x)
        return kept
    return command, apply


def column(rows, widths):
    """Fixed columns separated by one space, as show commands print them."""
    return [" ".join(f"{str(cell):<{width}}" for cell, width in zip(row, widths)).rstrip() for row in rows]


def cisco_mac(mac):
    digits = mac.replace(":", "")
    return ".".join(digits[i:i + 4] for i in range(0, 12, 4))


executor.SHELLS["ios"] = Ios(PROFILE)

from . import diagnostics, files, general, interfaces, routing, spanning, switching, tables  # noqa: E402,F401  isort:skip
