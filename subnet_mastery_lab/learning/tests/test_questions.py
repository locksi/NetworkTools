import ipaddress
import random
import re
import unittest

from learning.services import answer_validator as validator
from learning.services import question_generator as generator
from learning.services.visualization import subnet_data


def every_type_and_difficulty(samples=150, seed=7):
    rng = random.Random(seed)
    for qtype in generator.QTYPES:
        for difficulty in generator.DIFFICULTIES:
            for _ in range(samples):
                yield generator.generate(qtype, difficulty, rng)


def independent_answer(q):
    """Recompute the answer with the standard library only."""
    net = ipaddress.ip_network(f"{q.ip}/{q.prefix}", strict=False)
    usable = {32: 1, 31: 2}.get(q.prefix, net.num_addresses - 2)
    host_bits = 32 - q.prefix
    if q.qtype == "block_size":
        return str(2 ** (host_bits % 8))
    if q.qtype == "fit_hosts":
        return "/%d" % max(p for p in range(31) if 2 ** (32 - p) - 2 >= q.hosts_needed)
    return {
        "network": str(net.network_address),
        "broadcast": str(net.broadcast_address),
        "hosts": str(usable),
        "mask": str(net.netmask),
        "prefix": f"/{q.prefix}",
        "host_bits": str(host_bits),
        "total": str(net.num_addresses),
    }[q.qtype]


class GeneratorTests(unittest.TestCase):
    def test_answers_are_valid_and_accepted(self):
        for q in every_type_and_difficulty():
            answer = validator.correct_answer(q)
            self.assertEqual(answer, independent_answer(q), q)
            self.assertTrue(validator.is_correct(q, answer), q)
            self.assertTrue(validator.worked_solution(q))
            self.assertTrue(validator.prompt(q))
            subnet_data(q.ip, q.prefix)

    def test_questions_vary(self):
        rng = random.Random(3)
        for difficulty in generator.DIFFICULTIES:
            keys = {generator.generate("network", difficulty, rng).key for _ in range(100)}
            self.assertGreater(len(keys), 95)

    def test_avoid_is_respected(self):
        rng = random.Random(5)
        seen = []
        for _ in range(3):
            q = generator.generate("host_bits", "beginner", rng, avoid=seen)
            self.assertNotIn(q.key, seen)
            seen.append(q.key)

    def test_diagnostic_covers_the_plan(self):
        questions = generator.diagnostic_questions(random.Random(2))
        self.assertEqual(len(questions), 12)
        self.assertEqual({q.topic for q in questions}, set(generator.TOPICS))
        self.assertEqual({q.difficulty for q in questions}, set(generator.DIFFICULTIES))

    def test_mixed_set_covers_every_topic(self):
        topics = [generator.QTYPES[q][0] for q in generator.mixed_qtypes(10, random.Random(4))]
        self.assertEqual(sorted(topics), sorted(list(generator.TOPICS) * 2))


class HintTests(unittest.TestCase):
    def test_hints_never_contain_the_answer(self):
        for q in every_type_and_difficulty():
            answer = validator.correct_answer(q).lstrip("/")
            for mistake in ("", *validator.MISTAKES):
                text = validator.hint(q, mistake)
                # Strip fixed teaching constants and the prefix the question already shows.
                scrubbed = re.sub(r"128, 64, 32, 16, 8, 4, 2, 1|256|/3[12]|32|8 of them|group of 8", "", text)
                scrubbed = scrubbed.replace(f"/{q.prefix}", "")
                if q.qtype in ("network", "broadcast", "mask", "prefix", "fit_hosts"):
                    self.assertNotRegex(scrubbed, rf"(?<![\d.]){re.escape(answer)}(?![\d.])", (q, mistake))


class MistakeTests(unittest.TestCase):
    def question(self, qtype, prefix=26, hosts=None):
        return generator.Question(qtype, "192.168.10.70", prefix, "beginner", hosts)

    def test_rules(self):
        cases = [
            ("network", "192.168.10.127", "network_broadcast_mixup"),
            ("network", "192.168.10.70", "host_range_mixup"),
            ("network", "192.168.10.0", "block_size"),
            ("network", "192.168.10.128", "boundary"),
            ("network", "banana", "format"),
            ("broadcast", "192.168.10.64", "network_broadcast_mixup"),
            ("broadcast", "192.168.10.126", "host_range_mixup"),
            ("broadcast", "192.168.10.95", "block_size"),
            ("broadcast", "192.168.10.200", "broadcast"),
            ("hosts", "64", "hosts"),
            ("mask", "255.255.255.128", "cidr"),
            ("mask", "255.255.255.100", "mask"),
            ("prefix", "/25", "cidr"),
            ("host_bits", "5", "host_bits"),
        ]
        for qtype, submitted, expected in cases:
            with self.subTest(qtype=qtype, submitted=submitted):
                self.assertEqual(validator.classify_mistake(self.question(qtype), submitted), expected)

    def test_tolerant_formats(self):
        self.assertTrue(validator.is_correct(self.question("prefix"), " 26 "))
        self.assertTrue(validator.is_correct(self.question("hosts", 20), "4,094"))
        self.assertFalse(validator.is_correct(self.question("hosts"), "62.0"))
        self.assertFalse(validator.is_correct(self.question("hosts"), "²"))
