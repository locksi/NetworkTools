"""Every command-line lab can be passed by typing commands, and only that way."""

import json

from django.urls import reverse

from learning.models import LearnerProfile
from learning.tests.base import SignedInTestCase
from simulator.services import catalogue, lab_runs, store
from simulator.services.cli_labs import CLI_LABS


def port(number, *commands):
    return [f"interface Port{number}", *commands, "exit"]


def solution(slug, numbers):
    """The commands to type on each switch."""
    va, vb = numbers[0], numbers[1]
    access = lambda n, v: port(n, "switchport mode access", f"switchport access vlan {v}")
    if slug == "cli-sw-vlan":
        return {"sw1": [f"vlan {va}", "exit", f"vlan {vb}", "exit"]}
    if slug == "cli-sw-access":
        return {"sw1": access(1, va) + access(2, va) + access(3, vb) + access(4, vb)}
    if slug == "cli-sw-departments":
        return {"sw1": [f"vlan {va}", "exit", f"vlan {vb}", "exit"]
                + access(1, va) + access(2, vb) + access(3, va) + access(4, vb)}
    if slug == "cli-sw-multilayer":
        lines = []
        for v in (va, vb):
            lines += [f"interface vlan {v}", f"ip address 192.168.{v}.1 255.255.255.0", "no shutdown", "exit"]
        return {"dsw1": lines + ["ip routing"]}
    command = {"cli-sw-trunk": "switchport mode trunk",
               "cli-sw-allowed": f"switchport trunk allowed vlan {va},{vb}",
               "cli-sw-native": "switchport trunk native vlan 99"}[slug]
    return {name: port(24, command) for name in ("sw1", "sw2")}


class CommandLineLabs(SignedInTestCase):
    def post(self, row, name, **body):
        response = self.client.post(reverse(f"sim_{name}", args=[row.pk]), json.dumps(body),
                                    content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content[:300])
        return response.json()

    def attempt(self, slug):
        attempt = lab_runs.start(LearnerProfile.local(), slug, "guided")
        return attempt, attempt.topology

    def check(self, attempt, row, answers):
        row.refresh_from_db()
        return lab_runs.verify(attempt, store.load(row), answers)[0]

    def test_each_is_passed_by_typing(self):
        for slug, lab in CLI_LABS.items():
            with self.subTest(slug):
                attempt, row = self.attempt(slug)
                content = lab.build(attempt.seed)
                answers = {"sw-vlan": {"ports": "1"}, "sw-departments": {"count": "2"}, "sw-native": {"why": "leak"}}
                keys = [o["id"] for o in content["objectives"] if o["type"] == "question"]
                answers = {k: next(iter(answers[lab.base].values())) for k in keys}
                self.assertFalse(self.check(attempt, row, answers).passed, "passed before doing anything")
                numbers = sorted({o["vlan"] for o in content["objectives"] if o.get("vlan")}
                                 or {n for o in content["objectives"] for n in o.get("carries", ())})
                if slug == "cli-sw-multilayer":
                    numbers = sorted(o["vlan"] for o in content["objectives"] if o["type"] == "svi")
                document = store.load(row)
                if lab.cabling:
                    document["links"].append({"a": ["sw1", "Port24"], "b": ["sw2", "Port24"]})
                for device, lines in solution(slug, numbers).items():
                    row.refresh_from_db()
                    token = self.post(row, "cli", action="open", device=device, document=document,
                                      revision=row.revision)["session"]
                    row.refresh_from_db()
                    answer = self.post(row, "cli", action="run", session=token, document=document,
                                       revision=row.revision, lines=["enable", "configure terminal", *lines])
                    self.assertEqual([e["line"] for e in answer["entries"] if e["outcome"] != "ok"], [])
                    document = answer.get("document", document)
                result = self.check(attempt, row, answers)
                self.assertTrue(result.passed, result.results if hasattr(result, "results") else result.__dict__)

    def test_the_editor_cannot_configure_them(self):
        attempt, row = self.attempt("cli-sw-vlan")
        document = store.load(row)
        document["devices"][0]["vlans"].append({"id": 99, "name": "x"})
        response = self.client.post(reverse("sim_save", args=[row.pk]), json.dumps(
            {"document": document, "revision": row.revision}), content_type="application/json")
        self.assertEqual(response.status_code, 403)

    def test_they_are_listed_apart_and_do_not_change_other_totals(self):
        page = self.client.get(reverse("labs"))
        self.assertContains(page, "lab-cli-sw-trunk")
        self.assertEqual([len(g[1]) for g in page.context["groups"]], [8, 20, len(CLI_LABS)])
        self.assertTrue(set(CLI_LABS) <= set(catalogue.ALL_LABS))
