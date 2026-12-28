"""The Milestone 1 question types, wrapped in the common interface."""

from ...forms import AnswerForm
from .. import answer_validator as validator
from .. import question_generator as generator
from .base import Kind


class CoreKind(Kind):
    widget = "single"

    def __init__(self, code):
        self.code = code
        self.topic, self.label = generator.QTYPES[code]

    def generate(self, difficulty, rng):
        q = generator.generate(self.code, difficulty, rng)
        return {"ip": q.ip, "prefix": q.prefix, "hosts_needed": q.hosts_needed, "params": {}}

    def prompt(self, q):
        return validator.prompt(q)

    def build_form(self, q, data=None, initial=None):
        return AnswerForm(data, initial=initial) if data is not None else AnswerForm(initial=initial)

    def fields(self, q):
        return AnswerForm.base_fields

    def expected(self, q):
        return {"answer": validator.correct_answer(q)}

    def normalise(self, q, name, value):
        return validator.normalise(q.qtype, value)

    def mistake(self, q, response):
        return validator.classify_mistake(q, response.get("answer", ""))

    def hint(self, q, mistake):
        return validator.hint(q, mistake)

    def solution(self, q):
        return validator.worked_solution(q)

    def answer_text(self, q):
        return validator.correct_answer(q)

    def part_label(self, q, name):
        return "Your answer"

    def display(self, q, name, value):
        return str(value)

    def context(self, q):
        return {"answer_format": validator.answer_format(q.qtype)}

    def key(self, q):
        return generator.Question(q.qtype, q.ip, q.prefix, "", q.hosts_needed).key
