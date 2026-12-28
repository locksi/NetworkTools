import ipaddress
import random
import unittest

from learning.services import subnet_engine as engine


class AcceptanceExampleTests(unittest.TestCase):
    def test_192_168_10_70_slash_26(self):
        info = engine.calculate("192.168.10.70", 26)
        self.assertEqual(info.mask, "255.255.255.192")
        self.assertEqual(info.network, "192.168.10.64")
        self.assertEqual(info.broadcast, "192.168.10.127")
        self.assertEqual(info.first_usable, "192.168.10.65")
        self.assertEqual(info.last_usable, "192.168.10.126")
        self.assertEqual(info.total_addresses, 64)
        self.assertEqual(info.usable_hosts, 62)
        self.assertEqual(info.block_size, 64)

    def test_special_and_boundary_prefixes(self):
        cases = {
            # prefix: mask, network, broadcast, first, last, total, usable, block
            0: ("0.0.0.0", "0.0.0.0", "255.255.255.255", "0.0.0.1", "255.255.255.254", 2**32, 2**32 - 2, 256),
            24: ("255.255.255.0", "192.168.10.0", "192.168.10.255", "192.168.10.1", "192.168.10.254", 256, 254, 1),
            25: ("255.255.255.128", "192.168.10.0", "192.168.10.127", "192.168.10.1", "192.168.10.126", 128, 126, 128),
            30: ("255.255.255.252", "192.168.10.68", "192.168.10.71", "192.168.10.69", "192.168.10.70", 4, 2, 4),
            31: ("255.255.255.254", "192.168.10.70", None, "192.168.10.70", "192.168.10.71", 2, 2, 2),
            32: ("255.255.255.255", "192.168.10.70", None, "192.168.10.70", "192.168.10.70", 1, 1, 1),
        }
        for prefix, expected in cases.items():
            with self.subTest(prefix=prefix):
                i = engine.calculate("192.168.10.70", prefix)
                self.assertEqual(
                    (i.mask, i.network, i.broadcast, i.first_usable, i.last_usable,
                     i.total_addresses, i.usable_hosts, i.block_size),
                    expected,
                )


class CrossCheckTests(unittest.TestCase):
    def test_matches_ipaddress_for_every_prefix(self):
        rng = random.Random(1)
        for prefix in range(33):
            for _ in range(60):
                ip = str(ipaddress.IPv4Address(rng.getrandbits(32)))
                net = ipaddress.ip_network(f"{ip}/{prefix}", strict=False)
                info = engine.calculate(ip, prefix)
                self.assertEqual(info.network, str(net.network_address))
                self.assertEqual(info.mask, str(net.netmask))
                self.assertEqual(info.wildcard, str(net.hostmask))
                self.assertEqual(info.total_addresses, net.num_addresses)
                self.assertEqual(info.last_address, str(net.broadcast_address))
                if prefix <= 30:
                    self.assertEqual(info.broadcast, str(net.broadcast_address))
                    self.assertEqual(info.usable_hosts, net.num_addresses - 2)

    def test_block_size_divides_the_interesting_octet(self):
        for prefix in range(33):
            info = engine.calculate("203.0.113.200", prefix)
            octet = int(info.network.split(".")[info.interesting_octet])
            self.assertEqual(octet % info.block_size, 0)


class ConversionAndValidationTests(unittest.TestCase):
    def test_binary(self):
        self.assertEqual(engine.octet_to_binary(70), "01000110")
        self.assertEqual(engine.binary_to_decimal("01000110"), 70)
        self.assertEqual(engine.ip_to_binary("192.168.10.70"), "11000000.10101000.00001010.01000110")

    def test_invalid_addresses(self):
        for bad in ("", "1.2.3", "1.2.3.256", "1.2.3.4.5", "a.b.c.d", "01.2.3.4", "1.2.3.4/24", "::1", None):
            with self.subTest(bad=bad), self.assertRaises(engine.SubnetError):
                engine.parse_ipv4(bad)

    def test_prefixes(self):
        self.assertEqual(engine.parse_prefix("/26"), 26)
        for bad in (-1, 33, "", "abc", "2.5", "//24", "²"):
            with self.subTest(bad=bad), self.assertRaises(engine.SubnetError):
                engine.parse_prefix(bad)

    def test_masks(self):
        for prefix in range(33):
            self.assertEqual(engine.prefix_from_mask(engine.subnet_mask(prefix)), prefix)
        with self.assertRaises(engine.SubnetError):
            engine.prefix_from_mask("255.0.255.0")

    def test_membership(self):
        self.assertTrue(engine.same_network("10.0.0.65", "10.0.0.126", 26))
        self.assertFalse(engine.same_network("10.0.0.63", "10.0.0.64", 26))

    def test_smallest_prefix_for_hosts(self):
        for hosts, prefix in ((1, 30), (2, 30), (3, 29), (62, 26), (63, 25), (254, 24), (255, 23)):
            with self.subTest(hosts=hosts):
                self.assertEqual(engine.smallest_prefix_for_hosts(hosts), prefix)

    def test_roles(self):
        info = engine.calculate("192.168.10.70", 26)
        self.assertEqual(info.role_of("192.168.10.64"), "network address")
        self.assertEqual(info.role_of("192.168.10.127"), "broadcast address")
        self.assertEqual(info.role_of("192.168.10.128"), "outside this subnet")


class ExplanationTests(unittest.TestCase):
    def test_every_explanation_states_the_engine_result(self):
        for prefix in range(1, 31):
            info = engine.calculate("172.20.99.201", prefix)
            text = " ".join(engine.block_method_steps("172.20.99.201", prefix))
            self.assertIn(info.network, text)
            self.assertIn(info.broadcast, text)

    def test_whole_octet_prefixes_skip_block_arithmetic(self):
        text = " ".join(engine.block_method_steps("192.168.34.161", 24))
        self.assertNotIn("multiples of 1 ", text)
        self.assertIn("set every later octet to 255", text)
