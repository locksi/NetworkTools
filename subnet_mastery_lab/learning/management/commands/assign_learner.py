"""Give the progress saved by a single-user version to an account."""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from learning.models import LearnerProfile


def records(profile):
    """{kind of record: how many} for everything that belongs to one profile."""
    found = {}
    for relation in LearnerProfile._meta.related_objects:
        count = relation.related_model.objects.filter(**{relation.field.name: profile}).count()
        if count:
            found[str(relation.related_model._meta.verbose_name_plural)] = count
    return found


def describe(profile):
    owner = profile.user.get_username() if profile.user else "nobody"
    held = ", ".join(f"{n} {kind}" for kind, n in records(profile).items()) or "no records"
    return f"profile {profile.pk} “{profile.name}”, owned by {owner}: {held}"


class Command(BaseCommand):
    help = "List learner profiles, or assign one that nobody owns to a user. Nothing is merged or overwritten."

    def add_arguments(self, parser):
        parser.add_argument("username", nargs="?", help="account that receives the profile; omit to only list")
        parser.add_argument("--profile", type=int, default=1, help="profile number (default 1, the single-user one)")

    @transaction.atomic
    def handle(self, username=None, profile=1, **options):
        if not username:
            for item in LearnerProfile.objects.select_related("user").order_by("pk"):
                self.stdout.write(describe(item))
            return
        user = get_user_model().objects.filter(username=username).first()
        if not user:
            raise CommandError(f"There is no user called {username}. Create it first: manage.py createsuperuser")
        source = LearnerProfile.objects.filter(pk=profile).first()
        if not source:
            raise CommandError(f"There is no learner profile {profile}.")
        if source.user == user:
            self.stdout.write(f"{username} already owns it. {describe(source)}")
            return
        if source.user:
            raise CommandError(f"That profile already belongs to {source.user.get_username()}. Nothing was changed.")
        current = LearnerProfile.objects.filter(user=user).first()
        if current and records(current):
            raise CommandError(f"{username} already has study records ({describe(current)}). Records are never "
                               "merged: assign the old profile to an account that has not been used.")
        if current:     # the empty profile made when the account first signed in
            current.delete()
            self.stdout.write(f"Removed the empty profile {username} was given at first sign-in.")
        source.user = user
        source.save(update_fields=["user"])
        self.stdout.write(self.style.SUCCESS(f"Done: {describe(source)}"))
