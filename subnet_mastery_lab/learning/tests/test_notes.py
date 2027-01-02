from django.test import TestCase
from django.urls import reverse

from ..models import Bookmark, LearnerProfile, ModuleProgress, StudyNote
from ..networking import MODULES
from ..services import modules
from learning.tests.base import SignedInTestCase as TestCase  # noqa: F811

KEY = "module:net07"


class NotesAndBookmarks(TestCase):
    def note(self, text, kind="note", page=KEY):
        return self.client.post(reverse("save_note"), {"page": page, "kind": kind, "text": text})

    def test_a_note_is_written_edited_and_emptied(self):
        self.note("first")
        self.note("second")
        self.assertEqual([n.text for n in StudyNote.objects.all()], ["second"])
        self.assertContains(self.client.get(reverse("module", args=["net07"])), "second")
        self.note("   ")
        self.assertEqual(StudyNote.objects.count(), 0)

    def test_writing_and_opening_award_nothing(self):
        learner = LearnerProfile.local()
        before = modules.rows(learner)
        self.client.get(reverse("module", args=["net07"]))
        self.note("A long and confident explanation.", kind="explanation")
        self.assertEqual([r["status"] for r in modules.rows(learner)], [r["status"] for r in before])
        self.assertIsNone(ModuleProgress.objects.get(code="net07").completed_at)

    def test_bookmarks_toggle_and_are_listed(self):
        concept = MODULES["net07"]["mistakes"][0]
        for data in ({"kind": "page"}, {"kind": "revise"}, {"kind": "concept", "concept": concept}):
            self.client.post(reverse("bookmark"), {"page": KEY, **data})
        page = self.client.get(reverse("notes"))
        self.assertContains(page, "Marked for revision")
        self.assertContains(page, MODULES["net07"]["title"])
        self.client.post(reverse("bookmark"), {"page": KEY, "kind": "page"})
        self.assertEqual(sorted(Bookmark.objects.values_list("kind", flat=True)), ["concept", "revise"])

    def test_unknown_pages_kinds_and_concepts_are_refused(self):
        for data in ({"page": "module:nope", "kind": "page"}, {"page": KEY, "kind": "star"},
                     {"page": KEY, "kind": "concept", "concept": "invented"}, {"page": KEY, "kind": "page", "concept": "x"}):
            with self.subTest(data):
                self.assertEqual(self.client.post(reverse("bookmark"), data).status_code, 404)
        self.assertEqual(self.note("x", page="lesson:nope").status_code, 404)

    def test_notes_are_locked_during_an_assessment(self):
        self.note("the answer is 42")
        self.client.post(reverse("diagnostic"))
        session = LearnerProfile.local().sessions.first()
        if session:
            self.client.get(reverse("diagnostic"))
            self.assertNotContains(self.client.get(reverse("notes"), follow=True), "the answer is 42")

    def test_text_is_escaped(self):
        self.note("<script>x</script>")
        self.assertNotContains(self.client.get(reverse("notes")), "<script>x</script>")

    def test_every_module_page_has_its_ten_sections(self):
        for code in MODULES:
            with self.subTest(code):
                page = self.client.get(reverse("module", args=[code]))
                for anchor in ("objectives", "concept", "demo", "example", "observe", "guided", "independent",
                               "check", "explain", "summary", "notes"):
                    self.assertContains(page, f'id="{anchor}"')
