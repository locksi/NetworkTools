# Subnet Mastery Lab

A local Django application for learning IPv4 subnetting through problems, diagrams,
active recall and honest progress tracking. **This is Milestone 1.**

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

## Using it

1. **Diagnostic**: 12 questions, no hints, "I don't know" allowed.
2. **Start Learning**: a problem on your weakest topic.
3. **Practice Subnetting**: choose a question type and difficulty. Two tries, a hint after
   the first miss, a worked solution and diagram after the second, then a similar question.
4. **Visual Subnet Lab**: any address and any prefix from /0 to /32.
5. **Active Recall**: 10 mixed questions, one try each, no help.
6. **Review My Mistakes** and the **Dashboard**.

## How answers are counted

* **Independent**: correct on the first submission with no hint. Everything else that is
  correct is **assisted**. Opening the Visual Subnet Lab while a practice question is open
  makes that question assisted.
* The Lab and Review My Mistakes are locked while a diagnostic or recall set is unfinished.
* **Mastered**: at least 5 practice or recall answers in the topic, at least 90% of the last
  10 independently correct, on at least two different days.
* **Level**: from your diagnostic score (7+ Intermediate, 10+ Advanced) and topics mastered.
* Solving time runs from when a question is first shown; it is capped at 10 minutes.
* Mistake categories come from fixed rules that compare your answer with related values.
  No AI is involved.

## Not in Milestone 1

Challenge Mode and Test My Mastery (shown as "upcoming"), scheduled spaced reviews,
adaptive difficulty (Start Learning always begins at beginner), binary conversion exercises
(so no "binary conversion error" category yet), same-network and subnet-table puzzles,
written self-explanations, guided study modes, VLSM and CSV/JSON export.

## Layout

```
learning/services/subnet_engine.py      pure Python calculations (no Django)
learning/services/question_generator.py randomised questions
learning/services/answer_validator.py   checking, mistake rules, hints, solutions
learning/services/progress_tracker.py   recording and statistics
learning/services/visualization.py      data for the diagram
learning/static/learning/js/viz.js      draws the diagram (no subnet maths)
```

Correct answers are never stored or sent to the browser before you submit: each is
recalculated on the server from the question's address and prefix.

## Tests

```bash
python manage.py test
```

Before hosting this anywhere public, add authentication and set `DJANGO_SECRET_KEY`,
`DJANGO_DEBUG=0` and `DJANGO_ALLOWED_HOSTS`, with a proper static file server.
