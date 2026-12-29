"""Milestone 4: VLSM, route summarisation and troubleshooting, checked against ipaddress."""

import ipaddress
import random
import unittest

from learning.curriculum import LESSONS
from learning.services import kinds
from learning.services import question_generator as generator
from learning.services import route_summarizer as routes
from learning.services import vlsm_engine as vlsm

NET = ipaddress.ip_network
DEPTS = [("Administration", 60), ("Finance", 30), ("IT", 14), ("Guest Wi-Fi", 6)]
PARENT = "192.168.50.0/24"


def plan(*blocks, hosts=(60, 30, 14, 6)):
    return [{"name": n, "hosts": h, "alloc": a} for (n, _), h, a in zip(DEPTS, hosts, blocks)]


def check(*blocks, parent=PARENT, **kwargs):
    return vlsm.validate_plan(parent, plan(*blocks, **kwargs))


def codes(report):
    return [row["codes"] for row in report["rows"]]


def samples(code, count=200, seed=5):
    rng = random.Random(seed)
    for difficulty in generator.DIFFICULTIES:
        for _ in range(count):
            yield difficulty, kinds.new_question(code, difficulty, rng)


class PrefixTests(unittest.TestCase):
    def test_every_requirement_gets_the_smallest_block_that_holds_it(self):
        for hosts in range(1, 3000):
            prefix = vlsm.prefix_for_hosts(hosts)
            self.assertGreaterEqual(NET(f"10.0.0.0/{prefix}").num_addresses - 2, hosts)
            if prefix < 30:
                self.assertLess(NET(f"10.0.0.0/{prefix + 1}").num_addresses - 2, hosts)

    def test_known_edges_and_no_31_for_lans(self):
        self.assertEqual([vlsm.prefix_for_hosts(h) for h in (1, 2, 3, 30, 31, 62, 63, 254, 255)],
                         [30, 30, 29, 27, 26, 26, 25, 24, 23])
        for prefix in (31, 32):
            with self.assertRaises(vlsm.PlanError):
                vlsm.capacity(prefix)
        report = check("192.168.50.0/31", parent=PARENT, hosts=(2,))
        self.assertIn("lan_prefix", codes(report)[0])
        self.assertIn("lan_prefix", codes(check("192.168.50.9/32", hosts=(1,)))[0])

    def test_invalid_requirements_and_parents(self):
        for hosts in ("0", "-4", "ten", "", "2.5", str(2 ** 24)):
            with self.assertRaises(vlsm.PlanError):
                vlsm.parse_hosts(hosts)
        for parent in ("192.168.50.0", "192.168.50.7/24", "1.0.0.0/7", "10.0.0.0/31", "x/24", "10.0.0.0/33"):
            with self.assertRaises(vlsm.PlanError):
                vlsm.parse_parent(parent)


class PlanValidationTests(unittest.TestCase):
    def test_the_worked_example(self):
        report = check("192.168.50.0/26", "192.168.50.64/27", "192.168.50.96/28", "192.168.50.112/29")
        self.assertTrue(report["valid"] and report["minimal"])
        self.assertEqual([r["usable"] for r in report["rows"]], [62, 30, 14, 6])
        self.assertEqual(report["free"], ["192.168.50.120/29", "192.168.50.128/25"])
        self.assertEqual((report["allocated"], report["free_addresses"]), (120, 136))

    def test_any_valid_order_is_accepted(self):
        for blocks in (("192.168.50.192/26", "192.168.50.160/27", "192.168.50.144/28", "192.168.50.136/29"),
                       ("192.168.50.64/26", "192.168.50.0/27", "192.168.50.32/28", "192.168.50.48/29"),
                       ("192.168.50.128/25", "192.168.50.0/27", "192.168.50.32/28", "192.168.50.48/29")):
            self.assertTrue(check(*blocks)["valid"], blocks)
        self.assertFalse(check(*blocks)["minimal"])

    def test_each_kind_of_error(self):
        good = ["192.168.50.0/26", "192.168.50.64/27", "192.168.50.96/28", "192.168.50.112/29"]

        def with_(index, block):
            return check(*(good[:index] + [block] + good[index + 1:]))

        self.assertIn("boundary", codes(with_(1, "192.168.50.70/27"))[1])
        self.assertIn("capacity", codes(with_(1, "192.168.50.64/28"))[1])
        self.assertIn("outside", codes(with_(3, "192.168.51.0/29"))[3])
        self.assertEqual(codes(with_(3, ""))[3], ["missing"])
        self.assertEqual(codes(with_(3, "192.168.50.300/29"))[3], ["format"])
        overlapped = with_(1, "192.168.50.32/27")
        self.assertTrue(all("overlap" in codes(overlapped)[i] for i in (0, 1)))
        self.assertFalse(overlapped["valid"])

    def test_partial_plans_report_what_is_free(self):
        report = check("192.168.50.0/26", "", "", "")
        self.assertFalse(report["valid"])
        self.assertEqual(report["free"], ["192.168.50.64/26", "192.168.50.128/25"])

    def test_free_space_and_overlap_agree_with_brute_force(self):
        rng = random.Random(9)
        parent = NET("10.0.0.0/24")
        for _ in range(300):
            blocks = [NET((int(parent[0]) + rng.randrange(256), rng.randrange(25, 31)), strict=False)
                      for _ in range(rng.randrange(1, 5))]
            used = set().union(*(set(b) for b in blocks))
            free = set().union(*(set(f) for f in vlsm.free_blocks(parent, blocks)), set())
            self.assertEqual(free, set(parent) - used)

    def test_allocation_is_valid_minimal_and_feasibility_is_exact(self):
        rng = random.Random(4)
        for _ in range(600):
            parent = NET(f"10.{rng.randrange(256)}.0.0/{rng.randrange(22, 26)}")
            hosts = [rng.randrange(1, 130) for _ in range(rng.randrange(1, 9))]
            needs = [(f"s{i}", h) for i, h in enumerate(hosts)]
            if not vlsm.fits(str(parent), hosts):
                with self.assertRaises(vlsm.PlanError):
                    vlsm.allocate(str(parent), needs)
                continue
            result = vlsm.allocate(str(parent), needs)
            report = vlsm.validate_plan(str(parent), [
                {"name": n, "hosts": h, "alloc": str(net)} for n, h, net in result])
            self.assertTrue(report["minimal"], (parent, hosts))

    def test_too_little_space_is_reported(self):
        report = vlsm.validate_plan("192.168.1.0/26", plan("", "", "", ""))
        self.assertFalse(report["possible"])
        self.assertEqual(report["needed"], 120)

    def test_overlapping_blocks_are_drawn_on_separate_lanes(self):
        drawn = vlsm.space_map(PARENT, [("a", NET("192.168.50.0/26")), ("b", NET("192.168.50.32/27"))])
        self.assertEqual([s["lane"] for s in drawn["segments"]], [0, 1])
        self.assertEqual(drawn["segments"][0]["width"], 25.0)


class SummaryTests(unittest.TestCase):
    def test_exact_aggregation(self):
        self.assertEqual(str(routes.exact_summary(["192.168.8.0/24", "192.168.9.0/24"])), "192.168.8.0/23")
        self.assertEqual(str(routes.exact_summary(["10.0.0.0/25", "10.0.0.128/26", "10.0.0.192/26"])),
                         "10.0.0.0/24")

    def test_nonaligned_noncontiguous_and_partial_sets(self):
        for items, cover, extra in (
                (["192.168.9.0/24", "192.168.10.0/24"], "192.168.8.0/22", 512),
                (["192.168.8.0/24", "192.168.10.0/24"], "192.168.8.0/22", 512),
                (["192.168.8.0/24", "192.168.9.0/24", "192.168.10.0/24"], "192.168.8.0/22", 256),
                (["10.0.0.0/24", "10.0.1.0/25"], "10.0.0.0/23", 128)):
            self.assertIsNone(routes.exact_summary(items), items)
            self.assertEqual((str(routes.covering_prefix(items)), routes.extra_addresses(items)), (cover, extra))

    def test_questions_against_the_standard_library(self):
        for code in ("sum_exact", "sum_possible", "sum_cover", "sum_bits"):
            for _, q in samples(code, 100):
                nets = [NET(n) for n in q.params["networks"]]
                collapsed = list(ipaddress.collapse_addresses(nets))
                expected = kinds.get(code).expected(q)
                if code == "sum_exact":
                    self.assertEqual([str(n) for n in collapsed], [expected["answer"]])
                elif code == "sum_possible":
                    self.assertEqual(expected["answer"], "yes" if len(collapsed) == 1 else "no")
                else:
                    cover = routes.covering_prefix(q.params["networks"])
                    self.assertTrue(all(n.subnet_of(cover) for n in nets))
                    self.assertFalse(all(n.subnet_of(list(cover.subnets())[0]) for n in nets))
                    if code == "sum_cover":
                        self.assertGreater(len(collapsed), 1)
                        self.assertEqual(int(expected["extra"]),
                                         cover.num_addresses - sum(n.num_addresses for n in collapsed))


class QuestionTests(unittest.TestCase):
    def test_generated_plans_are_solvable_and_impossible_ones_are_labelled(self):
        verdicts = set()
        for _, q in samples("vlsm_fit"):
            needed = vlsm.minimum_total([h for _, h in q.params["departments"]])
            fits = needed <= NET(q.params["parent"]).num_addresses
            verdicts.add(fits)
            self.assertEqual(kinds.get("vlsm_fit").expected(q)["answer"], "yes" if fits else "no")
        self.assertEqual(verdicts, {True, False})
        for code in ("vlsm_plan", "vlsm_min"):
            for _, q in samples(code, 100):
                self.assertTrue(vlsm.fits(q.params["parent"], [h for _, h in q.params["departments"]]))

    def test_minimise_rejects_a_valid_but_wasteful_plan(self):
        q = kinds.Draft("vlsm_min", "192.168.50.0", 24, {"parent": PARENT, "departments": DEPTS})
        loose = {"a0": "192.168.50.0/25", "a1": "192.168.50.128/27", "a2": "192.168.50.160/28",
                 "a3": "192.168.50.176/29"}
        self.assertFalse(kinds.get("vlsm_min").is_correct(q, loose))
        self.assertTrue(kinds.get("vlsm_plan").is_correct(q, loose))
        self.assertIn("larger than", kinds.get("vlsm_min").review_notes(q, loose)[0])

    def test_overlap_has_exactly_one_pair_and_repair_is_broken_as_given(self):
        for _, q in samples("vlsm_overlap"):
            nets = [NET(a) for _, a in q.params["rows"]]
            pairs = sum(a.overlaps(b) for i, a in enumerate(nets) for b in nets[i + 1:])
            self.assertEqual(pairs, 1, q.params)
        kind = kinds.get("vlsm_repair")
        for _, q in samples("vlsm_repair"):
            given = q.params["rows"][q.params["broken"]][2]
            self.assertFalse(kind.is_correct(q, {"answer": given}), q.params)
            self.assertTrue(kind.is_correct(q, kind.expected(q)), q.params)

    def test_next_block_is_aligned_and_free(self):
        for _, q in samples("vlsm_next"):
            used, parent = NET(q.params["used"]), NET(q.params["parent"])
            answer = NET(f"{kinds.get('vlsm_next').expected(q)['answer']}/{q.params['wanted']}")
            self.assertTrue(answer.subnet_of(parent) and not answer.overlaps(used))
            earlier = [n for n in parent.subnets(new_prefix=q.params["wanted"])
                       if n[0] < answer[0] and not n.overlaps(used)]
            self.assertEqual(earlier, [])

    def test_mask_mismatch_and_gateway(self):
        for _, q in samples("ts_mask"):
            (a, pa), (b, pb) = q.params["a"], q.params["b"]
            expected = kinds.get("ts_mask").expected(q)
            self.assertEqual(expected["a"] == "yes", ipaddress.ip_address(b) in NET(f"{a}/{pa}", strict=False))
            self.assertIn("no", expected.values())
        kind = kinds.get("ts_gateway")
        for _, q in samples("ts_gateway"):
            network = NET(f"{q.ip}/{q.prefix}", strict=False)
            fault, gateway = q.params["fault"], ipaddress.ip_address(q.params["gateway"])
            self.assertEqual(gateway not in network, fault == "outside", q.params)
            for bad in (str(network[0]), str(network[-1]), q.ip, q.params["gateway"]):
                self.assertFalse(kind.check(q, {"gateway": bad})["gateway"])
            self.assertTrue(kind.check(q, {"gateway": str(network[-2]) if str(network[-2]) != q.ip
                                           else str(network[1])})["gateway"])

    def test_point_to_point_uses_both_31_addresses_in_either_order(self):
        q = kinds.Draft("ts_p2p", "10.1.2.0", 31, {"number": 3, "ask_prefix": True})
        kind = kinds.get("ts_p2p")
        self.assertTrue(kind.is_correct(q, {"prefix": "/31", "first": "10.1.2.5", "second": "10.1.2.4"}))
        self.assertFalse(kind.is_correct(q, {"prefix": "/31", "first": "10.1.2.4", "second": "10.1.2.4"}))
        thirty = kinds.Draft("ts_p2p", "10.1.2.0", 30, {"number": 2, "ask_prefix": False})
        self.assertEqual(kind.expected(thirty), {"first": "10.1.2.5", "second": "10.1.2.6"})

    def test_module_six_has_eight_complete_lessons(self):
        six = [lesson for lesson in LESSONS if lesson.module == 6]
        self.assertEqual(len(six), 8)
        for lesson in six:
            example = kinds.Draft(**lesson.example)
            kind = kinds.get(example.qtype)
            self.assertTrue(kind.is_correct(example, kind.expected(example)), lesson.slug)
            self.assertGreaterEqual(len(lesson.check), 3)
