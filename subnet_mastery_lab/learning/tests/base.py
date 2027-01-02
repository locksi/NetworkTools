from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from learning.models import LearnerProfile


def sign_in(client, username="tester"):
    """Sign in an account that owns the profile the tests fill through ``LearnerProfile.local()``."""
    user, _ = get_user_model().objects.get_or_create(username=username)
    profile = LearnerProfile.local()
    if profile.user_id is None:
        profile.user = user
        profile.save(update_fields=["user"])
    client.force_login(user)
    return user


class SignedInTestCase(TestCase):
    def _callSetUp(self):
        sign_in(self.client)
        super()._callSetUp()


def fresh_browser():
    """Another browser, signed in to the same account."""
    client = Client()
    sign_in(client)
    return client
