# Accounts and private data

## How it works

* Django's own authentication. There is no sign-up page; an administrator creates accounts.
* Every page and API requires a signed-in user (`LoginRequiredMiddleware`), except sign-in and sign-out.
* Each account has one `LearnerProfile`. Saved networks, terminals, command history, labs, answers,
  lessons, notes, bookmarks, troubleshooting and review schedules all belong to a profile, and views
  only look records up through the signed-in user's profile. Someone else's address answers "not found".
* Browser storage holds only display choices (theme, menu, panel sizes, terminal text size).
* Sessions last 14 days from sign-in (`DJANGO_SESSION_DAYS`), also after closing the browser. Signing
  out ends one; changing or resetting a password ends the account's other sessions; disabling an
  account shuts it out on its next request.

## Administration

Run these in the app folder. With Docker, put `sudo docker compose exec lab` in front.

| Task | Command |
|---|---|
| Create the first administrator | `python manage.py createsuperuser` |
| Create a user | `/admin/` → Users → Add user (leave "staff" unticked for learners) |
| Reset a password | `python manage.py changepassword USERNAME`, or the user's page in `/admin/` |
| Disable access | `/admin/` → Users → the user → untick **Active** (keeps their data) |
| See who owns which records | `python manage.py assign_learner` |

Do not delete a user to block them: deleting an account deletes its study records. The administration
pages show accounts and which profile belongs to whom, not the contents of anyone's work. Whoever
controls the server can still read the database.

Sign-in attempts are not rate limited by the application. Limit them at the HTTPS proxy and use long
passwords.

## Records from the single-user version

They stay in learner profile 1, owned by nobody, until you assign them. Signing in never claims them.

```bash
python manage.py assign_learner
```

```bash
python manage.py assign_learner USERNAME
```

The first lists profiles and what each holds; the second gives profile 1 to that account. It refuses if
the account already has records (nothing is merged) or the profile already has an owner.
