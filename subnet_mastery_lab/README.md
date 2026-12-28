# Subnet Mastery Lab

A local Django application for learning IPv4 subnetting through problems, diagrams,
puzzles, active recall and honest progress tracking. **This is Milestone 2.**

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

## Upgrading from Milestone 1

Stop the server, back up `db.sqlite3`, then from `subnet_mastery_lab/`:

```bash
git pull
python manage.py migrate
python manage.py runserver
```

Migration `0003_milestone2` only adds fields and tables. Existing records are kept.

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
6. **Practice**, **Visual Subnet Lab**, **Active Recall**, **Review My Mistakes** and the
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
* **Mastered** (per topic): at least 5 scored answers, at least 90% of the last 10
  independently correct, on at least two different days.
* **Level**: from your diagnostic score (7+ Intermediate, 10+ Advanced) and topics mastered.
* Solving time runs from when a question is first shown; it is capped at 10 minutes.
* Mistake categories come from fixed rules that compare your answer with related values.
  No AI is involved.

## Not built yet

Test My Mastery, scheduled spaced reviews, weakness-based question selection (Start
Learning still begins at beginner), written self-explanations, guided study modes, VLSM
and route summarisation, and CSV/JSON export.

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
