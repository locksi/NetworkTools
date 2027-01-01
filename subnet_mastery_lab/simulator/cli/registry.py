"""What every command line understands, declared in one place.

A profile is one vendor's command line. A command belongs to one profile and states
its syntax, where it is available, what runs it and what the reference says about it.
Adding Dell OS10, Junos or RouterOS means adding a profile with commands of its own:
the grammar, sessions, documentation and grading do not change.
"""

from dataclasses import dataclass, field
from functools import lru_cache
from types import MappingProxyType

from ..services.devices import DEVICE_TYPES
from . import grammar

GROUPS = ("General", "Interfaces", "Switching", "Routing", "Spanning Tree", "EtherChannel", "Diagnostics",
          "Configuration files", "Addresses", "Host tools")


@dataclass(frozen=True)
class Mode:
    """A mode of a command line, such as interface configuration."""
    code: str
    title: str
    prompt: str                 # with {name} for the hostname
    enter: str = ""             # how to get here, for the reference and for explanations
    falls_back: str = ""        # the mode whose commands also work here, as in IOS submodes


@dataclass(frozen=True)
class Profile:
    code: str
    title: str
    vendor: str
    modes: MappingProxyType
    start: str                          # the mode a new session begins in
    abbreviates: str = "all"            # "all", "options" (not the first word) or "none"
    questions: bool = False             # ? asks for help
    help_note: str = ""
    # Vendor wording, filled in by the profile's own module.
    errors: object = None
    hooks: object = None


@dataclass(frozen=True)
class Command:
    id: str                             # "ios.switchport.access.vlan"
    profile: str
    syntax: tuple                       # one or more patterns, see grammar.py
    no: tuple                           # patterns after the word "no"
    modes: tuple
    devices: tuple                      # device type codes
    handler: object
    args: MappingProxyType              # placeholder name -> grammar.Arg
    words: MappingProxyType             # keyword -> what ? says about it
    group: str
    summary: str
    kind: str                           # "config", "show", "exec" or "session"
    details: str = ""
    objective: str = ""                 # what practising it teaches
    examples: tuple = ()                # (line, what it does)
    mistakes: tuple = ()                # (what goes wrong, why and what to do)
    verify: tuple = ()                  # lines that show the effect
    topics: tuple = ()                  # learning modules
    lab: str = ""                       # where to try it
    explain: object = None              # (ctx, match) -> sentences about this device, now
    checks: bool = False                # running it is a way of verifying work
    hidden: bool = False                # works, but is left out of ? and the reference

    @property
    def anchor(self):
        return self.id.replace(".", "-")

    @property
    def usage(self):
        """Every form, as the reference prints it."""
        return tuple(self.syntax) + tuple(f"no {form}" for form in self.no)


PROFILES, COMMANDS = {}, {}


def add_profile(profile):
    PROFILES[profile.code] = profile
    return profile


def _tuple(value):
    return (value,) if isinstance(value, str) else tuple(value or ())


def command(code, syntax, *, modes, group, summary, profile, devices=(), no=(), args=None, words=None,
            kind="config", **about):
    """Register the decorated function as the handler of a command."""
    def register(handler):
        identifier = f"{profile}.{code}"
        if identifier in COMMANDS:
            raise ValueError(f"{identifier} is registered twice")
        chosen = _tuple(devices) or tuple(t.code for t in DEVICE_TYPES.values() if profile in shells(t))
        COMMANDS[identifier] = Command(
            id=identifier, profile=profile, syntax=_tuple(syntax), no=_tuple(no), modes=_tuple(modes),
            devices=chosen, handler=handler, args=MappingProxyType(dict(args or {})),
            words=MappingProxyType(dict(words or {})), group=group, summary=summary, kind=kind,
            **{key: tuple(value) if isinstance(value, list) else value for key, value in about.items()})
        return handler
    return register


def shells(kind):
    """The command lines a device type can have."""
    return ("windows", "linux") if kind.is_host else (kind.shell,)


def shell_of(device):
    return device.get("os") or DEVICE_TYPES[device["type"]].shell


@lru_cache(maxsize=None)
def tree(profile, mode, device_type):
    """Everything that can be typed in one mode of one kind of device, as a keyword tree."""
    return grammar.Tree(c for c in COMMANDS.values()
                        if c.profile == profile and mode in c.modes and device_type in c.devices)


def check():
    """Fail at start-up, not in front of a learner, if the registry is inconsistent."""
    for item in COMMANDS.values():
        profile = PROFILES[item.profile]
        unknown = [m for m in item.modes if m not in profile.modes] + [
            d for d in item.devices if d not in DEVICE_TYPES] + ([item.group] if item.group not in GROUPS else [])
        if unknown:
            raise ValueError(f"{item.id}: unknown {unknown}")
        for form in item.syntax + item.no:
            missing = grammar.placeholders(form) - set(item.args)
            if missing:
                raise ValueError(f"{item.id}: no argument type for {sorted(missing)}")


def reference(profile=None):
    """Commands for the reference pages, in registration order."""
    return [c for c in COMMANDS.values() if not c.hidden and profile in (None, c.profile)]
