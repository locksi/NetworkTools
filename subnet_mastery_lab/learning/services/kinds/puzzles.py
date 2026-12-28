"""Multi-part puzzles: subnet table, block placement and spot-the-error."""

from django import forms

from .. import subnet_engine as engine
from ..question_generator import ADVANCED, BEGINNER, INTERMEDIATE, PREFIXES
from .base import Kind, as_int, as_ip, as_prefix, choice_field, text_field
from .subnets import host_ip

COLUMNS = (
    ("prefix", "CIDR"),
    ("mask", "Subnet mask"),
    ("network", "Network"),
    ("broadcast", "Broadcast"),
    ("first", "First host"),
    ("last", "Last host"),
    ("hosts", "Usable hosts"),
)


def _cell(info, column):
    return {
        "prefix": f"/{info.prefix}",
        "mask": info.mask,
        "network": info.network,
        "broadcast": info.broadcast,
        "first": info.first_usable,
        "last": info.last_usable,
        "hosts": str(info.usable_hosts),
    }[column]


def _disjoint(items):
    """True when no two subnets overlap, so one row can never give away another's answer."""
    spans = sorted(
        (engine.parse_ipv4(i.network), engine.parse_ipv4(i.last_address))
        for i in (engine.calculate(x["ip"], x["prefix"]) for x in items)
    )
    return all(a[1] < b[0] for a, b in zip(spans, spans[1:]))


class SubnetTable(Kind):
    code, label, topic, widget = "table", "Complete the subnet table", "mixed", "table"

    def generate(self, difficulty, rng):
        rows = self._rows(difficulty, rng)
        while not _disjoint(rows):
            rows = self._rows(difficulty, rng)
        return {"ip": rows[0]["ip"], "prefix": rows[0]["prefix"], "params": {"rows": rows}}

    def _rows(self, difficulty, rng):
        count, blanks = {BEGINNER: (2, 2), INTERMEDIATE: (3, 3), ADVANCED: (3, 4)}[difficulty]
        rows = []
        for prefix in rng.sample(PREFIXES[difficulty], count):
            given = rng.choice(("prefix", "mask"))  # the row always states its size one way
            candidates = [c for c, _ in COLUMNS if c != given]
            missing = rng.sample(candidates, blanks)
            while prefix == 30 and {"first", "last"} <= set(missing):  # both of its two hosts
                missing = rng.sample(candidates, blanks)
            while True:  # the host address on screen must not be the answer to a blank
                ip = host_ip(rng, difficulty, prefix)
                if ip not in {_cell(engine.calculate(ip, prefix), c) for c in missing}:
                    break
            rows.append({"ip": ip, "prefix": prefix, "blanks": missing})
        return rows

    def prompt(self, q):
        return "Complete the subnet table. Each row describes the subnet containing its host address."

    def fields(self, q):
        labels = dict(COLUMNS)
        return {
            f"r{i}_{column}": text_field(
                f"Row {i + 1} {labels[column]}", **{"aria-label": f"Row {i + 1} {labels[column]}"})
            for i, row in enumerate(q.params["rows"])
            for column, _ in COLUMNS
            if column in row["blanks"]
        }

    def expected(self, q):
        answers = {}
        for i, row in enumerate(q.params["rows"]):
            info = engine.calculate(row["ip"], row["prefix"])
            for column, _ in COLUMNS:
                if column in row["blanks"]:
                    answers[f"r{i}_{column}"] = _cell(info, column)
        return answers

    def normalise(self, q, name, value):
        column = name.split("_")[1]
        return {"prefix": as_prefix, "hosts": as_int}.get(column, as_ip)(value)

    def mistake(self, q, response):
        wrong = [name.split("_")[1] for name, ok in self.check(q, response).items() if not ok]
        order = {"network": "boundary", "broadcast": "broadcast", "mask": "mask", "prefix": "cidr",
                 "hosts": "hosts", "first": "host_range_mixup", "last": "host_range_mixup"}
        return next((order[c] for c in order if c in wrong), "cidr")

    def table(self, q, form):
        """Rows of cells; a cell holds either a given value or a form field."""
        rows = []
        for i, row in enumerate(q.params["rows"]):
            info = engine.calculate(row["ip"], row["prefix"])
            cells = []
            for column, label in COLUMNS:
                name = f"r{i}_{column}"
                if column in row["blanks"]:
                    cells.append({"label": label, "field": form[name], "name": name})
                else:
                    cells.append({"label": label, "value": _cell(info, column)})
            rows.append({"ip": row["ip"], "cells": cells})
        return {"columns": [label for _, label in COLUMNS], "rows": rows}

    def hint(self, q, mistake):
        return (
            "Start each row by writing its mask and block size. The network address comes next; "
            "every other cell follows from those."
        )

    def solution(self, q):
        steps = []
        for i, row in enumerate(q.params["rows"], start=1):
            info = engine.calculate(row["ip"], row["prefix"])
            steps.append(
                f"Row {i}: /{info.prefix} = {info.mask}, block size {info.block_size}. "
                f"Network {info.network}, hosts {info.first_usable} – {info.last_usable}, "
                f"broadcast {info.broadcast}, {info.usable_hosts} usable."
            )
        return steps

    def diagrams(self, q):
        return [(row["ip"], row["prefix"]) for row in q.params["rows"][:1]]


class ArrangeBlocks(Kind):
    """Place each block on a strip that represents a larger parent network."""

    code, label, topic, widget = "arrange", "Arrange the subnets", "boundaries", "arrange"
    mistake_category = "boundary"

    # difficulty -> list of (parent prefix, cell prefix, allowed piece prefixes, piece count, mixed sizes)
    LAYOUTS = {
        BEGINNER: [(24, 27, (26,), 3, False)],
        INTERMEDIATE: [(24, 28, (27,), 4, False), (24, 28, (28,), 5, False)],
        ADVANCED: [(20, 24, (22, 23, 24), 4, True), (24, 28, (26, 27, 28), 4, True)],
    }

    def generate(self, difficulty, rng):
        parent, cell, sizes, count, mixed = rng.choice(self.LAYOUTS[difficulty])
        base_ip = f"10.{rng.randint(0, 255)}.{rng.randint(0, 255)}.{rng.randint(0, 255)}"
        base = engine.parse_ipv4(engine.calculate(base_ip, parent).network)
        cells = 1 << (cell - parent)
        while True:
            used, pieces = set(), []
            chosen = [rng.choice(sizes) for _ in range(count)]
            if mixed and len(set(chosen)) < 2:
                continue
            for prefix in sorted(chosen):  # largest blocks first, so they always fit
                width = 1 << (cell - prefix)
                starts = [s for s in range(0, cells, width) if not used & set(range(s, s + width))]
                if not starts:
                    break
                start = rng.choice(starts)
                used |= set(range(start, start + width))
                size = 1 << (32 - prefix)
                address = base + start * (1 << (32 - cell)) + rng.randint(1, size - 2)
                pieces.append({"ip": engine.int_to_ip(address), "prefix": prefix})
            if len(pieces) == count:
                break
        rng.shuffle(pieces)
        step = {BEGINNER: 1, INTERMEDIATE: 4, ADVANCED: cells}[difficulty]
        return {"ip": pieces[0]["ip"], "prefix": pieces[0]["prefix"],
                "params": {"base": engine.int_to_ip(base), "parent": parent, "cell": cell,
                           "label_step": step, "pieces": pieces}}

    def prompt(self, q):
        return (f"The strip is {q.params['base']}/{q.params['parent']}. Choose the cell where each "
                "subnet block starts.")

    def _cells(self, q):
        p = q.params
        base = engine.parse_ipv4(p["base"])
        size = 1 << (32 - p["cell"])
        octet = engine.interesting_octet(p["cell"])
        cells = []
        for i in range(1 << (p["cell"] - p["parent"])):
            start = engine.int_to_ip(base + i * size)
            label = "." + start.split(".")[octet] if i % p["label_step"] == 0 else ""
            cells.append({"index": i, "number": i + 1, "label": label})
        return cells

    def fields(self, q):
        choices = [("", "Choose a cell")] + [
            (str(c["index"]), f"Cell {c['number']}" + (f" (starts {c['label']})" if c["label"] else ""))
            for c in self._cells(q)
        ]
        return {
            f"p{i}": choice_field(f"{piece['ip']}/{piece['prefix']}", choices, widget=forms.Select)
            for i, piece in enumerate(q.params["pieces"])
        }

    def expected(self, q):
        p = q.params
        base = engine.parse_ipv4(p["base"])
        size = 1 << (32 - p["cell"])
        return {
            f"p{i}": str((engine.parse_ipv4(engine.calculate(x["ip"], x["prefix"]).network) - base) // size)
            for i, x in enumerate(p["pieces"])
        }

    def display(self, q, name, value):
        return f"cell {int(value) + 1}" if str(value).isdigit() else "not placed"

    def context(self, q):
        cell = q.params["cell"]
        return {
            "cells": self._cells(q),
            "cell_prefix": cell,
            "widths": {f"p{i}": 1 << (cell - x["prefix"]) for i, x in enumerate(q.params["pieces"])},
        }

    def hint(self, q, mistake):
        return (
            "A block can only start at a multiple of its own size. Work out each block's network "
            "address first, then count how many cells into the strip that is."
        )

    def solution(self, q):
        steps = [f"Each cell is one /{q.params['cell']} ({1 << (32 - q.params['cell'])} addresses)."]
        for name, index in self.expected(q).items():
            piece = q.params["pieces"][int(name[1:])]
            info = engine.calculate(piece["ip"], piece["prefix"])
            width = 1 << (q.params["cell"] - piece["prefix"])
            steps.append(
                f"{piece['ip']}/{piece['prefix']} spans {info.network} – {info.last_address}: "
                f"it starts at cell {int(index) + 1} and covers {width} cell(s)."
            )
        return steps

    def diagrams(self, q):
        return []


class SpotError(Kind):
    """Several statements about subnets, exactly one of which is false."""

    code, label, topic, widget = "spot", "Spot the incorrect subnet", "mixed", "spot"
    TYPES = ("network", "broadcast", "block_size", "host", "mask", "hosts")
    CATEGORY = {"network": "boundary", "broadcast": "broadcast", "block_size": "block_size",
                "host": "host_range_mixup", "mask": "mask", "hosts": "hosts"}

    @staticmethod
    def truth(s):
        """The correct value for a statement (for 'host', whether the claim holds)."""
        info = engine.calculate(s["ip"], s["prefix"])
        if s["type"] == "host":
            claimed = engine.parse_ipv4(s["claimed"])
            return (engine.parse_ipv4(info.first_usable) <= claimed <= engine.parse_ipv4(info.last_usable))
        return {"network": info.network, "broadcast": info.broadcast, "block_size": str(info.block_size),
                "mask": info.mask, "hosts": str(info.usable_hosts)}[s["type"]]

    @classmethod
    def holds(cls, s):
        truth = cls.truth(s)
        return truth if s["type"] == "host" else truth == s["claimed"]

    def _statement(self, kind, ip, prefix, wrong, rng):
        info = engine.calculate(ip, prefix)
        s = {"type": kind, "ip": ip, "prefix": prefix, "claimed": ""}
        if kind == "host":
            s["claimed"] = rng.choice((info.network, info.broadcast) if wrong
                                      else (info.first_usable, info.last_usable))
            return s
        s["claimed"] = self.truth(s)
        if wrong:
            other = engine.calculate(ip, prefix - 1)
            if kind == "network":
                options = [other.network, info.first_usable,
                           engine.int_to_ip(engine.parse_ipv4(info.network) + info.total_addresses // 2)]
            elif kind == "broadcast":
                options = [other.broadcast, info.last_usable,
                           engine.int_to_ip(engine.parse_ipv4(info.broadcast) + 1)]
            elif kind == "block_size":
                options = [str(info.block_size * 2), str(max(1, info.block_size // 2))]
            elif kind == "mask":
                options = [other.mask, engine.subnet_mask(prefix + 1)]
            else:
                options = [str(info.total_addresses), str(other.usable_hosts)]
            s["claimed"] = rng.choice([o for o in options if o != self.truth(s)])
        return s

    def generate(self, difficulty, rng):
        statements = self._statements(difficulty, rng)
        while not _disjoint(statements):
            statements = self._statements(difficulty, rng)
        return {"ip": statements[0]["ip"], "prefix": statements[0]["prefix"],
                "params": {"statements": statements}}

    def _statements(self, difficulty, rng):
        count = {BEGINNER: 3, INTERMEDIATE: 4, ADVANCED: 5}[difficulty]
        prefixes = rng.sample(PREFIXES[difficulty], count)
        wrong = rng.randrange(count)
        statements = []
        for index, prefix in enumerate(prefixes):
            types = [t for t in self.TYPES if prefix % 8 or t != "block_size"]
            statements.append(self._statement(
                rng.choice(types), host_ip(rng, difficulty, prefix), prefix, index == wrong, rng))
        return statements

    def prompt(self, q):
        return "One of these statements is wrong. Find it and give the correct value."

    def sentence(self, s):
        ip, p, claimed = s["ip"], s["prefix"], s["claimed"]
        octet = engine.ORDINALS[engine.interesting_octet(p)]
        return {
            "network": f"The network address of {ip}/{p} is {claimed}.",
            "broadcast": f"The broadcast address of the subnet containing {ip}/{p} is {claimed}.",
            "block_size": f"The block size of /{p} in the {octet} octet is {claimed}.",
            "host": f"{claimed} is a usable host in the same subnet as {ip}/{p}.",
            "mask": f"The subnet mask for /{p} is {claimed}.",
            "hosts": f"A /{p} subnet has {claimed} usable hosts.",
        }[s["type"]]

    def fields(self, q):
        return {
            "pick": choice_field("The wrong statement", [
                (str(i), self.sentence(s)) for i, s in enumerate(q.params["statements"])]),
            "fix": text_field("Correct value (for a host statement, any usable host of that subnet)"),
        }

    def _wrong(self, q):
        return next((i, s) for i, s in enumerate(q.params["statements"]) if not self.holds(s))

    def expected(self, q):
        index, s = self._wrong(q)
        fix = engine.calculate(s["ip"], s["prefix"]).first_usable if s["type"] == "host" else self.truth(s)
        return {"pick": str(index), "fix": fix}

    def check(self, q, response):
        index, s = self._wrong(q)
        picked = str(response.get("pick", "")) == str(index)
        value = response.get("fix", "")
        if s["type"] == "host":
            address = as_ip(value)
            fixed = address is not None and self.truth({**s, "claimed": address})
        else:
            parse = as_int if s["type"] in ("block_size", "hosts") else as_ip
            fixed = parse(value) == self.truth(s)
        return {"pick": picked, "fix": fixed}

    def mistake(self, q, response):
        return self.CATEGORY[self._wrong(q)[1]["type"]]

    def part_label(self, q, name):
        return {"pick": "Wrong statement", "fix": "Correction"}[name]

    def display(self, q, name, value):
        if name == "pick" and str(value).isdigit():
            return f"statement {int(value) + 1}"
        return str(value)

    def hint(self, q, mistake):
        return (
            "Check each statement independently. Boundaries must be multiples of the block size, "
            "and the network and broadcast addresses are never hosts."
        )

    def solution(self, q):
        index, s = self._wrong(q)
        info = engine.calculate(s["ip"], s["prefix"])
        fix = (f"any address from {info.first_usable} to {info.last_usable}" if s["type"] == "host"
               else self.truth(s))
        return [
            f"Statement {index + 1} is wrong: “{self.sentence(s)}”",
            f"For {s['ip']}/{s['prefix']}: mask {info.mask}, block size {info.block_size}, "
            f"network {info.network}, broadcast {info.broadcast}, {info.usable_hosts} usable hosts.",
            f"The correct value is {fix}.",
        ]

    def diagrams(self, q):
        _, s = self._wrong(q)
        return [(s["ip"], s["prefix"])]


KINDS = (SubnetTable(), ArrangeBlocks(), SpotError())
