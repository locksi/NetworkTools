"""Every threshold used by adaptive learning, review scheduling and mastery.

These are study heuristics chosen to be easy to understand and change. They are
not measured probabilities of remembering anything.
"""

from datetime import timedelta

# --- spaced review -----------------------------------------------------------
# REVIEW_INTERVALS[n] is the wait before review stage n+1, counted from the
# previous success (from first learning for stage 1). The last value repeats.
REVIEW_INTERVALS = (
    timedelta(hours=4),
    timedelta(days=1),
    timedelta(days=3),
    timedelta(days=7),
    timedelta(days=14),
    timedelta(days=30),
    timedelta(days=60),
)
HELD_INTERVAL = timedelta(days=1)          # correct, but helped or unsure
FAILED_INTERVAL = timedelta(hours=4)       # wrong or "I don't know"
REPEATED_FAILURE_INTERVAL = timedelta(hours=2)
REPEATED_FAILURES = 2                      # also triggers a targeted explanation
STUDY_HOURS = (7, 22)                      # reviews never fall due overnight
OVERDUE_AFTER = timedelta(days=1)
REVIEW_BATCH = 6                           # most reviews offered in one sitting

# --- proficiency and mastery ---------------------------------------------------
ACCURACY_WINDOW = 10
PROFICIENT_ATTEMPTS, PROFICIENT_ACCURACY = 5, 80
MASTERY_ATTEMPTS, MASTERY_ACCURACY = 10, 90
MASTERY_DAYS = 2
MASTERY_DISTINCT_QUESTIONS = 8             # networking topics have fixed question banks
MODULE_QUESTIONS, MODULE_PASS = 6, 80      # module assessment length and pass mark (percent)
MASTERY_DELAYED_SUCCESSES = 2
MASTERY_LONG_DELAY = timedelta(days=3)     # at least one success this long after learning
WEAKENED_ACCURACY = 70                     # a once-proficient topic below this needs review
RETAINED_DELAY = timedelta(days=1)
STRONG_SUCCESSES, STRONG_DELAY = 4, timedelta(days=7)

# --- adaptive difficulty ------------------------------------------------------
DIFFICULTY_WINDOW = 5
PROMOTE_MIN_ANSWERS, PROMOTE_RATE = 5, 0.8
DEMOTE_MIN_ANSWERS, DEMOTE_RATE = 4, 0.4

# --- priorities ---------------------------------------------------------------
RECENT_WINDOW = 6
REPEATED_ERRORS = 2
REPEATED_UNSURE = 2

# --- smart study ----------------------------------------------------------------
# key -> (label, minutes, question count when there is too little timing data,
#         most questions, new or harder questions)
SESSION_LENGTHS = {
    "quick": ("Quick Review", 5, 5, 8, 1),
    "standard": ("Standard Practice", 15, 12, 20, 2),
    "focused": ("Focused Study", 20, 16, 25, 3),
}
TIMING_MIN_SAMPLES = 10
TIMING_SAMPLE = 30
MIN_SECONDS_PER_QUESTION = 20              # leaves time to read the feedback
MIN_QUESTIONS = 4
MAX_PER_CONCEPT = 5                        # most practice questions on one concept per session

# --- intensive study ----------------------------------------------------------
# (key, title, is_break, suggested questions)
INTENSIVE_STAGES = (
    ("assess", "Initial assessment", False, 6),
    ("found", "Foundations and guided practice", False, 12),
    ("break", "Break", True, 0),
    ("solo", "Independent subnetting", False, 14),
    ("break", "Break", True, 0),
    ("design", "Applied subnet design", False, 6),
    ("break", "Break", True, 0),
    ("practical", "Practical networking", False, 10),
    ("final", "Final independent assessment", False, 8),
)
# Planned minutes per stage, by proficiency. Each row totals 180.
INTENSIVE_MINUTES = {
    "beginner": (10, 40, 5, 35, 5, 30, 5, 35, 15),
    "intermediate": (10, 30, 5, 35, 5, 40, 5, 35, 15),
    "proficient": (10, 15, 5, 35, 5, 45, 5, 45, 15),
}
IDLE_CAP_SECONDS = 300                     # longest gap counted between two signs of activity
EXTRA_QUESTIONS = 3                        # added by "keep practising"
