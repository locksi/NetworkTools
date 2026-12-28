# Subnet Mastery Lab

A local Django application for learning IPv4 subnetting through problems, diagrams,
puzzles, spaced review, Smart Study and honest progress tracking. **This is Milestone 3.**

## Install and run

You need Python 3.10 or newer. Internet access is needed only to install Django.

macOS / Linux:

```bash
cd subnet_mastery_lab
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Windows (PowerShell):

```powershell
cd subnet_mastery_lab
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Open <http://127.0.0.1:8000/>. Stop the server with Ctrl+C. Next time, activate the
environment and run `python manage.py runserver` again.

**Your progress** is stored in `db.sqlite3` in this folder. Copy that file to back it up;
delete it (then run `migrate`) to start over.

**From a phone on your own network** (no login protects the app, so do this only on a
network you trust): replace `192.168.1.20` with your computer's address.

```bash
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,192.168.1.20 python manage.py runserver 0.0.0.0:8000
```

## Upgrading from an earlier milestone

Stop the server, back up `db.sqlite3`, then from `subnet_mastery_lab/`:

```bash
git pull
python manage.py migrate
python manage.py runserver
```

Migrations `0003_milestone2` and `0004_milestone3` only add fields and tables (and widen the
list of session types). Existing records are kept.

After upgrading to Milestone 3:

* Topics you have already studied appear under **Reviews Due** straight away. None of your
  old answers count as a passed review.
* Topics shown as "Mastered" before will now read **Proficient** or **Retention Pending**
  until you pass the delayed reviews.

## Using it

1. **Diagnostic**: 12 questions, no hints, "I don't know" allowed.
2. **Curriculum**: 17 lessons in Modules 1-5. Each runs Attempt, Explanation, Visualise, Guided
   example, Reconstruct, Practice (3 questions) and a Knowledge check (4 questions).
   Module 6 is an outline until Milestone 4.
3. **Binary Training**: place values, conversions both ways, whole addresses, network/host
   bits, and two bit playgrounds.
4. **Puzzles**: find the network, complete the subnet table, same or different network,
   arrange the subnets, spot the error, boundary challenge.
5. **Challenge Mode**: five scored challenges with one try per question.
6. **Smart Study** and **Reviews Due** (below).
7. **Practice**, **Visual Subnet Lab**, **Active Recall**, **Review My Mistakes** and the
   **Dashboard**.

## How answers are counted

* **Independent**: correct on the first submission with no hint. Everything else that is
  correct is **assisted**. Opening the Visual Subnet Lab, a lesson explanation or a bit
  playground while a question is open makes that question assisted.
* Multi-part questions are graded entry by entry, and count as correct only when every
  entry is right.
* The first attempt and the reconstruct step of a lesson are not counted in statistics.
* Challenge scores are kept apart from practice accuracy and mastery.
* Reference pages are locked while a diagnostic, recall set, knowledge check or challenge
  is unfinished.
* **Lesson completed**: at least 3 of the 4 check questions independently correct.
  **Needs review**: a failed check, or under 60% on the lesson's question types in later
  answers (3 or more). Every lesson is open; prerequisites are advice.
* **Level**: from your diagnostic score (7+ Intermediate, 10+ Advanced) and topics mastered.
* Solving time runs from when a question is first shown; it is capped at 10 minutes.
* Mistake categories come from fixed rules that compare your answer with related values.
  No AI is involved.

## Smart Study

Choose Quick (about 5 minutes), Standard (15) or Focused (20). Nothing is cut off at the
time shown. With 10 or more timed answers, the number of questions comes from your recent
median pace; otherwise it is 5, 12 or 16.

A session is built in this order:

1. **Scheduled reviews** that are due (at most half the session, and never more than 6).
2. **Focus practice** on up to three weak concepts, at most 5 questions each, with
   **mixed practice** filling any time left.
3. **Something new**: the next topic you have not practised, or a harder question on a solid one.
4. **Recap**: 1-3 questions, one try, no help.

Practice and new questions allow a hint and a second try. **Pause** keeps your place.
**Stop** ends the session and discards only unanswered questions.

Topics are ranked: review due, repeated errors or uncertainty, diagnostic misses, studied
but not yet independent, next in the curriculum, then upkeep. Each comes with the reason,
taken from your records.

**Difficulty** is per topic. The last 5 answers at the current level are considered: 5
answers with 4 or more confident and independent moves you up; 4 answers with 40% or fewer
moves you down. Success on harder questions also counts upwards, and misses on easier ones
downwards. A topic answered perfectly in the diagnostic starts at Intermediate.

## Spaced review

Reviews are per topic and always use new questions, one try, no help. After a miss, the
next review uses the same prefix length where the question type allows.

| Review stage | Due |
|---|---|
| 1 | 4 hours after you first study the topic |
| 2 | 1 day after the previous successful review |
| 3 | 3 days after |
| 4 | 7 days after |
| 5, 6, 7+ | 14, 30, then every 60 days |

| Result | Effect |
|---|---|
| Correct, no help, not marked unsure | Next stage |
| Correct but helped or unsure | Stage unchanged, again in 1 day |
| Wrong or "I don't know" | Back one stage, again in 4 hours |
| Missed twice in a row | Back to the start, again in 2 hours, with the explanation shown |

Times between 22:00 and 07:00 move to 07:00 in your browser's time zone
(`America/Jamaica` if it reports none; set `SUBNET_LAB_TIME_ZONE` to change that default).
A missed review stays due. There are no notifications: the app works it out when you open it.

Only review questions move a schedule forward. Two or more misses in your last three
answers on a topic bring its review forward. The diagnostic and challenges are reported
separately and do not create schedules.

## Proficiency, mastery and retention

| State | Meaning |
|---|---|
| Not Started | No scored answers |
| Learning | Not yet consistently independent |
| Proficient | 5+ answers, 80%+ of the last 10 independently correct |
| Retention Pending | 10+ answers at 90%+, delayed evidence still missing |
| Mastered | The above, on 2+ days, 2+ passed reviews, one of them 3+ days after you began, and no miss since |
| Needs Review | Was proficient, now below 70% or missed two reviews in a row |

The dashboard shows three things separately: **initial understanding** (answered correctly,
help allowed), **independent proficiency**, and **retained proficiency** (a review passed a
day or more after you began). Retention labels (Not Yet Demonstrated, Developing,
Retaining, Strong Retention, Review Overdue) summarise the evidence; they are not a
probability of remembering.

All thresholds are in `learning/learning_config.py`.

## Not built yet

Test My Mastery, VLSM and route summarisation, the intensive study timetable, written
self-explanations, and CSV/JSON export.

## Known limitations

* The thresholds and intervals are sensible study rules, not values tuned to you.
* There are only 8 topics, so a review covers a whole topic rather than each prefix.
* A review is one question per topic, so a single slip or lucky guess moves the schedule.
* Question counts for short sessions are estimates.
* Single-user and local: no accounts, hosting or notifications.

## Layout

```
learning/curriculum.py                  lesson text and question lists
learning/presenters.py                  question pages and submissions
learning/views.py, views_learning.py    pages
learning/services/subnet_engine.py      pure Python calculations (no Django)
learning/services/kinds/                every question type: generate, grade, hint, explain
learning/services/lessons.py            lesson progress and recommendations
learning/services/challenges.py         challenge runs and results
learning/services/progress_tracker.py   recording and statistics
learning/services/spaced_repetition.py  review schedules
learning/services/adaptive_engine.py    difficulty and study priorities
learning/services/retention_tracker.py  proficiency, mastery and retention labels
learning/services/study_planner.py      review and Smart Study sessions
learning/learning_config.py             every threshold and interval
learning/static/learning/js/            diagrams, bit playgrounds, block placement
```

Correct answers are never stored or sent to the browser before you submit: each is
recalculated on the server from the question's parameters.

## Tests

```bash
python manage.py test
```

Before hosting this anywhere public, add authentication and set `DJANGO_SECRET_KEY`,
`DJANGO_DEBUG=0` and `DJANGO_ALLOWED_HOSTS`, with a proper static file server.
