"""The terminal and configuration endpoints: sessions, revisions, restrictions and records."""

import copy
import json
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from learning.models import LearnerProfile
from simulator.cli import consoles, executor
from simulator.models import CommandRecord, ConfigArchive
from simulator.services import restrictions, store

from .builders import access, build, find, host, router, trunk, vswitch
from learning.tests.base import SignedInTestCase as TestCase  # noqa: F811


def network():
    return build([vswitch("s1", (10,), {"Port1": access(10), "Port24": trunk()}, stp=True),
                  vswitch("s2", (), {"Port24": trunk()}, stp=True), router("r1", "10.0.0.1/24"),
                  host("p1", "10.0.0.2/24")], ("p1", "s1:Port1"), ("s1:Port24", "s2:Port24"))


class Base(TestCase):
    def setUp(self):
        self.row = store.create(LearnerProfile.local(), "net", network())
        self.document = store.load(self.row)

    def post(self, name, status=200, row=None, **body):
        row = row or self.row
        body = {"document": self.document, "revision": self.row.revision, **body}
        response = self.client.post(reverse(f"sim_{name}", args=[row.pk]), json.dumps(body),
                                    content_type="application/json")
        self.assertEqual(response.status_code, status, response.content[:300])
        return response.json()

    def open(self, device="s1"):
        return self.post("cli", action="open", device=device)["session"]

    def run_lines(self, session, *lines, status=200):
        answer = self.post("cli", status, action="run", session=session, lines=list(lines))
        if answer.get("changed"):
            self.document = answer["document"]
        return answer

    def restricted(self, **options):
        rules = restrictions.Policy(cli_only=True, **{"cabling": False, "context": "a-lab", **options})
        patcher = mock.patch.object(restrictions, "policy", return_value=rules)
        patcher.start()
        self.addCleanup(patcher.stop)


class Terminals(Base):
    def test_opening_running_and_closing(self):
        opened = self.post("cli", action="open", device="s1")
        self.assertEqual((opened["prompt"], opened["profile"], opened["title"]), ("S1>", "ios", "S1"))
        answer = self.run_lines(opened["session"], "enable", "configure terminal", "hostname CORE")
        self.assertEqual([e["outcome"] for e in answer["entries"]], ["ok"] * 3)
        self.assertEqual(answer["prompt"], "CORE(config)#")
        self.assertEqual(find(answer["document"], "s1")["name"], "CORE")
        self.assertIn("links", answer["state"])
        self.post("cli", action="close", session=opened["session"])
        self.assertEqual(self.post("cli", 410, action="run", session=opened["session"], lines=["x"])["code"], "session")

    def test_looking_does_not_send_the_network_back(self):
        answer = self.run_lines(self.open(), "enable", "show running-config")
        self.assertFalse(answer["changed"])
        self.assertNotIn("document", answer)
        self.assertNotIn("state", answer)

    def test_sessions_are_independent(self):
        first, second = self.open(), self.open()
        self.run_lines(first, "enable", "configure terminal")
        self.assertEqual(self.run_lines(second, "show version")["prompt"], "S1>")
        self.assertEqual(self.run_lines(first, "show version")["entries"][0]["outcome"], "mode")

    def test_a_session_does_not_reach_another_network(self):
        other = store.create(LearnerProfile.local(), "other", network())
        token = self.open()
        self.post("cli", 410, row=other, action="run", session=token, lines=["enable"], revision=other.revision)

    def test_sessions_survive_a_restart_and_are_offered_again(self):
        token = self.open()
        self.run_lines(token, "enable", "show version")
        config = self.client.get(reverse("workspace", args=[self.row.pk])).context["config"]
        self.assertEqual([(s["session"], s["prompt"], s["history"]) for s in config["cli"]["sessions"]],
                         [(token, "S1#", ["enable", "show version"])])

    def test_the_number_of_sessions_is_bounded(self):
        tokens = [self.open() for _ in range(consoles.MAX_SESSIONS + 3)]
        self.assertEqual(self.row.cli_sessions.count(), consoles.MAX_SESSIONS)
        self.run_lines(tokens[-1], "enable")

    def test_a_deleted_device_has_no_terminal_until_the_deletion_is_undone(self):
        token, whole = self.open("r1"), self.document
        self.document = dict(whole, devices=[d for d in whole["devices"] if d["id"] != "r1"])
        self.assertEqual(self.post("cli", 410, action="run", session=token, lines=["enable"])["code"], "session")
        self.document = whole
        self.assertEqual(self.run_lines(token, "enable")["prompt"], "R1#")

    def test_a_host_uses_the_command_line_of_its_system(self):
        self.assertEqual(self.post("cli", action="open", device="p1")["prompt"], "C:\\>")
        token = self.open("p1")
        find(self.document, "p1")["os"] = "linux"
        self.assertEqual(self.run_lines(token, "hostname")["prompt"], "root@P1:~# ")

    def test_help_and_completion(self):
        token = self.open()
        self.assertIn("  version", "\n".join(self.post("cli", action="help", session=token, line="show ")["output"]))
        self.assertEqual(self.post("cli", action="complete", session=token, line="sh")["line"], "show ")

    def test_bad_requests_are_refused(self):
        token = self.open()
        for body in ({"action": "dance"}, {"action": "open", "device": "nope"},
                     {"action": "run", "session": token}, {"action": "run", "session": token, "lines": "enable"},
                     {"action": "run", "session": token, "lines": [1]},
                     {"action": "run", "session": token, "lines": ["x"] * (executor.MAX_LINES + 1)}):
            with self.subTest(body=body):
                self.post("cli", 400, **body)

    def test_pasted_control_characters_are_harmless(self):
        answer = self.run_lines(self.open(), "ena\x00ble\x1b[2J")
        self.assertNotEqual(answer["entries"][0]["outcome"], "ok")
        self.assertTrue(answer["entries"][0]["line"].isprintable())


class Revisions(Base):
    def test_a_stale_window_cannot_go_on(self):
        token = self.open()
        newer = copy.deepcopy(self.document)
        find(newer, "s1")["name"] = "NEWER"
        store.save(self.row, newer, self.row.revision)      # saved from another window
        self.post("cli", 409, action="run", session=token, lines=["enable"], revision=self.row.revision - 1)
        self.assertEqual(find(store.load(self.row), "s1")["name"], "NEWER")

    def test_commands_change_the_working_copy_and_saving_stores_it(self):
        token, before = self.open(), self.row.revision
        answer = self.run_lines(token, "enable", "configure terminal", "hostname CORE")
        self.assertNotIn("revision", answer)
        self.assertEqual(find(store.load(self.row), "s1")["name"], "S1")
        self.assertEqual(self.post("save")["revision"], before + 1)
        self.assertEqual(find(store.load(self.row), "s1")["name"], "CORE")

    def test_a_change_made_in_the_editor_is_what_the_terminal_sees(self):
        token = self.open()
        find(self.document, "s1")["name"] = "RENAMED"
        answer = self.run_lines(token, "enable", "show running-config | include hostname")
        self.assertEqual(answer["entries"][-1]["output"], ["hostname RENAMED"])
        self.assertEqual(answer["prompt"], "RENAMED#")


class CommandLineOnly(Base):
    def setUp(self):
        super().setUp()
        self.restricted()

    def edited(self, change):
        document = copy.deepcopy(self.document)
        change(document)
        return document

    def test_commands_are_stored_at_once(self):
        answer = self.run_lines(self.open(), "enable", "configure terminal", "hostname CORE")
        self.row.refresh_from_db()
        self.assertEqual(answer["revision"], self.row.revision)
        self.assertEqual(find(store.load(self.row), "s1")["name"], "CORE")

    def test_configuration_from_the_editor_is_refused_everywhere(self):
        def rename(document):
            find(document, "s1")["name"] = "CHEAT"

        def vlan(document):
            find(document, "s1")["interfaces"][1]["vlan"] = 10

        def startup(document):
            find(document, "s1")["startup"] = {"name": "X", "interfaces": []}

        def more(document):
            document["devices"].append({"id": "x1", "type": "router", "name": "X1", "x": 0, "y": 0})

        def cable(document):
            document["links"].pop()

        for change in (rename, vlan, startup, more, cable):
            for name, body in (("analyse", {}), ("save", {}), ("ping", {"source": "p1", "destination": "10.0.0.1"}),
                               ("tick", {}), ("reset", {}), ("stp", {}), ("config", {"action": "show", "device": "s1"}),
                               ("cli", {"action": "open", "device": "s1"})):
                with self.subTest(change=change.__name__, endpoint=name):
                    answer = self.post(name, 403, document=self.edited(change), **body)
                    self.assertEqual(answer["code"], "cli_only")
        self.assertEqual(store.load(self.row), self.document)

    def test_devices_can_still_be_moved(self):
        answer = self.post("save", document=self.edited(lambda d: find(d, "s1").update(x=500, y=60)))
        self.assertEqual(find(answer["document"], "s1")["x"], 500)
        self.assertEqual(find(store.load(self.row), "s1")["x"], 500)

    def test_configuration_actions_of_the_editor_are_refused(self):
        for action in ("save", "erase", "restore", "reload", "rollback"):
            self.assertEqual(self.post("config", 403, action=action, device="s1")["code"], "cli_only")
        self.assertEqual(self.post("config", action="show", device="s1")["status"], "never")

    def test_an_old_window_gets_a_conflict_not_a_refusal(self):
        token, old = self.open(), copy.deepcopy(self.document)
        revision = self.row.revision
        self.run_lines(token, "enable", "configure terminal", "hostname CORE")
        self.post("analyse", 409, document=old, revision=revision)


class Cabling(Base):
    def test_cables_and_power_can_be_part_of_a_command_line_exercise(self):
        self.restricted(cabling=True)
        document = copy.deepcopy(self.document)
        document["links"].append({"a": ["r1", "Gi0/0"], "b": ["s1", "Port2"]})
        find(document, "s2")["power"] = False
        self.post("save", document=document)
        self.assertEqual(store.load(self.row), document)
        find(document, "r1")["interfaces"][0]["ip"] = "10.0.0.9"
        self.row.refresh_from_db()
        self.post("save", 403, document=document)


class Ended(Base):
    def test_nothing_changes_after_time_is_up_but_looking_is_allowed(self):
        token = self.open()
        self.run_lines(token, "enable")
        self.restricted(ended=True)
        self.assertEqual(self.run_lines(token, "show running-config")["entries"][0]["outcome"], "ok")
        self.assertEqual(self.run_lines(token, "configure terminal", "hostname LATE", status=403)["code"], "ended")
        self.assertEqual(self.post("save", 403)["code"], "ended")
        self.assertEqual(find(store.load(self.row), "s1")["name"], "S1")


class Explanations(Base):
    def test_they_link_to_the_reference_and_can_be_withheld(self):
        answer = self.run_lines(self.open(), "enable", "configure")
        self.assertIn(reverse("cli_reference") + "#ios-enable", answer["entries"][0]["explain"]["url"])
        self.assertEqual(answer["entries"][1]["outcome"], "incomplete")
        self.restricted(explain=False)
        answer = self.run_lines(self.open(), "enable", "configure")
        self.assertEqual([e["explain"] for e in answer["entries"]], [None, None])

    def test_the_reference_page_lists_every_public_command(self):
        page = self.client.get(reverse("cli_reference"))
        self.assertContains(page, 'id="ios-configure-terminal"')
        self.assertNotContains(page, 'id="ios-logout"')


class Records(Base):
    def test_every_line_is_recorded_with_its_outcome(self):
        self.run_lines(self.open(), "enabel", "enable", "", "sh run", "hostname X")
        self.assertEqual(list(CommandRecord.objects.values_list("outcome", "command", "mode")), [
            ("typo", "", "exec"), ("ok", "ios.enable", "exec"), ("ok", "ios.show.running", "priv"), ("mode", "", "priv")])

    def test_old_records_are_dropped(self):
        token = self.open()
        with mock.patch.object(consoles, "KEEP_RECORDS", 3):
            self.run_lines(token, *["enable"] * 5)
        self.assertEqual(CommandRecord.objects.count(), 3)


class Configurations(Base):
    def act(self, action, **extra):
        answer = self.post("config", action=action, device="s1", **extra)
        if answer["changed"]:
            self.document = answer["document"]
        return answer

    def test_running_startup_and_their_difference(self):
        self.assertEqual(self.act("show")["status"], "never")
        self.assertEqual(self.act("save")["status"], "saved")
        find(self.document, "s1")["interfaces"][0]["vlan"] = 1
        answer = self.act("show")
        self.assertEqual(answer["status"], "modified")
        self.assertIn(("removed", " switchport access vlan 10"), [(r["op"], r["text"]) for r in answer["diff"]])
        self.assertEqual(self.act("restore")["status"], "saved")
        self.assertEqual(find(self.document, "s1")["interfaces"][0]["vlan"], 10)

    def test_rolling_back_to_an_earlier_configuration(self):
        self.act("save")
        find(self.document, "s1")["name"] = "CHANGED"
        answer = self.act("reload")
        self.assertEqual(find(self.document, "s1")["name"], "S1")
        kept = answer["archives"][0]
        self.assertEqual(kept["reason"], "running before reload")
        self.act("rollback", archive=kept["id"])
        self.assertEqual(find(self.document, "s1")["name"], "CHANGED")

    def test_archives_are_bounded_and_belong_to_one_device(self):
        for n in range(consoles.KEEP_ARCHIVES + 4):
            find(self.document, "s1")["name"] = f"N{n}"
            self.act("save")
        self.assertEqual(ConfigArchive.objects.count(), consoles.KEEP_ARCHIVES)
        other = ConfigArchive.objects.first()
        self.post("config", 400, action="rollback", device="s2", archive=other.pk)

    def test_saving_the_network_keeps_running_and_startup_apart(self):
        self.act("save")
        find(self.document, "s1")["name"] = "RUNNING"
        self.post("save")
        loaded = find(store.load(self.row), "s1")
        self.assertEqual((loaded["name"], loaded["startup"]["name"]), ("RUNNING", "S1"))

    def test_hosts_and_unknown_actions(self):
        self.post("config", 400, action="show", device="p1")
        self.post("config", 400, action="explode", device="s1")
        self.post("config", 400, action="restore", device="s2")


class LabStart(Base):
    def test_a_lab_is_handed_out_saved_and_reset_forgets_terminals(self):
        self.client.post(reverse("lab_start", args=["sw-vlan"]), {"mode": "assisted"})
        row = LearnerProfile.local().lab_attempts.get(slug="sw-vlan").topology
        self.assertTrue(all("startup" in d for d in store.load(row).get("devices") if d["type"] == "switch"))
        self.row = row
        self.document = store.load(row)
        switch_id = next(d["id"] for d in self.document["devices"] if d["type"] == "switch")
        token = self.open(switch_id)
        self.post("lab", action="reset")
        self.row.refresh_from_db()
        self.assertFalse(self.row.cli_sessions.exists())
        self.post("cli", 410, action="run", session=token, lines=["enable"])
