"""The command line machinery: matching, modes, help, mistakes, atomic changes, and its isolation."""

import ast
import copy
from pathlib import Path

from django.test import SimpleTestCase

from simulator.cli import executor, grammar, outcomes, registry
from simulator.services import configuration, topology

from .builders import access, build, find, host, multilayer, router, switch, two_routers, vswitch


def network():
    return build([vswitch("s1", (10, 20), {"Port1": access(10)}, stp=True), router("r1", "10.0.0.1/24"),
                  host("p1", "10.0.0.2/24")], ("p1", "s1:Port1"))


class Terminal:
    """A terminal for tests: keeps its session and the document between lines."""

    def __init__(self, document, device):
        self.document, self.state = document, {}
        self.session, self.banner = executor.open_session(document, device)

    def enter(self, *lines):
        result = executor.run(self.session, self.document, self.state, list(lines))
        self.document, self.state, self.last = result.document, result.state, result
        return result.entries[-1]

    def output(self, *lines):
        return "\n".join(self.enter(*lines)["output"])

    @property
    def prompt(self):
        return executor.prompt(self.session, self.document)

    def device(self):
        return find(self.document, self.session.device)


class Matching(SimpleTestCase):
    def test_patterns_expand_to_every_sequence(self):
        self.assertEqual(set(grammar.expand("show vlan [{brief|id <vlan>}]")),
                         {("show", "vlan"), ("show", "vlan", "brief"), ("show", "vlan", "id", "<vlan>")})

    def test_an_unbalanced_pattern_is_an_error(self):
        with self.assertRaises((ValueError, IndexError)):
            grammar.expand("show [vlan")

    def test_abbreviations_need_only_be_unique(self):
        t = Terminal(network(), "s1")
        t.enter("en", "conf t")
        self.assertEqual(t.prompt, "S1(config)#")
        self.assertEqual(t.enter("end")["outcome"], "ok")
        entry = t.enter("sh hi")
        self.assertEqual(entry["explain"]["title"], "show history")

    def test_an_exact_word_wins_over_longer_ones(self):
        tree = registry.tree("ios", "priv", "switch")
        self.assertEqual(tree.match("write", network()["devices"][0]).command.id, "ios.write.memory")

    def test_ambiguous_incomplete_and_invalid_lines(self):
        t = Terminal(network(), "s1")
        t.enter("enable")
        self.assertEqual(t.output("show"), "% Incomplete command.\n")
        self.assertIn('% Ambiguous command:  "e"', t.output("e"))
        self.assertEqual(t.enter("e")["outcome"], outcomes.AMBIGUOUS)

    def test_the_marker_points_at_the_first_wrong_letter(self):
        t = Terminal(network(), "s1")
        t.enter("enable")
        lines = t.enter("show histroy")["output"]
        self.assertEqual(lines[0], " " * len("S1#show hist") + "^")
        self.assertEqual(lines[1], "% Invalid input detected at '^' marker.")
        value = t.enter("terminal length 900")["output"]
        self.assertEqual(value[0], " " * len("S1#terminal length ") + "^")

    def test_every_registered_syntax_can_be_reached(self):
        """No command is shadowed by another: its own keywords lead to it in each of its modes."""
        for command in registry.COMMANDS.values():
            for device in command.devices:
                for mode in command.modes:
                    with self.subTest(command=command.id, device=device, mode=mode):
                        found, waiting = False, [registry.tree(command.profile, mode, device).root]
                        while waiting and not found:
                            node = waiting.pop()
                            found = node.command is command
                            waiting += list(node.words.values()) + [n for _, _, n in node.args]
                        self.assertTrue(found)


class Help(SimpleTestCase):
    def setUp(self):
        self.t = Terminal(network(), "s1")
        self.t.enter("enable")

    def ask(self, line):
        return executor.helped(self.t.session, self.t.document, line)

    def test_after_a_space_the_next_words_are_described(self):
        rows = self.ask("show ")
        self.assertTrue(any(r.startswith("  running-config") and "configuration" in r for r in rows))

    def test_a_partial_word_lists_what_fits(self):
        self.assertIn("running-config", " ".join(self.ask("show ru")))
        self.assertNotIn("version", " ".join(self.ask("show ru")))

    def test_a_complete_command_offers_return(self):
        self.assertIn("  <cr>", self.ask("show running-config "))

    def test_arguments_are_described(self):
        self.assertIn("<0-512>", " ".join(self.ask("terminal length ")))

    def test_hidden_commands_work_but_are_not_listed(self):
        self.assertNotIn("logout", " ".join(self.ask("")))
        self.assertEqual(self.t.enter("logout")["outcome"], "ok")

    def test_nonsense_is_not_recognised(self):
        self.assertEqual(self.ask("nonsense "), ["% Unrecognized command"])

    def test_tab_finishes_a_word_only_when_it_is_certain(self):
        def tab(line):
            return executor.completed(self.t.session, self.t.document, line)
        self.assertEqual(tab("sh"), "show ")
        self.assertEqual(tab("show runn"), "show running-config ")
        self.assertEqual(tab("e"), "e")             # enable, erase, exit
        self.assertEqual(tab("show "), "show ")
        self.assertEqual(tab("nonsense"), "nonsense")

    def test_help_and_tab_follow_do(self):
        self.t.enter("configure terminal")
        self.assertIn("running-config", " ".join(self.ask("do show ru")))
        self.assertEqual(executor.completed(self.t.session, self.t.document, "do sh"), "do show ")


class Modes(SimpleTestCase):
    def test_walking_in_and_out(self):
        t = Terminal(network(), "s1")
        seen = [t.prompt]
        for line in ("enable", "configure terminal", "exit", "disable"):
            t.enter(line)
            seen.append(t.prompt)
        self.assertEqual(seen, ["S1>", "S1#", "S1(config)#", "S1#", "S1>"])

    def test_configuration_commands_are_refused_outside_configuration_mode(self):
        t = Terminal(network(), "s1")
        entry = t.enter("hostname X")
        self.assertEqual(entry["outcome"], outcomes.MODE)
        self.assertIn("configure terminal", entry["explain"]["points"][0])
        self.assertEqual(t.device()["name"], "S1")

    def test_do_runs_an_exec_command_and_stays(self):
        t = Terminal(network(), "s1")
        t.enter("enable", "configure terminal")
        self.assertIn("hostname S1", t.output("do show running-config"))
        self.assertEqual(t.prompt, "S1(config)#")

    def test_the_hostname_is_the_device_name(self):
        t = Terminal(network(), "s1")
        t.enter("enable", "configure terminal", "hostname SW-CORE")
        self.assertEqual((t.device()["name"], t.prompt), ("SW-CORE", "SW-CORE(config)#"))
        t.enter("no hostname")
        self.assertEqual(t.device()["name"], "Switch")

    def test_a_name_another_device_has_is_refused_and_nothing_changes(self):
        t = Terminal(network(), "s1")
        entry = t.enter("enable", "configure terminal", "hostname R1")
        self.assertEqual(entry["outcome"], outcomes.REFUSED)
        self.assertEqual((t.device()["name"], t.prompt), ("S1", "S1(config)#"))

    def test_a_device_that_is_off_has_no_command_line(self):
        doc = network()
        find(doc, "s1")["power"] = False
        entry = Terminal(doc, "s1").enter("enable")
        self.assertEqual(entry["output"], [])
        self.assertIn("switched off", entry["note"])


class Mistakes(SimpleTestCase):
    def outcome(self, device, *lines, document=None):
        return Terminal(document or network(), device).enter(*lines)

    def test_a_slip_is_told_apart_from_a_misunderstanding(self):
        self.assertEqual(self.outcome("s1", "enabel")["outcome"], outcomes.TYPO)
        self.assertEqual(self.outcome("s1", "enable", "show verison")["outcome"], outcomes.TYPO)
        self.assertEqual(self.outcome("s1", "enable", "show running-confg")["outcome"], outcomes.TYPO)
        self.assertEqual(self.outcome("s1", "configure terminal")["outcome"], outcomes.MODE)
        self.assertEqual(self.outcome("s1", "enable", "terminal length 1000")["outcome"], outcomes.VALUE)
        self.assertEqual(self.outcome("s1", "enable", "please help")["outcome"], outcomes.UNKNOWN)

    def test_swapped_letters_count_as_one_slip(self):
        self.assertEqual(outcomes.distance("sohw", "show"), 1)
        self.assertEqual(outcomes.nearest("sohw", ["show", "enable"]), "show")
        self.assertEqual(outcomes.nearest("xy", ["ip", "no"]), "")

    def test_too_many_words_are_reported_where_they_start(self):
        entry = self.outcome("s1", "enable", "show version now")
        self.assertEqual(entry["output"][0], " " * len("S1#show version ") + "^")
        self.assertEqual(entry["outcome"], outcomes.VALUE)


class Files(SimpleTestCase):
    def setUp(self):
        self.t = Terminal(network(), "s1")
        self.t.enter("enable")

    def test_a_reload_returns_to_what_was_saved(self):
        self.t.enter("configure terminal", "hostname KEPT", "end", "write memory", "configure terminal",
                     "hostname LOST", "end")
        self.assertEqual(configuration.status(self.t.device()), configuration.MODIFIED)
        self.assertIn("Save? [yes/no]", self.t.enter("reload") and self.t.prompt)
        self.t.enter("no", "")
        self.assertEqual((self.t.device()["name"], self.t.prompt), ("KEPT", "KEPT>"))

    def test_a_reload_can_save_first(self):
        self.t.enter("configure terminal", "hostname NEW", "end", "reload", "yes", "")
        self.assertEqual(self.t.device()["name"], "NEW")
        self.assertEqual(configuration.status(self.t.device()), configuration.SAVED)

    def test_without_a_startup_configuration_a_reload_gives_factory_settings(self):
        self.t.enter("erase startup-config", "", "reload", "no", "y")
        device = self.t.device()
        self.assertEqual([v["id"] for v in device["vlans"]], [1])
        self.assertTrue(device["stp"]["enabled"])
        self.assertEqual(device["interfaces"][0]["vlan"], 1)
        self.assertEqual((device["x"], device["id"]), (0, "s1"))

    def test_copying_asks_for_the_file_name(self):
        self.t.enter("copy running-config startup-config")
        self.assertEqual(self.t.prompt, "Destination filename [startup-config]? ")
        self.assertIn("[OK]", self.t.output(""))
        self.assertNotIn("not present", self.t.output("show startup-config"))

    def test_only_the_startup_configuration_can_be_written(self):
        self.assertEqual(self.t.enter("copy running-config startup-config", "flash")["outcome"], outcomes.REFUSED)
        self.assertNotIn("startup", self.t.device())

    def test_differences_show_added_removed_and_changed_lines(self):
        self.t.enter("write", "configure terminal", "hostname NEW", "end")
        text = self.t.output("show archive config differences")
        self.assertIn("-hostname S1\n+hostname NEW", text)
        self.t.enter("configure replace nvram:startup-config")
        self.assertEqual(self.t.device()["name"], "S1")

    def test_output_filters(self):
        self.assertEqual(self.t.output("show running-config | include hostname"), "hostname S1")
        self.assertIn("switchport access vlan 10", self.t.output("show run | section interface FastEthernet0/1"))
        self.assertEqual(self.t.enter("show run | sort x")["outcome"] != "ok", True)
        self.assertTrue(self.t.output("show run | begin interface FastEthernet0/24").startswith(
            "interface FastEthernet0/24"))

    def test_an_interface_without_vlan_change_prints_nothing_more(self):
        self.assertEqual(self.t.output("show running-config interface fa0/2").split("\n"),
                         ["Building configuration...", "", "Current configuration : 32 bytes", "!",
                          "interface FastEthernet0/2", "end"])


class Atomic(SimpleTestCase):
    def test_the_given_document_is_never_modified(self):
        doc = network()
        before = copy.deepcopy(doc)
        session, _ = executor.open_session(doc, "s1")
        result = executor.run(session, doc, {}, ["enable", "configure terminal", "hostname X"])
        self.assertEqual(doc, before)
        self.assertTrue(result.changed)
        self.assertEqual(topology.normalise(result.document), result.document)

    def test_input_is_bounded(self):
        t = Terminal(network(), "s1")
        self.assertEqual(t.enter("enable " + "x" * 600)["outcome"], outcomes.REFUSED)
        result = executor.run(t.session, t.document, {}, ["show history"] * 1000)
        self.assertLessEqual(len(result.entries), executor.MAX_LINES)


class Isolation(SimpleTestCase):
    """Nothing in the command lines can reach the computer the application runs on."""

    FORBIDDEN_MODULES = {"os", "subprocess", "socket", "pty", "shutil", "ctypes", "multiprocessing", "asyncio",
                         "importlib", "code", "codeop", "pickle", "paramiko", "telnetlib", "requests", "urllib",
                         "http", "ftplib", "webbrowser", "signal", "tempfile", "pathlib", "sys", "builtins", "runpy"}
    FORBIDDEN_CALLS = {"eval", "exec", "compile", "__import__", "open", "getattr_static", "globals", "input"}

    def test_the_source_uses_no_way_out(self):
        folder = Path(executor.__file__).parent
        files = list(folder.rglob("*.py"))
        self.assertGreater(len(files), 8)
        for path in files + list((folder.parent / "services").glob("*.py")):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    roots = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                        [node.module or ""] if not node.level else [])
                    for name in roots:
                        self.assertNotIn(name.split(".")[0], self.FORBIDDEN_MODULES, f"{path.name} imports {name}")
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, self.FORBIDDEN_CALLS, f"{path.name}:{node.lineno}")

    def test_shell_syntax_is_only_text(self):
        for device, lines in (("s1", ["; ls", "$(id)", "`id`", "show version; reload", "| cat /etc/passwd"]),
                              ("p1", ["dir", "cmd /c dir", "hostname & dir", "python -c 1", "..\\x.exe"])):
            for line in lines:
                with self.subTest(line=line):
                    entry = Terminal(network(), device).enter(line)
                    self.assertNotEqual(entry["outcome"], "ok")
                    self.assertNotIn("root:", "\n".join(entry["output"]))


class Rendering(SimpleTestCase):
    def test_each_kind_of_setting_appears_in_the_configuration(self):
        text = Terminal(multilayer(routes=[("0.0.0.0/0", "192.168.10.10")]), "d1").output("enable", "show running-config")
        for line in ("ip routing", "interface Vlan10", " ip address 192.168.10.1 255.255.255.0",
                     "ip route 0.0.0.0 0.0.0.0 192.168.10.10", "no spanning-tree vlan 1-4094"):
            self.assertIn(line, text.split("\n"))
        text = Terminal(two_routers(), "r1").output("enable", "show running-config")
        self.assertIn("ip route 10.2.0.0 255.255.255.0 10.9.0.2", text)
        self.assertNotIn("ip routing", text)

    def test_a_switch_as_delivered_has_no_settings(self):
        text = Terminal(build([switch("s1")]), "s1").output("enable", "show running-config")
        self.assertNotIn("switchport", text)
