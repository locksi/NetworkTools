"""Lesson progress: steps, completion, review flags and recommendations."""

from django.db import transaction
from django.utils import timezone

from ..curriculum import BY_SLUG, LESSONS, MODULE_6_OUTLINE, MODULES
from ..models import DiagnosticResult, LessonProgress, PracticeSession, QuestionAttempt
from . import kinds
from . import progress_tracker as tracker

STEPS = ("intro", "explain", "demo", "example", "reconstruct", "practice", "check", "result")
STEP_LABELS = {
    "intro": "Attempt", "explain": "Explanation", "demo": "Visualise", "example": "Guided example",
    "reconstruct": "Reconstruct", "practice": "Practice", "check": "Knowledge check", "result": "Result",
}
READING_STEPS = ("explain", "demo", "example")
QUESTION_STEPS = ("intro", "reconstruct", "practice", "check")
PASS_MARK = 0.75

NOT_STARTED, IN_PROGRESS, COMPLETED, NEEDS_REVIEW = "Not started", "In progress", "Completed", "Needs review"
REVIEW_WINDOW, REVIEW_MIN, REVIEW_ACCURACY = 5, 3, 0.6


def _stage(step):
    return {"reconstruct": "guided"}.get(step, step)


def _new_session(learner):
    return PracticeSession.objects.create(learner=learner, mode=PracticeSession.Mode.LESSON)


@transaction.atomic
def open_lesson(learner, lesson):
    """Progress row for a lesson, starting a run if there is none."""
    progress, _ = LessonProgress.objects.get_or_create(learner=learner, slug=lesson.slug)
    if progress.session_id is None:
        progress.session = _new_session(learner)
        progress.step = 0
        progress.save()
    return progress


@transaction.atomic
def restart(progress, difficulty):
    """Study a lesson again with new questions; past results are kept."""
    if progress.session_id:
        progress.session.attempts.filter(is_correct=None).delete()
    progress.session = _new_session(progress.learner)
    progress.step, progress.check_start = 0, 0
    progress.difficulty = difficulty
    progress.save()


def stage_attempts(progress, step):
    query = progress.session.attempts.filter(stage=_stage(step))
    if step == "check":
        query = query.filter(position__gte=progress.check_start)
    return query.order_by("position")


@transaction.atomic
def ensure_questions(progress, lesson, step):
    if stage_attempts(progress, step).exists():
        return
    qtypes = {
        "intro": (lesson.intro,),
        "reconstruct": (lesson.example["qtype"],),
        "practice": lesson.practice,
        "check": lesson.check,
    }[step]
    first = tracker.add_questions(progress.session, qtypes, progress.difficulty, _stage(step))
    if step == "check":
        progress.check_start = first
        progress.save()


def stage_done(progress, step):
    if step not in QUESTION_STEPS:
        return True
    attempts = stage_attempts(progress, step)
    return attempts.exists() and not attempts.filter(is_correct=None).exists()


def advance(progress, step):
    """Move past ``step`` if its questions are finished. Returns the step to show."""
    index = STEPS.index(step)
    if not stage_done(progress, step):
        return step
    if index + 1 > progress.step:
        progress.step = index + 1
        progress.save()
    return STEPS[index + 1]


def skip_to_check(progress):
    progress.step = max(progress.step, STEPS.index("check"))
    progress.save()


def record_check(progress):
    """Apply the completion rule once every check question is closed."""
    attempts = list(stage_attempts(progress, "check"))
    if not attempts or any(a.is_open for a in attempts):
        return False
    score = sum(a.independent for a in attempts)
    now = timezone.now()
    progress.check_score, progress.check_total, progress.checked_at = score, len(attempts), now
    progress.check_failed = score < PASS_MARK * len(attempts)
    if not progress.check_failed and progress.completed_at is None:
        progress.completed_at = now
    progress.step = STEPS.index("result")
    progress.save()
    return True


@transaction.atomic
def abandon_check(progress):
    stage_attempts(progress, "check").filter(is_correct=None).delete()
    last = progress.session.attempts.order_by("-position").first()
    progress.check_start = last.position + 1 if last else 1
    progress.step = STEPS.index("check")
    progress.save()


# --- status -----------------------------------------------------------------------

def _slipping(progress, lesson, recent):
    """Later answers on this lesson's question types have become unreliable."""
    if progress.checked_at is None:
        return False
    types = set(lesson.check)
    mine = [a for a in recent if a.qtype in types and a.answered_at > progress.checked_at][-REVIEW_WINDOW:]
    return len(mine) >= REVIEW_MIN and sum(a.independent for a in mine) / len(mine) < REVIEW_ACCURACY


def status_of(progress, lesson, recent):
    if progress is None:
        return NOT_STARTED
    if progress.check_failed:
        return NEEDS_REVIEW
    if progress.completed_at:
        return NEEDS_REVIEW if _slipping(progress, lesson, recent) else COMPLETED
    if progress.step == 0 and not QuestionAttempt.objects.filter(
            session=progress.session_id, is_correct__isnull=False).exists():
        return NOT_STARTED
    return IN_PROGRESS


def overview(learner):
    """Every lesson with its status, grouped by module, plus the recommendation."""
    rows = {p.slug: p for p in learner.lessons.all()}
    recent = tracker.answered_attempts(learner)
    items = []
    for lesson in LESSONS:
        progress = rows.get(lesson.slug)
        items.append({"lesson": lesson, "progress": progress, "status": status_of(progress, lesson, recent)})
    done = {i["lesson"].slug for i in items if i["progress"] and i["progress"].completed_at}
    for item in items:
        item["missing"] = [BY_SLUG[s].title for s in item["lesson"].prerequisites if s not in done]

    modules = []
    for number, title in MODULES.items():
        mine = [i for i in items if i["lesson"].module == number]
        completed = sum(i["status"] == COMPLETED for i in mine)
        modules.append({
            "number": number, "title": title, "lessons": mine, "completed": completed, "total": len(mine),
            "percent": round(100 * completed / len(mine)) if mine else 0,
            "outline": MODULE_6_OUTLINE if number == 6 else (),
        })
    return {"modules": modules, "items": items, "recommended": recommend(learner, items)}


def recommend(learner, items):
    """Review first, then what is under way, then the next lesson worth starting."""
    for wanted, reason in ((NEEDS_REVIEW, "recent answers show it needs another look"),
                           (IN_PROGRESS, "you have started it")):
        for item in items:
            if item["status"] == wanted:
                return {**item, "reason": reason}

    diagnostic = DiagnosticResult.objects.filter(session__learner=learner).first()
    solid = set()
    if diagnostic:
        solid = {t for t, (right, total) in diagnostic.by_topic.items() if total and right == total}
    fresh = [i for i in items if i["status"] == NOT_STARTED]
    ready = [i for i in fresh if not i["missing"]]
    for item in ready:
        topics = {kinds.get(q).topic for q in item["lesson"].check}
        if not topics <= solid:
            return {**item, "reason": "it is the next lesson whose prerequisites you have completed"}
    if fresh:
        return {**(ready or fresh)[0], "reason": "it is the next lesson you have not done"}
    return None
