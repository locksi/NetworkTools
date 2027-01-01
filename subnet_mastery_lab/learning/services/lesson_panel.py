"""The side panel of a module lesson: where it stands, from stored evidence only."""

from simulator.services.catalogue import ALL_LABS

from . import modules

READING_WPM = 180
QUESTIONS_MINUTES = 12
LAB_MINUTES = 12


def minutes(content):
    """An estimate for planning: reading time, the question set and each associated lab."""
    text = " ".join([content["beginner"], content["technical"], content["example"],
                     *(q + " " + a for q, a in content["worked"]), *content["summary"]])
    return round((len(text.split()) / READING_WPM + QUESTIONS_MINUTES + LAB_MINUTES * len(content["labs"])) / 5) * 5


def build(learner, code, content, row, all_rows):
    progress = row["progress"]
    passed = set(learner.lab_attempts.exclude(completed_at=None).values_list("slug", flat=True))
    labs = [{"slug": s, "title": ALL_LABS[s].title, "passed": s in passed} for s in content["labs"]]
    steps = [
        ("Made a prediction", bool(progress and progress.predictions)),
        ("Answered practice or assessment questions", row["stats"]["attempted"] > 0),
        ("Passed an associated lab", any(lab["passed"] for lab in labs)),
        ("Explained it in your own words", learner.notes.filter(page=f"module:{code}", kind="explanation").exists()),
        ("Module completed", row["status"] == modules.COMPLETED),
    ]
    following = modules.next_module(learner, [r for r in all_rows if r["code"] != code])
    review = learner.review_schedules.filter(topic=code).first()
    return {"steps": steps, "done": sum(done for _, done in steps), "minutes": minutes(content), "labs": labs,
            "next": following, "review": review}
