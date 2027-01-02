"""The simulator through HTTP: persistence, safety, labs, grading records and learning links."""

import json

from django.db import IntegrityError, transaction
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from learning.models import ConceptReviewSchedule, LearnerProfile, QuestionAttempt
from learning.services import progress_tracker as tracker
from simulator import views
from simulator.models import (NetworkDevice, NetworkLabAttempt, NetworkLink, NetworkTopology, SimulationRun,
                              StaticRoute)
from simulator.services import catalogue, lab_runs, labs, store, topology

from .builders import build, find, host, interface, switch, two_routers
from learning.tests.schema import restore_latest
from learning.tests.base import SignedInTestCase as TestCase, fresh_browser, sign_in  # noqa: F811


def post(client, name, row, body):
    return client.post(reverse(f"sim_{name}", args=[row.pk]), json.dumps(body), content_type="application/json")


class Base(TestCase):
    def setUp(self):
        self.learner = LearnerProfile.local()

    def make(self, document=None, name="Net"):
        return store.create(self.learner, name, document)


class Persistence(Base):
    def test_round_trip_keeps_positions_routes_and_configuration(self):
        document = two_routers()
        find(document, "p1")["x"], find(document, "p1")["y"] = 140, -60
        interface(document, "p2", "Eth0")["enabled"] = False
        row = self.make(document)
        loaded = store.load(NetworkTopology.objects.get(pk=row.pk))
        self.assertEqual(loaded, topology.normalise(document))
        self.assertEqual(StaticRoute.objects.count(), 2)

    def test_invalid_documents_leave_the_saved_copy_alone(self):
        row = self.make(two_routers())
        broken = two_routers()
        broken["links"].append({"a": ["p1", "Eth0"], "b": ["p2", "Eth0"]})
        response = post(self.client, "save", row, {"document": broken, "revision": row.revision})
        self.assertEqual(response.status_code, 400)
        self.assertEqual((NetworkDevice.objects.count(), NetworkLink.objects.count()), (4, 3))

    def test_stale_save_is_refused(self):
        row = self.make(two_routers())
        old = row.revision
        self.assertEqual(post(self.client, "save", row, {"document": two_routers(), "revision": old}).status_code, 200)
        response = post(self.client, "save", row, {"document": topology.empty(), "revision": old})
        self.assertEqual((response.status_code, NetworkDevice.objects.count()), (409, 4))

    def test_one_cable_per_interface_in_the_database(self):
        row = self.make(two_routers())
        link = row.links.first()
        with self.assertRaises(IntegrityError), transaction.atomic():
            NetworkLink.objects.create(topology=row, a=link.a, b=link.b)

    def test_manage_rename_duplicate_delete(self):
        row = self.make(two_routers())
        url = reverse("sim_manage", args=[row.pk])
        self.client.post(url, {"action": "rename", "name": "Office", "description": "two sites"})
        self.client.post(url, {"action": "duplicate"})
        self.assertEqual(sorted(NetworkTopology.objects.values_list("name", flat=True)), ["Office", "Office (copy)"])
        self.assertContains(self.client.post(url, {"action": "delete"}), "Delete permanently")
        self.assertTrue(NetworkTopology.objects.filter(pk=row.pk).exists())
        self.client.post(url, {"action": "delete", "confirm": "yes"})
        self.assertFalse(NetworkTopology.objects.filter(pk=row.pk).exists())
        self.assertEqual(NetworkDevice.objects.count(), 4)

    def test_save_as_makes_an_independent_copy(self):
        row = self.make(two_routers())
        url = post(self.client, "saveas", row, {"document": topology.empty(), "name": "Blank"}).json()["url"]
        self.assertContains(self.client.get(url), "Blank")
        self.assertEqual(row.devices.count(), 4)

    def test_a_new_browser_sees_the_saved_network(self):
        row = self.make(two_routers())
        page = fresh_browser().get(reverse("workspace", args=[row.pk]))
        self.assertEqual(page.context["config"]["document"], store.load(row))
        self.assertContains(fresh_browser().get(reverse("simulator")), "Net")


class Simulation(Base):
    def test_caches_persist_between_pings_and_reset_keeps_configuration(self):
        document = two_routers()
        row = self.make(document)
        body = {"document": document, "source": "p1", "destination": "10.2.0.10"}
        first = post(self.client, "ping", row, body).json()
        second = post(self.client, "ping", row, body).json()
        self.assertTrue(first["success"] and second["success"])
        self.assertGreater(len(first["events"]), len(second["events"]))
        state = post(self.client, "reset", row, {"document": document}).json()["state"]
        self.assertEqual(state["tables"]["p1"]["arp"], [])
        self.assertEqual(store.load(row), document)

    def test_clearing_one_table_and_letting_time_pass(self):
        document = build([host("p1", "10.0.0.1/24"), host("p2", "10.0.0.2/24"), switch("s1")],
                         ("p1", "s1"), ("p2", "s1"))
        row = self.make(document)
        post(self.client, "ping", row, {"document": document, "source": "p1", "destination": "10.0.0.2"})
        tables = post(self.client, "reset", row, {"document": document, "device": "s1"}).json()["state"]["tables"]
        self.assertEqual((tables["s1"]["mac"], len(tables["p1"]["arp"])), ([], 1))
        tables = post(self.client, "tick", row, {"document": document}).json()["state"]["tables"]
        self.assertEqual(tables["p1"]["arp"], [])

    def test_an_edit_discards_what_it_invalidates(self):
        document = two_routers()
        row = self.make(document)
        post(self.client, "ping", row, {"document": document, "source": "p1", "destination": "10.2.0.10"})
        interface(document, "p1", "Eth0")["ip"] = "10.1.0.11"
        tables = post(self.client, "analyse", row, {"document": document}).json()["state"]["tables"]
        self.assertEqual(tables["p1"]["arp"], [])
        self.assertNotIn("10.1.0.10", [e["ip"] for e in tables["r1"]["arp"]])

    def test_run_history_is_bounded(self):
        from simulator import views

        document = two_routers()
        row = self.make(document)
        original, views.KEEP_RUNS = views.KEEP_RUNS, 3
        try:
            for _ in range(5):
                post(self.client, "ping", row, {"document": document, "source": "p1", "destination": "10.2.0.10"})
        finally:
            views.KEEP_RUNS = original
        self.assertEqual(SimulationRun.objects.count(), 3)

    def test_bad_requests_are_refused_politely(self):
        row = self.make()
        url = reverse("sim_ping", args=[row.pk])
        for body in ("not json", "[]"):
            self.assertEqual(self.client.post(url, body, content_type="application/json").status_code, 400)
        self.assertEqual(post(self.client, "ping", row, {"document": "x"}).status_code, 400)
        self.assertEqual(post(self.client, "analyse", row, {"document": {"devices": [{"id": "a"}]}}).status_code, 400)
        self.assertEqual(self.client.post(url, "x" * (views.MAX_BODY + 1), content_type="application/json")
                         .status_code, 413)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(Client(enforce_csrf_checks=True).post(url, "{}", content_type="application/json")
                         .status_code, 403)

    def test_locked_while_an_assessment_is_open(self):
        row = self.make()
        self.client.post(reverse("diagnostic"), {"start": "1"})
        self.client.get(reverse("diagnostic"))
        self.assertNotContains(self.client.get(reverse("workspace", args=[row.pk])), "sim-config")
        self.assertEqual(post(self.client, "analyse", row, {"document": topology.empty()}).status_code, 423)


class Labs(Base):
    def start(self, slug, mode="guided"):
        response = self.client.post(reverse("lab_start", args=[slug]), {"mode": mode})
        attempt = NetworkLabAttempt.objects.get(slug=slug, completed_at=None)
        self.assertRedirects(response, reverse("workspace", args=[attempt.topology_id]),
                             fetch_redirect_response=False)
        return attempt

    def call(self, attempt, action, **extra):
        attempt.topology.refresh_from_db()
        if action == "check":
            extra.setdefault("revision", attempt.topology.revision)
        response = post(self.client, "lab", attempt.topology, {"action": action, **extra})
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def solve(self, attempt):
        content = lab_runs.built(attempt)
        answers = {o["id"]: o["answer"] for o in content["objectives"] if o["type"] == "question"}
        for objective in content["objectives"]:
            if objective["type"] == "ran":
                document = content["solution"]
                target = next(i["ip"] for i in find(document, objective["b"])["interfaces"] if i["ip"])
                post(self.client, "ping", attempt.topology,
                     {"document": document, "source": objective["a"], "destination": target})
        return content["solution"], answers

    def test_every_lab_can_be_completed_through_the_server(self):
        for slug in labs.LABS:
            attempt = self.start(slug)
            document, answers = self.solve(attempt)
            reply = self.call(attempt, "check", document=document, answers=answers)
            self.assertTrue(reply["lab"]["passed"], (slug, reply["lab"]["results"]))
            self.assertEqual(reply["lab"]["success"], "independent")
        self.assertContains(self.client.get(reverse("progress")), "Passed independently", count=8)
        self.assertContains(self.client.get(reverse("dashboard")), "8 of 8")

    def test_repeated_checks_of_the_same_state_record_once(self):
        attempt = self.start("routing")
        start = lab_runs.built(attempt)["start"]
        first = self.call(attempt, "check", document=start, answers={})
        again = self.call(attempt, "check", document=start, answers={})
        self.assertEqual((first["repeat"], again["repeat"], attempt.submissions.count()), (False, True, 1))
        start["devices"][0]["x"] += 100  # moving a device is not a new attempt
        self.assertTrue(self.call(attempt, "check", document=start, answers={})["repeat"])

    def test_pass_after_failure_or_hint_is_assisted(self):
        attempt = self.start("direct")
        document, answers = self.solve(attempt)
        self.call(attempt, "check", document=lab_runs.built(attempt)["start"], answers={})
        self.assertEqual(self.call(attempt, "check", document=document, answers=answers)["lab"]["success"], "assisted")
        attempt = self.start("switching")
        self.assertEqual(len(self.call(attempt, "hint")["lab"]["hints"]), 1)
        document, answers = self.solve(attempt)
        self.assertEqual(self.call(attempt, "check", document=document, answers=answers)["lab"]["success"], "assisted")

    def test_passing_twice_changes_nothing(self):
        attempt = self.start("direct")
        document, answers = self.solve(attempt)
        self.call(attempt, "check", document=document, answers=answers)
        attempt.refresh_from_db()
        finished = attempt.completed_at
        document["devices"][0]["name"] = "Renamed"
        self.call(attempt, "check", document=document, answers=answers)
        attempt.refresh_from_db()
        self.assertEqual((attempt.completed_at, attempt.success), (finished, "independent"))

    def test_answers_and_solutions_are_not_sent_early(self):
        attempt = self.start("arp", "independent")
        page = self.client.get(reverse("workspace", args=[attempt.topology_id]))
        state = page.context["config"]["lab"]
        self.assertEqual((state["steps"], state["worked"], state["hints"], state["can_reveal"]), ([], [], [], False))
        self.assertTrue(all("answer" not in q for q in state["questions"]))
        self.assertNotIn(lab_runs.built(attempt)["explanation"][0], page.content.decode())
        self.assertEqual(self.call(attempt, "reveal")["lab"]["worked"], [])

    def test_guided_reveal_and_explanation(self):
        attempt = self.start("gateway")
        self.assertTrue(self.call(attempt, "reveal")["lab"]["worked"])
        document, answers = self.solve(attempt)
        self.assertEqual(self.call(attempt, "check", document=document, answers=answers)["lab"]["success"], "assisted")
        short = post(self.client, "lab", attempt.topology, {"action": "explain", "text": "no"})
        self.assertEqual(short.status_code, 400)
        attempt = self.start("mask")
        document, answers = self.solve(attempt)
        self.assertEqual(self.call(attempt, "check", document=document, answers=answers)["lab"]["worked"], [])
        reply = self.call(attempt, "explain", text="One host had a narrower mask than the others did.")
        self.assertTrue(reply["lab"]["worked"])

    def test_resume_reset_and_new_variant(self):
        attempt = self.start("static")
        self.assertEqual(self.start("static").pk, attempt.pk)
        document, answers = self.solve(attempt)
        self.call(attempt, "hint")
        store.save(attempt.topology, document)
        reply = self.call(attempt, "reset")
        self.assertEqual(reply["document"], lab_runs.handed_out(catalogue.ALL_LABS[attempt.slug], attempt.seed))
        self.assertEqual(reply["lab"]["hints"][:1], lab_runs.built(attempt)["hints"][:1])
        self.call(attempt, "check", document=document, answers=answers)
        fresh = self.start("static")
        self.assertNotEqual(fresh.seed, attempt.seed)

    def test_reviews_are_scheduled_without_any_credit(self):
        attempt = self.start("static")
        self.call(attempt, "check", document=lab_runs.built(attempt)["start"], answers={})
        schedules = ConceptReviewSchedule.objects.all()
        self.assertEqual(sorted(s.topic for s in schedules), ["network", "trouble"])
        self.assertEqual(sum(s.successes + s.stage for s in schedules), 0)
        self.assertEqual((QuestionAttempt.objects.count(), tracker.answered_attempts(self.learner)), (0, []))
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)

    def test_lab_workspaces_are_not_listed_or_deletable_as_topologies(self):
        attempt = self.start("direct")
        self.assertContains(self.client.get(reverse("simulator")), "No saved topologies")
        self.client.post(reverse("sim_manage", args=[attempt.topology_id]), {"action": "delete", "confirm": "yes"})
        self.assertTrue(NetworkLabAttempt.objects.exists())


class Platform(Base):
    def test_navigation_name_and_old_urls(self):
        page = self.client.get(reverse("dashboard"))
        for label in ("Network Mastery Lab", "Learning Academy", "Subnet Mastery", "Network Simulator",
                      "Practical Labs", "Analytics", "Progress"):
            self.assertContains(page, label)
        for name in ("academy", "subnet_hub", "progress", "labs", "simulator", "curriculum", "design", "intensive",
                     "challenge", "study", "review", "practice", "binary", "puzzles", "explorer", "explain",
                     "assessments", "performance", "settings", "help", "search"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_track_is_saved_and_changes_the_suggestion(self):
        order = {}
        for track in ("ccna", "network_plus"):
            self.client.post(reverse("set_track"), {"track": track})
            self.assertEqual(LearnerProfile.local().track, track)
            for slug in ("direct", "switching", "arp", "subnets"):
                NetworkLabAttempt.objects.get_or_create(
                    learner=self.learner, slug=slug, seed=1, mode="guided", completed_at="2026-01-01T12:00Z",
                    defaults={"topology": self.make()})
            order[track] = self.client.get(reverse("academy")).context["next_lab"].slug
        self.assertEqual(order, {"ccna": "routing", "network_plus": "gateway"})
        self.client.post(reverse("set_track"), {"track": "nonsense"})
        self.assertEqual(LearnerProfile.local().track, "network_plus")
        self.client.post(reverse("set_track"), {"track": "free"})
        self.assertIsNone(self.client.get(reverse("academy")).context["next_lab"])
        self.assertContains(self.client.get(reverse("academy")), "Not yet implemented")


class Milestone5Migration(TransactionTestCase):
    serialized_rollback = True

    def test_milestone_4_records_survive(self):
        from learning.tests.test_adaptive import NINE_AM, Milestone3MigrationTests

        migrate = Milestone3MigrationTests.migrate.__get__(self)
        self.addCleanup(restore_latest)
        apps = migrate("0005_milestone4")
        learner = apps.get_model("learning", "LearnerProfile").objects.create(name="Old learner")
        apps.get_model("learning", "ConceptReviewSchedule").objects.create(
            learner=learner, topic="vlsm", stage=2, successes=2, due_at=NINE_AM, learned_at=NINE_AM)
        apps = migrate("0006_milestone5")
        kept = apps.get_model("learning", "LearnerProfile").objects.get()
        self.assertEqual((kept.name, kept.track), ("Old learner", "combined"))
        self.assertEqual(apps.get_model("learning", "ConceptReviewSchedule").objects.get().stage, 2)
