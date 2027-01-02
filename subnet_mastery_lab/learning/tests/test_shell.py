from django.test import TestCase
from django.urls import reverse

from simulator.services import store

from ..models import LearnerProfile
from ..navigation import GROUPS
from learning.tests.base import SignedInTestCase as TestCase  # noqa: F811


class Navigation(TestCase):
    def test_every_menu_destination_works_and_marks_itself(self):
        for _, items in GROUPS:
            for key, label, name, _, _ in items:
                with self.subTest(name):
                    response = self.client.get(reverse(name), follow=True)
                    self.assertEqual(response.status_code, 200)
                    if name != "continue":
                        self.assertContains(response, f'data-tip="{label}" aria-current="page"')

    def test_breadcrumbs_name_the_group_and_the_page(self):
        response = self.client.get(reverse("module", args=["net07"]))
        self.assertContains(response, '<li class="crumb-group">Learn</li>')
        self.assertContains(response, f'<a href="{reverse("academy")}">Learning Academy</a>')
        self.assertContains(response, '<span aria-current="page">Access ports</span>')

    def test_search_finds_modules_labs_and_saved_networks(self):
        store.create(LearnerProfile.local(), "Warehouse floor")
        for query, expected in (("trunk", "Trunk ports"), ("multilayer", "Configure a multilayer switch"),
                                ("warehouse", "Warehouse floor"), ("knowledge map", "Knowledge Map")):
            with self.subTest(query):
                self.assertContains(self.client.get(reverse("search"), {"q": query}), expected)
        self.assertContains(self.client.get(reverse("search"), {"q": "zzzz"}), "Nothing matches")

    def test_search_escapes_what_was_typed(self):
        response = self.client.get(reverse("search"), {"q": "<script>x</script>"})
        self.assertNotContains(response, "<script>x</script>")

    def test_assessments_page_lists_all_modules_and_offers_resume(self):
        response = self.client.get(reverse("assessments"))
        self.assertEqual(len(response.context["rows"]), 18)
        self.client.post(reverse("module_assess", args=["net02"]))
        rows = {r["code"]: r["resume"] for r in self.client.get(reverse("assessments")).context["rows"]}
        self.assertEqual([code for code, resume in rows.items() if resume], ["net02"])

    def test_settings_saves_the_track_and_stays(self):
        response = self.client.post(reverse("set_track"), {"track": "ccna", "next": "settings"})
        self.assertRedirects(response, reverse("settings"))
        elsewhere = self.client.post(reverse("set_track"), {"track": "ccna", "next": "https://example.com/"})
        self.assertRedirects(elsewhere, reverse("dashboard"))
