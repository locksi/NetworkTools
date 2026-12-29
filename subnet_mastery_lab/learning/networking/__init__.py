"""The switching modules: content, question bank and lookup."""

from . import part1, part2, part3


def _build():
    modules = {}
    for number, module in enumerate(part1.MODULES + part2.MODULES + part3.MODULES, start=1):
        code = f"net{number:02d}"
        bank = {f"{code}-{n:02d}": question for n, question in enumerate(module["bank"], start=1)}
        modules[code] = {**module, "code": code, "number": number, "bank": bank,
                         "requires_codes": [f"net{n:02d}" for n in module["requires"]]}
    return modules


MODULES = _build()
BANK = {key: question for module in MODULES.values() for key, question in module["bank"].items()}
TOPICS = {code: module["title"] for code, module in MODULES.items()}
