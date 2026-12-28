"""The interface every question type implements.

A question (``q``) is anything with ``qtype``, ``ip``, ``prefix``,
``hosts_needed`` and ``params`` attributes, normally a QuestionAttempt. Only
those parameters are stored; expected answers are recomputed by the subnet
engine every time, and templates receive nothing from ``expected`` until the
question is closed.
"""

import json

from django import forms

from .. import subnet_engine as engine

TEXT_ATTRS = {"autocomplete": "off", "autocapitalize": "off", "spellcheck": "false"}


def text_field(label, **attrs):
    return forms.CharField(
        label=label, max_length=40, widget=forms.TextInput(attrs={**TEXT_ATTRS, **attrs}),
        error_messages={"required": "Fill this in, or choose “I don't know”."},
    )


def choice_field(label, choices, widget=forms.RadioSelect):
    return forms.ChoiceField(
        label=label, choices=choices, widget=widget,
        error_messages={"required": "Make a choice, or choose “I don't know”."},
    )


def as_ip(value):
    try:
        return engine.int_to_ip(engine.parse_ipv4(str(value)))
    except engine.SubnetError:
        return None


def as_int(value):
    text = str(value).strip().replace(",", "")
    return str(int(text)) if text.isascii() and text.isdigit() and len(text) <= 12 else None


def as_prefix(value):
    try:
        return f"/{engine.parse_prefix(value)}"
    except engine.SubnetError:
        return None


class Kind:
    code = ""
    label = ""
    topic = ""
    widget = "fields"  # which template partial draws the inputs
    mistake_category = "cidr"

    def generate(self, difficulty, rng):
        """Return {"ip", "prefix", "params"} and optionally "hosts_needed"."""
        raise NotImplementedError

    def prompt(self, q):
        raise NotImplementedError

    def fields(self, q):
        """Ordered {name: forms.Field} for the answer form."""
        raise NotImplementedError

    def expected(self, q):
        """{part name: canonical correct value}."""
        raise NotImplementedError

    def normalise(self, q, name, value):
        return str(value).strip().lower()

    def check(self, q, response):
        """{part name: bool}; each entry is graded on its own."""
        expected = self.expected(q)
        return {
            name: self.normalise(q, name, response.get(name, "")) == value
            for name, value in expected.items()
        }

    def is_correct(self, q, response):
        return all(self.check(q, response).values())

    def mistake(self, q, response):
        return self.mistake_category

    def hint(self, q, mistake):
        return "Work through the method one step at a time."

    def solution(self, q):
        raise NotImplementedError

    def part_label(self, q, name):
        field = self.fields(q)[name]
        return field.label or name

    def display(self, q, name, value):
        """A submitted or expected value as the learner should read it."""
        field = self.fields(q)[name]
        choices = dict(getattr(field, "choices", []) or [])
        return str(choices.get(str(value), value))

    def answer_text(self, q):
        return "; ".join(
            f"{self.part_label(q, name)}: {self.display(q, name, value)}"
            for name, value in self.expected(q).items()
        )

    def build_form(self, q, data=None, initial=None):
        form_class = type("KindForm", (forms.Form,), dict(self.fields(q)))
        return form_class(data, initial=initial) if data is not None else form_class(initial=initial)

    def context(self, q):
        """Extra template data for drawing the question. Must not reveal answers."""
        return {}

    def diagrams(self, q):
        """(ip, prefix) pairs to draw with the solution."""
        return [(q.ip, q.prefix)]

    def key(self, q):
        return (self.code, q.ip, q.prefix, json.dumps(q.params, sort_keys=True))
