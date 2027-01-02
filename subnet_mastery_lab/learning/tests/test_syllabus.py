"""The syllabus only claims what exists, and counts only this learner's records."""

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from learning import syllabus
from learning.curriculum import BY_SLUG
from learning.models import LearnerProfile, ModuleProgress
from learning.networking import MODULES
from learning.services import academy, syllabus_progress
from learning.tests.base import SignedInTestCase


class Content(TestCase):
    def test_every_reference_exists(self):
        seen = set()
        for topic in syllabus.TOPICS.values():
            self.assertTrue(set(topic.modules) <= set(MODULES), topic.key)
            self.assertTrue(set(topic.lessons) <= set(BY_SLUG), topic.key)
            self.assertTrue(set(topic.labs) <= set(academy.ALL_LABS), topic.key)
            self.assertTrue(set(topic.needs) <= seen, f"{topic.key} needs something taught later")
            seen.add(topic.key)
        self.assertEqual(len(syllabus.PHASES), 10)

    def test_statuses_are_honest(self):
        for topic in syllabus.TOPICS.values():
            content = topic.modules or topic.lessons or topic.labs
            if topic.status == syllabus.PLANNED:
                self.assertFalse(content or topic.links, topic.key)
            elif topic.status == syllabus.AVAILABLE:
                self.assertTrue(content or topic.links, topic.key)

    def test_every_lesson_and_module_has_a_place(self):
        topics = syllabus.TOPICS.values()
        self.assertEqual({c for t in topics for c in t.modules}, set(MODULES))
        self.assertEqual({c for t in topics for c in t.lessons}, set(BY_SLUG))


class Page(SignedInTestCase):
    def test_a_new_learner_is_told_where_to_start(self):
        page = self.client.get(reverse("syllabus"))
        self.assertContains(page, "Start here:")
        self.assertContains(page, "Planned")
        self.assertEqual(page.context["next_up"]["key"], "frames")
        self.assertIsNone(page.context["resume"])

    def test_progress_comes_from_the_learners_records(self):
        learner = LearnerProfile.local()
        ModuleProgress.objects.create(learner=learner, code="net01")
        self.assertIn("/academy/net01/", syllabus_progress.resume(learner)["url"])
        ModuleProgress.objects.filter(learner=learner).update(completed_at=timezone.now())
        ModuleProgress.objects.create(learner=learner, code="net03", completed_at=timezone.now())
        view = syllabus_progress.view(learner)
        self.assertEqual(view["phases"][1]["done"], 1)
        other = LearnerProfile.objects.create(name="other")
        self.assertEqual(syllabus_progress.view(other)["phases"][1]["done"], 0)

    def test_planned_topics_never_count(self):
        view = syllabus_progress.view(LearnerProfile.local())
        self.assertEqual(view["phases"][6]["countable"], 0)
        self.assertTrue(all(r["state"] is None for r in view["phases"][6]["topics"]))

    def test_filters(self):
        url = reverse("syllabus")
        self.assertEqual([p["number"] for p in self.client.get(url + "?phase=4").context["phases"]], [4])
        found = self.client.get(url + "?q=dhcp").context["phases"]
        self.assertEqual([r["topic"].key for p in found for r in p["topics"]], ["dhcp"])
        self.assertContains(self.client.get(url + "?q=zzzz"), "No topics match")
        planned = self.client.get(url + "?status=planned").context["phases"]
        self.assertTrue(all(r["topic"].status == "planned" for p in planned for r in p["topics"]))
