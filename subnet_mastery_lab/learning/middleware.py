import zoneinfo

from django.conf import settings
from django.contrib.auth.middleware import LoginRequiredMiddleware
from django.http import JsonResponse
from django.utils import timezone
from django.utils.cache import patch_cache_control

from .models import LearnerProfile


class SignInRequiredMiddleware(LoginRequiredMiddleware):
    """Nothing is public except the views marked ``login_not_required``."""

    def handle_no_permission(self, request, view_func):
        if request.content_type == "application/json":  # a page still open after signing out
            return JsonResponse({"error": "You have been signed out. Reload the page and sign in again.",
                                 "code": "signin"}, status=401)
        return super().handle_no_permission(request, view_func)


class LearnerMiddleware:
    """``request.learner`` is the signed-in user's own profile; views filter everything by it."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        signed_in = request.user.is_authenticated
        if signed_in:
            request.learner = LearnerProfile.for_user(request.user)
        response = self.get_response(request)
        if signed_in:       # nothing of one person's stays in the browser for the next
            patch_cache_control(response, private=True, no_store=True)
        return response


class BrowserTimezoneMiddleware:
    """Count study days (streaks, later-day checks) in the learner's own time zone.

    app.js stores the browser's zone name in the ``tz`` cookie.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            timezone.activate(zoneinfo.ZoneInfo(request.COOKIES.get("tz") or settings.TIME_ZONE))
        except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError):
            timezone.deactivate()
        try:
            return self.get_response(request)
        finally:
            timezone.deactivate()
