"""Signing in and out, what anonymous visitors get, and that one account never sees another's work."""

import json
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import Client, TestCase
from django.urls import URLPattern, URLResolver, get_resolver, reverse

from learning.models import Bookmark, LearnerProfile, PracticeSession, StudyNote
from learning.services import progress_tracker as tracker
from simulator.models import CliSession, NetworkTopology
from simulator.services import fault_runs, lab_runs, store
from learning.tests.base import sign_in

PASSWORD = "Correct-Horse-7!"


def account(name, **extra):
    return get_user_model().objects.create_user(name, password=PASSWORD, **extra)


def signed_in(user):
    client = Client()
    assert client.login(username=user.username, password=PASSWORD)
    return client


def post_json(client, name, args, body):
    return client.post(reverse(name, args=args), json.dumps(body), content_type="application/json")


class SignIn(TestCase):
    def test_sign_in_and_out(self):
        account("ann")
        bad = self.client.post(reverse("login"), {"username": "ann", "password": "wrong"})
        self.assertContains(bad, "did not match an active account")
        good = self.client.post(reverse("login"), {"username": "ann", "password": PASSWORD})
        self.assertRedirects(good, reverse("dashboard"))
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.assertRedirects(self.client.post(reverse("logout")), reverse("login"))
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 302)

    def test_sign_out_needs_the_csrf_token(self):
        account("ann")
        client = Client(enforce_csrf_checks=True)
        client.login(username="ann", password=PASSWORD)
        self.assertEqual(client.post(reverse("logout")).status_code, 403)

    def test_next_never_leads_to_another_site(self):
        account("ann")
        reply = self.client.post(reverse("login") + "?next=https://evil.example/",
                                 {"username": "ann", "password": PASSWORD})
        self.assertRedirects(reply, reverse("dashboard"))

    def test_disabled_account_is_shut_out_at_once(self):
        user = account("ann")
        client = signed_in(user)
        user.is_active = False
        user.save()
        self.assertEqual(client.get(reverse("dashboard")).status_code, 302)
        self.assertFalse(Client().login(username="ann", password=PASSWORD))

    def test_password_change(self):
        client = signed_in(account("ann"))
        weak = client.post(reverse("password_change"), {
            "old_password": PASSWORD, "new_password1": "12345678", "new_password2": "12345678"})
        self.assertEqual(weak.status_code, 200)
        done = client.post(reverse("password_change"), {
            "old_password": PASSWORD, "new_password1": "Another-Pass-9?", "new_password2": "Another-Pass-9?"})
        self.assertRedirects(done, reverse("password_change_done"))
        self.assertTrue(Client().login(username="ann", password="Another-Pass-9?"))

    def test_every_page_and_endpoint_needs_an_account(self):
        public = {"login", "logout"}

        def walk(patterns, prefix=""):
            for item in patterns:
                if isinstance(item, URLResolver):
                    if item.namespace != "admin":
                        yield from walk(item.url_patterns, prefix + str(item.pattern))
                elif isinstance(item, URLPattern):
                    yield item.name, prefix + str(item.pattern)

        checked = 0
        for name, route in walk(get_resolver().url_patterns):
            if name in public:
                continue
            url = "/" + route
            for converter, value in (("<int:pk>", "1"), ("<slug:slug>", "x"), ("<slug:code>", "x"),
                                     ("<str:code>", "x")):
                url = url.replace(converter, value)
            reply = self.client.get(url)
            if reply.status_code != 405:
                self.assertEqual(reply.status_code, 302, url)
                self.assertTrue(reply["Location"].startswith(reverse("login")), url)
            self.assertNotEqual(self.client.post(url).status_code, 200, url)
            checked += 1
        self.assertGreater(checked, 40)
        self.assertEqual(post_json(self.client, "sim_cli", [1], {}).status_code, 401)
        self.assertEqual(self.client.get("/admin/").status_code, 302)

    def test_there_is_no_registration(self):
        self.assertEqual(self.client.get("/accounts/signup/").status_code, 404)
        self.assertEqual(self.client.get("/accounts/register/").status_code, 404)


class Templates(TestCase):
    def test_account_pages_are_the_applications_own(self):
        sign_in(self.client)
        for name in ("password_change", "password_change_done"):
            page = self.client.get(reverse(name))
            self.assertTemplateUsed(page, "learning/base.html")
            self.assertNotContains(page, "/static/admin/")


class Separation(TestCase):
    def setUp(self):
        self.ann, self.bob = account("ann"), account("bob")
        self.a, self.b = signed_in(self.ann), signed_in(self.bob)
        self.a.get(reverse("dashboard"))
        self.learner = LearnerProfile.objects.get(user=self.ann)
        self.network = store.create(self.learner, "Ann's secret network",
                                    {"devices": [{"id": "d1", "type": "switch", "name": "SW1", "x": 0, "y": 0}],
                                     "links": []})

    def test_networks_are_private_on_every_route(self):
        pk = self.network.pk
        self.assertContains(self.a.get(reverse("simulator")), "Ann&#x27;s secret network")
        self.assertNotContains(self.b.get(reverse("simulator")), "secret network")
        self.assertNotContains(self.b.get(reverse("search") + "?q=secret"), "Ann&#x27;s")
        self.assertEqual(self.b.get(reverse("workspace", args=[pk])).status_code, 404)
        self.assertEqual(self.b.post(reverse("sim_manage", args=[pk]), {"action": "delete"}).status_code, 404)
        for name in ("analyse", "save", "saveas", "ping", "reset", "tick", "stp", "cli", "config", "lab"):
            reply = post_json(self.b, f"sim_{name}", [pk], {"action": "open", "device": "d1"})
            self.assertEqual(reply.status_code, 404, name)
        self.assertTrue(NetworkTopology.objects.filter(pk=pk, learner=self.learner).exists())

    def test_a_terminal_token_works_only_on_its_owners_network(self):
        reply = post_json(self.a, "sim_cli", [self.network.pk],
                          {"action": "open", "device": "d1", "document": store.load(self.network)})
        self.assertEqual(reply.status_code, 200, reply.content)
        opened = reply.json()
        bobs = store.create(LearnerProfile.for_user(self.bob), "Bob's",
                            {"devices": [{"id": "d1", "type": "switch", "name": "SW1", "x": 0, "y": 0}], "links": []})
        body = {"action": "run", "session": opened["session"], "lines": ["enable"],
                "document": store.load(bobs)}
        self.assertEqual(post_json(self.b, "sim_cli", [self.network.pk], body).status_code, 404)
        self.assertEqual(post_json(self.b, "sim_cli", [bobs.pk], body).status_code, 410)
        post_json(self.b, "sim_cli", [bobs.pk], {"action": "close", "session": opened["session"]})
        self.assertTrue(CliSession.objects.filter(token=opened["session"]).exists())

    def test_study_records_are_private(self):
        diagnostic = tracker.start_diagnostic(self.learner)
        practice = tracker.start_practice(self.learner, "network", "beginner")
        lab = lab_runs.start(self.learner, "direct", "guided")
        fault = fault_runs.start(self.learner, "beginner")
        StudyNote.objects.create(learner=self.learner, page="module:net01", text="ann-only-note")
        Bookmark.objects.create(learner=self.learner, page="module:net01")
        self.assertEqual(self.b.get(reverse("practice_question", args=[practice.pk])).status_code, 404)
        self.assertEqual(self.b.post(reverse("practice_question", args=[practice.pk]),
                                     {"answer": "1"}).status_code, 404)
        self.assertEqual(self.b.get(reverse("diagnostic_result", args=[diagnostic.pk])).status_code, 404)
        self.assertEqual(self.b.get(reverse("workspace", args=[lab.topology_id])).status_code, 404)
        self.assertEqual(self.b.get(reverse("workspace", args=[fault.topology_id])).status_code, 404)
        self.assertNotContains(self.b.get(reverse("notes")), "ann-only-note")
        context = self.b.get(reverse("dashboard")).context
        self.assertEqual(context["overall"]["attempted"], 0)
        bob = LearnerProfile.objects.get(user=self.bob)
        self.assertFalse(PracticeSession.objects.filter(learner=bob).exists())

    def test_progress_survives_signing_out(self):
        self.a.post(reverse("logout"))
        again = signed_in(self.ann)
        self.assertContains(again.get(reverse("simulator")), "secret network")
        self.assertEqual(LearnerProfile.objects.filter(user=self.ann).count(), 1)

    def test_pages_are_not_cached_for_the_next_person(self):
        self.assertIn("no-store", self.a.get(reverse("dashboard"))["Cache-Control"])


class LegacyData(TestCase):
    def setUp(self):
        self.old = LearnerProfile.local()
        store.create(self.old, "From before accounts", {"devices": [], "links": []})

    def test_signing_in_does_not_take_the_old_records(self):
        client = signed_in(account("first"))
        self.assertNotContains(client.get(reverse("simulator")), "From before accounts")
        self.old.refresh_from_db()
        self.assertIsNone(self.old.user)

    def test_the_command_assigns_them_and_never_merges(self):
        ann, bob = account("ann"), account("bob")
        signed_in(ann).get(reverse("dashboard"))     # leaves an empty profile behind
        out = StringIO()
        call_command("assign_learner", "ann", stdout=out)
        self.old.refresh_from_db()
        self.assertEqual(self.old.user, ann)
        self.assertEqual(LearnerProfile.objects.filter(user=ann).count(), 1)
        self.assertContains(signed_in(ann).get(reverse("simulator")), "From before accounts")
        with self.assertRaises(CommandError):
            call_command("assign_learner", "bob", stdout=out)
        busy = LearnerProfile.for_user(bob)
        store.create(busy, "Bob's own", {"devices": [], "links": []})
        orphan = LearnerProfile.objects.create(name="orphan")
        with self.assertRaises(CommandError):
            call_command("assign_learner", "bob", profile=orphan.pk, stdout=out)
        self.assertEqual(NetworkTopology.objects.filter(learner=busy).count(), 1)
        with self.assertRaises(CommandError):
            call_command("assign_learner", "nobody", stdout=out)
