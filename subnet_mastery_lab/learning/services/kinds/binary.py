"""Binary and IPv4 foundation exercises."""

from django import forms

from .. import subnet_engine as engine
from ..question_generator import ADVANCED, BEGINNER, INTERMEDIATE, PREFIXES
from .base import Kind, as_int, choice_field, text_field

PLACES = (128, 64, 32, 16, 8, 4, 2, 1)
MASK_OCTETS = (128, 192, 224, 240, 248, 252, 254, 255)


def _sum_text(value):
    parts = [str(p) for p in PLACES if value & p]
    return " + ".join(parts) if parts else "0"


def _octet_value(difficulty, rng):
    if difficulty == BEGINNER:  # at most three 1 bits, or a familiar mask value
        if rng.random() < 0.25:
            return rng.choice(MASK_OCTETS)
        return sum(rng.sample(PLACES, rng.randint(1, 3)))
    if difficulty == INTERMEDIATE:
        return rng.randint(1, 255)
    while True:
        value = rng.randint(65, 254)
        if bin(value).count("1") >= 4:
            return value


def _private_ip(rng):
    return f"{rng.choice(('10', '172', '192'))}.{rng.randint(0, 255)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}"


class BinaryKind(Kind):
    topic = "binary"
    mistake_category = "binary"

    def hint(self, q, mistake):
        if mistake == "format":
            return "Use only 0 and 1, eight digits for each octet."
        return (
            "Use the place values 128, 64, 32, 16, 8, 4, 2, 1. Going left to right, take a place "
            "if it still fits into what is left of the number."
        )


class DecimalToBinary(BinaryKind):
    code, label, widget = "dec2bin", "Decimal to binary", "bits"

    def generate(self, difficulty, rng):
        return {"ip": _private_ip(rng), "prefix": 24,
                "params": {"value": _octet_value(difficulty, rng), "places": difficulty == BEGINNER}}

    def prompt(self, q):
        return f"Set the eight bits that make the decimal number {q.params['value']}."

    def fields(self, q):
        return {f"b{p}": forms.BooleanField(required=False, label=str(p)) for p in PLACES}

    def context(self, q):
        return {"show_places": q.params["places"]}

    def expected(self, q):
        return {f"b{p}": bool(q.params["value"] & p) for p in PLACES}

    def normalise(self, q, name, value):
        return value in (True, "on", "True")

    def part_label(self, q, name):
        return f"Bit worth {name[1:]}"

    def display(self, q, name, value):
        return "1" if value in (True, "on", "True") else "0"

    def answer_text(self, q):
        return engine.octet_to_binary(q.params["value"])

    def solution(self, q):
        value = q.params["value"]
        steps, left = [], value
        for place in PLACES:
            if place <= left:
                steps.append(f"{place} fits into {left}: bit is 1, leaving {left - place}.")
                left -= place
            else:
                steps.append(f"{place} does not fit into {left}: bit is 0.")
        steps.append(f"Check: {_sum_text(value)} = {value}, so {value} = {engine.octet_to_binary(value)}.")
        return steps

    def diagrams(self, q):
        return []


class BinaryToDecimal(BinaryKind):
    code, label = "bin2dec", "Binary to decimal"

    def generate(self, difficulty, rng):
        return {"ip": _private_ip(rng), "prefix": 24,
                "params": {"value": _octet_value(difficulty, rng), "places": difficulty == BEGINNER}}

    def prompt(self, q):
        return f"What decimal number is the octet {engine.octet_to_binary(q.params['value'])}?"

    def fields(self, q):
        return {"answer": text_field("Decimal value", inputmode="numeric")}

    def context(self, q):
        if not q.params["places"]:
            return {}
        return {"place_table": list(zip(PLACES, engine.octet_to_binary(q.params["value"])))}

    def expected(self, q):
        return {"answer": str(q.params["value"])}

    def normalise(self, q, name, value):
        return as_int(value)

    def solution(self, q):
        value = q.params["value"]
        return [
            "Write the place values above the bits: 128 64 32 16 8 4 2 1.",
            f"Add the places that have a 1: {_sum_text(value)} = {value}.",
        ]

    def diagrams(self, q):
        return []


class PlaceValue(BinaryKind):
    code, label = "place_value", "Binary place values"

    def generate(self, difficulty, rng):
        return {"ip": _private_ip(rng), "prefix": 24,
                "params": {"position": rng.randint(1, 8), "reverse": rng.random() < 0.5}}

    def prompt(self, q):
        position = q.params["position"]
        if q.params["reverse"]:
            return f"Counting from the left of an octet, which bit position (1–8) is worth {PLACES[position - 1]}?"
        return f"What is bit number {position}, counting from the left of an octet, worth?"

    def fields(self, q):
        return {"answer": text_field("Number", inputmode="numeric")}

    def expected(self, q):
        position = q.params["position"]
        return {"answer": str(position if q.params["reverse"] else PLACES[position - 1])}

    def normalise(self, q, name, value):
        return as_int(value)

    def hint(self, q, mistake):
        return "The leftmost bit has the largest value, and each step to the right halves it."

    def solution(self, q):
        position = q.params["position"]
        return [
            "From the left the eight places are 128, 64, 32, 16, 8, 4, 2, 1.",
            f"Position {position} is worth {PLACES[position - 1]}.",
        ]

    def diagrams(self, q):
        return []


class AddressToBinary(BinaryKind):
    code, label = "ip2bin", "IPv4 address to binary"

    def generate(self, difficulty, rng):
        if difficulty == BEGINNER:
            octets = [rng.choice((192, 10, 172)), rng.choice((168, 0, 16))]
            octets += [_octet_value(BEGINNER, rng) for _ in range(2)]
        else:
            octets = [_octet_value(difficulty, rng) for _ in range(4)]
        return {"ip": ".".join(map(str, octets)), "prefix": 24, "params": {}}

    def prompt(self, q):
        return f"Write {q.ip} in binary, one octet per box."

    def fields(self, q):
        return {f"o{i}": text_field(f"Octet {i}", inputmode="numeric", maxlength="8") for i in range(1, 5)}

    def expected(self, q):
        bits = engine.ip_to_binary(q.ip).split(".")
        return {f"o{i}": bits[i - 1] for i in range(1, 5)}

    def normalise(self, q, name, value):
        text = str(value).strip()
        return text if len(text) == 8 and not set(text) - {"0", "1"} else None

    def mistake(self, q, response):
        unreadable = any(self.normalise(q, n, response.get(n, "")) is None for n in self.expected(q))
        return "format" if unreadable else "binary"

    def answer_text(self, q):
        return engine.ip_to_binary(q.ip)

    def solution(self, q):
        return [
            f"Octet {i}: {int(o)} = {_sum_text(int(o))} → {engine.octet_to_binary(int(o))}."
            for i, o in enumerate(q.ip.split("."), start=1)
        ]


class BitSplit(Kind):
    code, label, topic = "split", "Network and host bits", "cidr"
    mistake_category = "host_bits"

    def generate(self, difficulty, rng):
        pool = [p for p in PREFIXES[difficulty] if p % 8]
        return {"ip": _private_ip(rng), "prefix": rng.choice(pool), "params": {}}

    def _octet(self, q):
        return engine.ORDINALS[engine.interesting_octet(q.prefix)]

    def prompt(self, q):
        return f"In {q.ip}/{q.prefix}, how many bits of the {self._octet(q)} octet are network bits, and how many are host bits?"

    def fields(self, q):
        return {"net": text_field("Network bits in that octet", inputmode="numeric"),
                "host": text_field("Host bits in that octet", inputmode="numeric")}

    def expected(self, q):
        net = q.prefix - 8 * engine.interesting_octet(q.prefix)
        return {"net": str(net), "host": str(8 - net)}

    def normalise(self, q, name, value):
        return as_int(value)

    def hint(self, q, mistake):
        return "Count off the prefix 8 bits at a time: each full 8 uses up one whole octet."

    def solution(self, q):
        whole = engine.interesting_octet(q.prefix)
        net = q.prefix - 8 * whole
        return [
            f"The octets before the {self._octet(q)} use {whole} × 8 = {8 * whole} of the {q.prefix} network bits.",
            f"{q.prefix} − {8 * whole} = {net} network bits fall in the {self._octet(q)} octet.",
            f"An octet has 8 bits, so 8 − {net} = {8 - net} are host bits.",
        ]


class ValidAddress(Kind):
    code, label, topic, widget = "valid_ip", "Valid IPv4 addresses", "binary", "choice"
    mistake_category = "format"

    def generate(self, difficulty, rng):
        options = [_private_ip(rng) for _ in range(3)]
        parts = _private_ip(rng).split(".")
        flaw = rng.choice(("high", "short", "long"))
        if flaw == "high":
            parts[rng.randrange(4)] = str(rng.randint(256, 299))
        elif flaw == "short":
            parts.pop()
        else:
            parts.append(str(rng.randint(1, 254)))
        options.insert(rng.randrange(4), ".".join(parts))
        return {"ip": options[0] if engine_valid(options[0]) else options[1], "prefix": 24,
                "params": {"options": options}}

    def prompt(self, q):
        return "Which one of these is NOT a valid IPv4 address?"

    def fields(self, q):
        return {"answer": choice_field("Addresses", [(str(i), o) for i, o in enumerate(q.params["options"])])}

    def expected(self, q):
        return {"answer": next(str(i) for i, o in enumerate(q.params["options"]) if not engine_valid(o))}

    def hint(self, q, mistake):
        return "Check two things: exactly four numbers, and each number from 0 to 255."

    def solution(self, q):
        bad = next(o for o in q.params["options"] if not engine_valid(o))
        return [
            "An IPv4 address is 32 bits, written as four 8-bit octets.",
            "Each octet therefore holds a value from 0 to 255.",
            f"{bad} breaks that rule.",
        ]

    def diagrams(self, q):
        return []


def engine_valid(text):
    try:
        engine.parse_ipv4(text)
    except engine.SubnetError:
        return False
    return True


KINDS = (DecimalToBinary(), BinaryToDecimal(), PlaceValue(), AddressToBinary(), BitSplit(), ValidAddress())
