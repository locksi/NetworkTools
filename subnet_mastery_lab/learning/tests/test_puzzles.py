"""Question types added in Milestone 2, checked against the standard library."""

import ipaddress
import random
import unittest

from learning.curriculum import BY_SLUG, LESSONS
from learning.services import kinds
from learning.services import question_generator as generator

NEW_TYPES = [code for code in kinds.REGISTRY if code not in generator.QTYPES]


def samples(code, count=120, seed=11):
    rng = random.Random(seed)
    for difficulty in generator.DIFFICULTIES:
        for _ in range(count):
            yield difficulty, kinds.new_question(code, difficulty, rng)


def net(ip, prefix):
    return ipaddress.ip_network(f"{ip}/{prefix}", strict=False)


def post_data(question, response=None):
    """What a browser would send for a response (checkboxes are omitted when off)."""
    response = kinds.get(question.qtype).expected(question) if response is None else response
    return {k: ("on" if v is True else v) for k, v in response.items() if v is not False}


class EveryTypeTests(unittest.TestCase):
    def test_expected_answers_pass_the_form_and_grader(self):
        for code in NEW_TYPES:
            kind = kinds.get(code)
            for difficulty, q in samples(code, 60):
                with self.subTest(code=code, difficulty=difficulty):
                    form = kind.build_form(q, data=post_data(q))
                    self.assertTrue(form.is_valid(), (form.errors, q.params))
                    self.assertTrue(kind.is_correct(q, form.cleaned_data), q.params)
                    self.assertTrue(kind.prompt(q) and kind.solution(q) and kind.answer_text(q))
                    self.assertTrue(kind.hint(q, ""))

    def test_blank_or_wrong_answers_fail_with_a_category(self):
        from learning.services.answer_validator import MISTAKES

        for code in NEW_TYPES:
            kind = kinds.get(code)
            for _, q in samples(code, 10):
                wrong = {name: (not value if isinstance(value, bool) else "nonsense")
                         for name, value in kind.expected(q).items()}
                self.assertFalse(kind.is_correct(q, wrong), code)
                self.assertIn(kind.mistake(q, wrong), MISTAKES, code)

    def test_puzzles_do_not_repeat_a_small_set(self):
        for code in ("table", "same_network", "arrange", "spot", "range_pick"):
            rng = random.Random(3)
            made = [kinds.new_question(code, "advanced", rng) for _ in range(100)]
            self.assertGreater(len({kinds.get(code).key(q) for q in made}), 95, code)

    def test_curriculum_is_well_formed(self):
        self.assertEqual({lesson.module for lesson in LESSONS}, {1, 2, 3, 4, 5, 6})  # 6 since Milestone 4
        for lesson in LESSONS:
            self.assertGreaterEqual(len(lesson.practice), 3, lesson.slug)
            self.assertGreaterEqual(len(lesson.check), 3, lesson.slug)
            for code in (lesson.intro, *lesson.practice, *lesson.check, lesson.example["qtype"]):
                self.assertIn(code, kinds.REGISTRY, lesson.slug)
            for slug in lesson.prerequisites:
                self.assertIn(slug, BY_SLUG, lesson.slug)
                self.assertLess(LESSONS.index(BY_SLUG[slug]), LESSONS.index(lesson), lesson.slug)
            example = kinds.Draft(**lesson.example)
            kind = kinds.get(example.qtype)
            self.assertTrue(kind.is_correct(example, kind.expected(example)), lesson.slug)


class BinaryTests(unittest.TestCase):
    def test_conversions_in_both_directions(self):
        for value in range(256):
            bits = format(value, "08b")
            to_binary = kinds.Draft("dec2bin", "10.0.0.1", 24, {"value": value, "places": True})
            response = {f"b{p}": bool(value & p) for p in (128, 64, 32, 16, 8, 4, 2, 1)}
            self.assertTrue(kinds.get("dec2bin").is_correct(to_binary, response))
            self.assertEqual(kinds.get("dec2bin").answer_text(to_binary), bits)
            to_decimal = kinds.Draft("bin2dec", "10.0.0.1", 24, {"value": value, "places": False})
            self.assertEqual(kinds.get("bin2dec").expected(to_decimal), {"answer": str(int(bits, 2))})
            self.assertFalse(kinds.get("bin2dec").is_correct(to_decimal, {"answer": str(value + 1)}))

    def test_whole_address(self):
        q = kinds.Draft("ip2bin", "192.168.10.70", 24)
        good = {"o1": "11000000", "o2": "10101000", "o3": "00001010", "o4": "01000110"}
        kind = kinds.get("ip2bin")
        self.assertTrue(kind.is_correct(q, good))
        self.assertEqual(kind.check(q, {**good, "o4": "01000111"}), {"o1": True, "o2": True, "o3": True, "o4": False})
        self.assertEqual(kind.mistake(q, {**good, "o4": "01000111"}), "binary")
        self.assertEqual(kind.mistake(q, {**good, "o4": "70"}), "format")

    def test_exactly_one_listed_address_is_invalid(self):
        for _, q in samples("valid_ip"):
            bad = 0
            for option in q.params["options"]:
                try:
                    ipaddress.IPv4Address(option)
                except ValueError:
                    bad += 1
            self.assertEqual(bad, 1, q.params)


class SubnetExerciseTests(unittest.TestCase):
    def test_same_network(self):
        verdicts = []
        for _, q in samples("same_network", 200):
            same = ipaddress.ip_address(q.params["other"]) in net(q.ip, q.prefix)
            self.assertNotEqual(q.ip, q.params["other"])
            self.assertEqual(kinds.get("same_network").expected(q)["answer"], "same" if same else "different")
            verdicts.append(same)
        self.assertTrue(0.4 < sum(verdicts) / len(verdicts) < 0.6)

    def test_range_choice_has_one_real_subnet(self):
        for difficulty, q in samples("range_pick"):
            block = net(q.ip, q.prefix)
            options = q.params["options"]
            real = [str(block.network_address), str(block.broadcast_address)]
            self.assertEqual(options.count(real), 1)
            self.assertEqual(options[int(kinds.get("range_pick").expected(q)["answer"])], real)
            self.assertEqual(len(options), {"beginner": 3, "intermediate": 4, "advanced": 5}[difficulty])

    def test_common_prefix_is_the_longest(self):
        for _, q in samples("common_prefix"):
            other = ipaddress.ip_address(q.params["other"])
            longest = max(p for p in range(33) if other in net(q.ip, p))
            self.assertEqual(kinds.get("common_prefix").expected(q)["answer"], f"/{longest}")
            self.assertEqual(longest, q.prefix)

    def test_special_prefixes(self):
        kind = kinds.get("special")
        partner = kinds.Draft("special", "10.1.2.3", 31, {"variant": "partner"})
        self.assertEqual(kind.expected(partner), {"answer": "10.1.2.2"})
        for prefix, broadcast, usable in ((30, "yes", "2"), (31, "no", "2"), (32, "no", "1")):
            q = kinds.Draft("special", "10.1.2.1", prefix, {"variant": "has_broadcast"})
            self.assertEqual(kind.expected(q), {"answer": broadcast})
            q.params = {"variant": "usable"}
            self.assertEqual(kind.expected(q), {"answer": usable})


class TableTests(unittest.TestCase):
    def test_cells_are_graded_one_by_one(self):
        kind = kinds.get("table")
        row = {"ip": "192.168.10.70", "prefix": 26, "blanks": ["mask", "network", "broadcast", "hosts"]}
        q = kinds.Draft("table", row["ip"], 26, {"rows": [row]})
        answers = {"r0_mask": "255.255.255.192", "r0_network": "192.168.10.64",
                   "r0_broadcast": "192.168.10.127", "r0_hosts": "62"}
        self.assertEqual(kind.expected(q), answers)
        self.assertEqual(kind.check(q, {**answers, "r0_broadcast": "192.168.10.128"}),
                         {"r0_mask": True, "r0_network": True, "r0_broadcast": False, "r0_hosts": True})
        self.assertEqual(kind.mistake(q, {**answers, "r0_broadcast": "192.168.10.128"}), "broadcast")
        self.assertEqual(kind.mistake(q, {**answers, "r0_hosts": "64"}), "hosts")

    def test_every_row_states_its_size_exactly_enough(self):
        for _, q in samples("table"):
            prefixes = [row["prefix"] for row in q.params["rows"]]
            self.assertEqual(len(prefixes), len(set(prefixes)))
            for row in q.params["rows"]:
                self.assertFalse({"prefix", "mask"} <= set(row["blanks"]), row)
                self.assertTrue(row["blanks"])


class ArrangeTests(unittest.TestCase):
    def test_pieces_are_aligned_distinct_and_positioned_correctly(self):
        kind = kinds.get("arrange")
        for difficulty, q in samples("arrange"):
            p = q.params
            parent = ipaddress.ip_network(f"{p['base']}/{p['parent']}")
            blocks = [net(x["ip"], x["prefix"]) for x in p["pieces"]]
            for i, block in enumerate(blocks):
                self.assertTrue(block.subnet_of(parent))
                self.assertFalse(any(block.overlaps(other) for other in blocks[i + 1:]), p)
                cell = (int(block.network_address) - int(parent.network_address)) // 2 ** (32 - p["cell"])
                self.assertEqual(kind.expected(q)[f"p{i}"], str(cell))
            sizes = {x["prefix"] for x in p["pieces"]}
            self.assertEqual(len(sizes) > 1, difficulty == "advanced", p)

    def test_wrong_position_is_marked_on_that_block_only(self):
        kind = kinds.get("arrange")
        q = kinds.new_question("arrange", "beginner", random.Random(8))
        answers = kind.expected(q)
        wrong = {**answers, "p0": str((int(answers["p0"]) + 1) % 8)}
        self.assertEqual(kind.check(q, wrong), {name: name != "p0" for name in answers})


class SpotTests(unittest.TestCase):
    def truth_of(self, s):
        block = net(s["ip"], s["prefix"])
        if s["type"] == "host":
            return ipaddress.ip_address(s["claimed"]) in list(block)[1:-1] if block.num_addresses <= 4096 else (
                block.network_address < ipaddress.ip_address(s["claimed"]) < block.broadcast_address)
        actual = {
            "network": block.network_address, "broadcast": block.broadcast_address,
            "mask": block.netmask, "hosts": block.num_addresses - 2,
            "block_size": 2 ** ((32 - s["prefix"]) % 8),
        }[s["type"]]
        return str(actual) == s["claimed"]

    def test_exactly_one_statement_is_false(self):
        seen = set()
        for _, q in samples("spot", 250):
            truths = [self.truth_of(s) for s in q.params["statements"]]
            self.assertEqual(truths.count(False), 1, q.params)
            wrong = truths.index(False)
            seen.add(q.params["statements"][wrong]["type"])
            self.assertEqual(kinds.get("spot").expected(q)["pick"], str(wrong))
        self.assertEqual(seen, {"network", "broadcast", "block_size", "host", "mask", "hosts"})

    def test_any_usable_host_corrects_a_host_statement(self):
        statements = [{"type": "host", "ip": "192.168.10.70", "prefix": 26, "claimed": "192.168.10.127"}]
        q = kinds.Draft("spot", "192.168.10.70", 26, {"statements": statements})
        kind = kinds.get("spot")
        for good in ("192.168.10.65", "192.168.10.100", "192.168.10.126"):
            self.assertTrue(kind.is_correct(q, {"pick": "0", "fix": good}))
        for bad in ("192.168.10.64", "192.168.10.127", "192.168.10.130", "x"):
            self.assertFalse(kind.is_correct(q, {"pick": "0", "fix": bad}))
