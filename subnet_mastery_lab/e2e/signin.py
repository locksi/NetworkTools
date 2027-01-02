"""The account the browser suites work as. It owns learner profile 1, so seeded records are its own."""

import subprocess
import sys

NAME, PASSWORD = "suite", "Suite-Pass-42!"
SCRIPT = f"""
from django.contrib.auth import get_user_model
from learning.models import LearnerProfile
user, _ = get_user_model().objects.get_or_create(username="{NAME}")
user.set_password("{PASSWORD}")
user.save()
profile = LearnerProfile.local()
if profile.user_id is None:
    profile.user = user
    profile.save()
"""


def create(app, env=None):
    subprocess.run([sys.executable, "manage.py", "shell", "-c", SCRIPT], cwd=app, env=env, check=True,
                   stdout=subprocess.DEVNULL)


def sign_in(page, base, name=NAME, password=PASSWORD):
    page.goto(base + "/accounts/login/")
    page.get_by_label("Username").fill(name)
    page.get_by_label("Password").fill(password)
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_url(lambda url: "/accounts/login/" not in url)
