import zoneinfo

from django.conf import settings
from django.utils import timezone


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
