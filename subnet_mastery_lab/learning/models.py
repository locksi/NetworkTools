from datetime import timedelta

from django.conf import settings
from django.db import models


class LearnerProfile(models.Model):
    """One person's study record. Everything a learner saves hangs off their profile.

    ``user`` is empty only on the profile of the single-user versions, until an
    administrator assigns it with ``manage.py assign_learner``."""

    class Track(models.TextChoices):
        NETWORK_PLUS = "network_plus", "CompTIA Network+"
        CCNA = "ccna", "Cisco CCNA"
        COMBINED = "combined", "Combined Learning"
        FREE = "free", "Free Practice"

    name = models.CharField(max_length=80, default="Learner")
    track = models.CharField(max_length=12, choices=Track.choices, default=Track.COMBINED)
    weekly_goal = models.PositiveSmallIntegerField(default=3)   # study days a week the learner aims for
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    @classmethod
    def for_user(cls, user):
        profile, _ = cls.objects.get_or_create(user=user, defaults={"name": user.get_username()[:80]})
        return profile

    @classmethod
    def local(cls):
        """The profile of the single-user versions (and of tests). Views must not use this.""" 
        profile, _ = cls.objects.get_or_create(pk=1)
        return profile


class LearningModule(models.Model):
    number = models.PositiveSmallIntegerField(unique=True)
    title = models.CharField(max_length=80)

    class Meta:
        ordering = ["number"]

    def __str__(self):
        return f"Module {self.number}: {self.title}"


class LearningTopic(models.Model):
    module = models.ForeignKey(LearningModule, related_name="topics", on_delete=models.CASCADE)
    title = models.CharField(max_length=120)
    # Set for topics that can be practised now; blank means "upcoming".
    practice_slug = models.SlugField(blank=True)
    order = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["module__number", "order"]

    def __str__(self):
        return self.title


class PracticeSession(models.Model):
    class Mode(models.TextChoices):
        DIAGNOSTIC = "diagnostic", "Diagnostic"
        PRACTICE = "practice", "Practice"
        RECALL = "recall", "Active recall"
        LESSON = "lesson", "Lesson"
        CHALLENGE = "challenge", "Challenge"
        REVIEW = "review", "Scheduled review"
        SMART = "smart", "Smart Study"
        INTENSIVE = "intensive", "Intensive Study"
        ASSESS = "assess", "Module assessment"

    learner = models.ForeignKey(LearnerProfile, related_name="sessions", on_delete=models.CASCADE)
    mode = models.CharField(max_length=12, choices=Mode.choices)
    difficulty = models.CharField(max_length=12, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-started_at", "-pk"]
        constraints = [
            # A double click or two tabs cannot open two review or Smart Study sessions.
            models.UniqueConstraint(
                fields=["learner", "mode"],
                condition=models.Q(mode__in=["review", "smart"], completed_at__isnull=True),
                name="one_open_study_session",
            )
        ]


class QuestionAttempt(models.Model):
    """One question shown to the learner, from creation to its final outcome.

    The correct answer is deliberately not stored: the subnet engine derives it.
    """

    session = models.ForeignKey(PracticeSession, related_name="attempts", on_delete=models.CASCADE)
    position = models.PositiveSmallIntegerField(default=1)
    qtype = models.CharField(max_length=16)
    topic = models.CharField(max_length=16)
    difficulty = models.CharField(max_length=12)
    ip = models.GenericIPAddressField(protocol="IPv4")
    prefix = models.PositiveSmallIntegerField()
    hosts_needed = models.PositiveIntegerField(null=True, blank=True)
    params = models.JSONField(default=dict, blank=True)  # inputs for puzzle types, never answers
    stage = models.CharField(max_length=12, blank=True)  # lesson stage

    submissions = models.PositiveSmallIntegerField(default=0)
    first_answer = models.CharField(max_length=64, blank=True)
    last_answer = models.CharField(max_length=64, blank=True)
    response = models.JSONField(default=dict, blank=True)  # latest submission, part by part
    hint = models.TextField(blank=True)
    unsure = models.BooleanField(default=False)  # the learner said so
    help_used = models.BooleanField(default=False)
    is_correct = models.BooleanField(null=True)  # null while the question is open

    created_at = models.DateTimeField(auto_now_add=True)
    shown_at = models.DateTimeField(null=True, blank=True)
    answered_at = models.DateTimeField(null=True, blank=True)
    seconds = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["session_id", "position"]
        constraints = [
            models.UniqueConstraint(fields=["session", "position"], name="unique_position_per_session")
        ]

    @property
    def is_open(self):
        return self.is_correct is None

    @property
    def independent(self):
        """Correct on the first submission with no hint or other help."""
        return bool(self.is_correct) and not self.help_used and self.submissions == 1

    @property
    def outcome_label(self):
        if self.is_open:
            return "Open"
        if self.independent:
            return "Correct (independent)"
        if self.is_correct:
            return "Correct (assisted)"
        return "Incorrect"

    @property
    def topic_label(self):
        from .services.kinds import ALL_TOPICS

        return ALL_TOPICS[self.topic]


class DiagnosticResult(models.Model):
    session = models.OneToOneField(PracticeSession, related_name="result", on_delete=models.CASCADE)
    score = models.PositiveSmallIntegerField()
    total = models.PositiveSmallIntegerField()
    by_topic = models.JSONField()  # {topic: [correct, total]}
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class ConceptMistake(models.Model):
    attempt = models.ForeignKey(QuestionAttempt, related_name="mistakes", on_delete=models.CASCADE)
    category = models.CharField(max_length=32)
    submitted = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class LessonProgress(models.Model):
    """Where the learner is in one lesson. Lesson text lives in ``curriculum.py``."""

    learner = models.ForeignKey(LearnerProfile, related_name="lessons", on_delete=models.CASCADE)
    slug = models.SlugField()
    difficulty = models.CharField(max_length=12, default="beginner")
    step = models.PositiveSmallIntegerField(default=0)  # furthest step reached in this run
    session = models.ForeignKey(PracticeSession, null=True, on_delete=models.SET_NULL, related_name="+")
    check_start = models.PositiveSmallIntegerField(default=0)  # first position of the current check
    check_score = models.PositiveSmallIntegerField(null=True, blank=True)
    check_total = models.PositiveSmallIntegerField(null=True, blank=True)
    check_failed = models.BooleanField(default=False)
    checked_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["learner", "slug"], name="one_progress_per_lesson")]


class ChallengeResult(models.Model):
    """One run of a challenge. Kept apart from practice and assessment statistics."""

    session = models.OneToOneField(PracticeSession, related_name="challenge", on_delete=models.CASCADE)
    slug = models.SlugField()
    difficulty = models.CharField(max_length=12)
    score = models.PositiveSmallIntegerField(null=True, blank=True)  # null until finished
    total = models.PositiveSmallIntegerField()
    parts_correct = models.PositiveSmallIntegerField(null=True, blank=True)
    parts_total = models.PositiveSmallIntegerField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-completed_at", "-pk"]


class ConceptReviewSchedule(models.Model):
    """When a concept (topic) is next due, and the evidence gathered by its reviews."""

    learner = models.ForeignKey(LearnerProfile, related_name="review_schedules", on_delete=models.CASCADE)
    topic = models.CharField(max_length=16)
    stage = models.PositiveSmallIntegerField(default=0)  # current rung of the interval ladder
    due_at = models.DateTimeField()
    learned_at = models.DateTimeField()  # first scored answer
    last_reviewed_at = models.DateTimeField(null=True, blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    successes = models.PositiveIntegerField(default=0)  # successful review stages, ever
    failures = models.PositiveIntegerField(default=0)
    consecutive_failures = models.PositiveSmallIntegerField(default=0)
    longest_delay = models.DurationField(default=timedelta)  # latest success since learning
    focus_prefix = models.PositiveSmallIntegerField(null=True, blank=True)
    version = models.PositiveIntegerField(default=0)  # bumps each time a review is applied

    class Meta:
        ordering = ["due_at"]
        constraints = [models.UniqueConstraint(fields=["learner", "topic"], name="one_schedule_per_concept")]


class ReviewAttempt(models.Model):
    """Marks a question as a scheduled review and records what it did to the schedule."""

    schedule = models.ForeignKey(ConceptReviewSchedule, related_name="reviews", on_delete=models.CASCADE)
    attempt = models.OneToOneField(QuestionAttempt, related_name="review", on_delete=models.CASCADE)
    version = models.PositiveIntegerField()
    stage_before = models.PositiveSmallIntegerField()
    stage_after = models.PositiveSmallIntegerField(null=True, blank=True)
    due_before = models.DateTimeField()
    next_due = models.DateTimeField(null=True, blank=True)
    outcome = models.CharField(max_length=12, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)  # set once, when applied


class AdaptiveStudySession(models.Model):
    """Why a Smart Study session was composed as it was, and where accuracy stood."""

    session = models.OneToOneField(PracticeSession, related_name="study", on_delete=models.CASCADE)
    length = models.CharField(max_length=12)
    reasons = models.JSONField(default=list)
    baseline = models.JSONField(default=dict)  # {topic: independent accuracy before}


class IntensiveStudySession(models.Model):
    """A guided study session. Its questions live in one PracticeSession."""

    learner = models.ForeignKey(LearnerProfile, related_name="intensive_sessions", on_delete=models.CASCADE)
    session = models.OneToOneField(PracticeSession, related_name="intensive", on_delete=models.CASCADE)
    level = models.CharField(max_length=12)
    current = models.PositiveSmallIntegerField(default=1)  # order of the active stage
    paused = models.BooleanField(default=False)
    last_tick = models.DateTimeField(null=True, blank=True)  # when time was last counted
    reasons = models.JSONField(default=list)
    baseline = models.JSONField(default=dict)  # {topic: independent accuracy before}
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    ended_early = models.BooleanField(default=False)

    class Meta:
        ordering = ["-started_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["learner"], condition=models.Q(completed_at__isnull=True), name="one_open_intensive")
        ]


class IntensiveStudyStage(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "To do"
        ACTIVE = "active", "In progress"
        DONE = "done", "Completed"
        SKIPPED = "skipped", "Skipped"

    study = models.ForeignKey(IntensiveStudySession, related_name="stages", on_delete=models.CASCADE)
    order = models.PositiveSmallIntegerField()
    key = models.CharField(max_length=12)
    title = models.CharField(max_length=60)
    planned_minutes = models.PositiveSmallIntegerField()
    target = models.PositiveSmallIntegerField(default=0)  # suggested number of questions
    is_break = models.BooleanField(default=False)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PENDING)
    seconds = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["study_id", "order"]
        constraints = [models.UniqueConstraint(fields=["study", "order"], name="unique_stage_order")]


class NetworkDesignAttempt(models.Model):
    """A submitted Network Design Lab plan. Kept apart from mastery evidence."""

    learner = models.ForeignKey(LearnerProfile, related_name="designs", on_delete=models.CASCADE)
    parent = models.CharField(max_length=18)
    segments = models.JSONField(default=list)  # [{name, hosts, alloc}]
    valid = models.BooleanField(default=False)
    minimal = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class WrittenReflection(models.Model):
    """A typed explanation and the learner's own assessment of it. Never scored."""

    learner = models.ForeignKey(LearnerProfile, related_name="reflections", on_delete=models.CASCADE)
    kind = models.CharField(max_length=16)
    params = models.JSONField(default=dict)
    text = models.TextField()
    checked = models.JSONField(default=list)  # checklist items the learner ticked
    assessed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class ModuleProgress(models.Model):
    """One learner's way through one networking module. Content lives in ``networking``."""

    learner = models.ForeignKey(LearnerProfile, related_name="modules", on_delete=models.CASCADE)
    code = models.CharField(max_length=8)
    opened_at = models.DateTimeField(auto_now_add=True)
    predictions = models.PositiveSmallIntegerField(default=0)
    predictions_right = models.PositiveSmallIntegerField(default=0)
    best_score = models.PositiveSmallIntegerField(null=True, blank=True)  # percent
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["learner", "code"], name="one_progress_per_module")]


class StudyNote(models.Model):
    """The learner's own words about one page. Private, editable and never scored."""

    class Kind(models.TextChoices):
        NOTE = "note", "Note"
        EXPLANATION = "explanation", "My explanation"

    learner = models.ForeignKey(LearnerProfile, related_name="notes", on_delete=models.CASCADE)
    page = models.CharField(max_length=64)  # "module:net07" or "lesson:<slug>"
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.NOTE)
    text = models.TextField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-pk"]
        constraints = [models.UniqueConstraint(fields=["learner", "page", "kind"], name="one_note_per_page_and_kind")]


class Bookmark(models.Model):
    class Kind(models.TextChoices):
        PAGE = "page", "Bookmark"
        CONCEPT = "concept", "Difficult concept"
        REVISE = "revise", "Marked for revision"

    learner = models.ForeignKey(LearnerProfile, related_name="bookmarks", on_delete=models.CASCADE)
    page = models.CharField(max_length=64)
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.PAGE)
    concept = models.CharField(max_length=300, blank=True)  # only for difficult concepts
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [models.UniqueConstraint(fields=["learner", "page", "kind", "concept"], name="one_bookmark_each")]
