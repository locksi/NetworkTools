from django.test import TestCase
from django.urls import reverse

from ..models import LearnerProfile, ModuleProgress
from ..services import mastery_map, modules
from .test_networking import answer
from learning.tests.base import SignedInTestCase as TestCase  # noqa: F811


def nodes():
    return {n["id"]: n for level in mastery_map.knowledge_map(LearnerProfile.local()) for n in level}


class KnowledgeMap(TestCase):
    def test_states_follow_the_evidence(self):
        learner = LearnerProfile.local()
        self.assertEqual(nodes()["net01"]["state"], "Not started")
        self.assertEqual(nodes()["net02"]["state"], "Locked")
        self.assertEqual(nodes()["OSPF"]["state"], "Future")
        self.client.get(reverse("module", args=["net01"]))
        self.assertEqual(nodes()["net01"]["state"], "In progress")
        session = modules.start_assessment(learner, "net01", seed=3)
        attempts = list(session.attempts.all())
        for attempt in attempts:
            answer(attempt)
        self.assertIn(nodes()["net01"]["state"], ("Practised", "Proficient"))

    def test_future_topics_never_count(self):
        overview = mastery_map.overview(LearnerProfile.local())
        ModuleProgress.objects.create(learner=LearnerProfile.local(), code="net01",
                                      completed_at="2027-01-01T00:00:00Z")
        after = mastery_map.overview(LearnerProfile.local())
        self.assertGreater(after["overall"], overview["overall"])
        self.assertEqual(len(after["modules"]), 18)
        self.assertTrue(all(n["credit"] == 0 for n in nodes().values() if n["state"] == "Future"))

    def test_the_path_leads_to_the_next_topic_through_what_it_needs(self):
        all_nodes = [n for level in mastery_map.knowledge_map(LearnerProfile.local()) for n in level]
        route = mastery_map.recommended_path(all_nodes)
        self.assertEqual(route["next"], "net01")
        self.assertEqual(route["path"][-1], route["next"])
        by_id = {n["id"]: n for n in all_nodes}
        for position, key in enumerate(route["path"]):
            for need in by_id[key]["needs"]:
                if need in route["path"]:
                    self.assertLess(route["path"].index(need), position)

    def test_the_page_has_a_list_of_every_topic_without_scripts(self):
        page = self.client.get(reverse("knowledge_map"))
        for node in nodes().values():
            self.assertContains(page, f'data-pick="{node["id"]}"')
        self.assertContains(page, reverse("module", args=["net18"]))
