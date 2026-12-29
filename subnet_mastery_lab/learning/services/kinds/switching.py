"""Networking questions from the module banks, as ordinary question types.

Only the question's key is stored. Answers that depend on behaviour ("who
receives this broadcast?", "does this ping succeed?") are worked out by the
simulator each time, so they cannot drift from how the network really behaves.
"""

import random
from functools import lru_cache

from django import forms

from simulator.services import scenes, simulation, vlan
from simulator.services.network import Network

from ...networking import BANK, MODULES
from .. import netdiagram
from .base import Kind, choice_field, text_field


class MultiField(forms.MultipleChoiceField):
    """Several choices, handed on as one short string such as "a,c"."""

    def to_python(self, value):
        items = [value] if isinstance(value, str) else value or []
        return super().to_python([part for item in items for part in str(item).split(",")])

    def clean(self, value):
        return ",".join(sorted(super().clean(value)))

    def prepare_value(self, value):
        return value.split(",") if isinstance(value, str) and value else value or []


@lru_cache(maxsize=None)
def _scene(name):
    return scenes.SCENES[name]()


@lru_cache(maxsize=None)
def _computed(key):
    """(options, right answer) for questions the simulator answers."""
    question = BANK[key]
    document = _scene(question["scene"])
    if question["widget"] == "ping":
        result, _ = simulation.ping(document, None, question["source"], question["target"])
        return ((("yes", "Yes, the ping succeeds"), ("no", "No, it fails")),
                "yes" if result["success"] else "no")
    net = Network(document)
    hosts = [d for d in document["devices"] if net.kind(d["id"]).is_host and d["id"] != question["source"]]
    reached = {device for device, _ in net.reach(question["source"], "Eth0")[0]}
    options = tuple((d["id"], d["name"]) for d in hosts) + (("none", "No other host"),)
    right = sorted(d["id"] for d in hosts if d["id"] in reached) or ["none"]
    return options, ",".join(right)


def _options(key):
    """(value, label) choices in a stable shuffled order, with the right value(s)."""
    question = BANK[key]
    if question["widget"] in ("ping", "reach"):
        return _computed(key)
    right = question["answer"] if question["widget"] == "many" else [question["answer"]]
    labels = list(right) + question["wrong"]
    random.Random(key).shuffle(labels)
    values = {label: chr(ord("a") + n) for n, label in enumerate(labels)}
    return (tuple((values[label], label) for label in labels),
            ",".join(sorted(values[label] for label in right)))


class SwitchingKind(Kind):
    widget = "fields"
    mistake_category = "networking"

    def __init__(self, code):
        self.code = self.topic = code
        self.label = MODULES[code]["title"]

    def _key(self, q):
        return q.params["q"]

    def question(self, q):
        return BANK[self._key(q)]

    def generate(self, difficulty, rng):
        return {"ip": "0.0.0.0", "prefix": 0, "params": {"q": rng.choice(list(MODULES[self.code]["bank"]))}}

    def prompt(self, q):
        return self.question(q)["stem"]

    def fields(self, q):
        key = self._key(q)
        widget = BANK[key]["widget"]
        if widget in ("number", "vlans"):
            label = "Answer" if widget == "number" else "VLAN ID or list"
            return {"answer": text_field(label, **({"inputmode": "numeric"} if widget == "number" else {}))}
        options, _ = _options(key)
        if widget in ("many", "reach"):
            return {"answer": MultiField(label="Choose all that apply", choices=options,
                                         widget=forms.CheckboxSelectMultiple,
                                         error_messages={"required": "Make a choice, or choose “I don't know”."})}
        return {"answer": choice_field("Your answer", options)}

    def expected(self, q):
        key = self._key(q)
        if BANK[key]["widget"] in ("number", "vlans"):
            return {"answer": BANK[key]["answer"]}
        return {"answer": _options(key)[1]}

    def normalise(self, q, name, value):
        widget = self.question(q)["widget"]
        text = str(value).strip()
        if widget == "vlans":
            return vlan.parse_list(text) or text
        if widget == "number":
            return text.replace(",", "").lstrip("0") or "0"
        return text

    def display(self, q, name, value):
        if self.question(q)["widget"] in ("number", "vlans"):
            return str(value)
        labels = dict(_options(self._key(q))[0])
        return "; ".join(labels.get(v, v) for v in str(value).split(",") if v) or "nothing"

    def part_label(self, q, name):
        return "Answer"

    def hint(self, q, mistake):
        module = MODULES[self.code]
        return f"Think about this from {module['title']}: {module['summary'][0]}"

    def solution(self, q):
        return [self.question(q)["why"]]

    def context(self, q):
        question = self.question(q)
        extra = {"question_type": question["type"], "exhibit": question["exhibit"],
                 "module_code": self.code, "module_title": self.label}
        if question["scene"]:
            extra["netdiagram"] = netdiagram.draw(_scene(question["scene"]))
        return extra

    def diagrams(self, q):
        return []


KINDS = [SwitchingKind(code) for code in MODULES]
