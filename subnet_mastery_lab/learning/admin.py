from django.contrib import admin

from .models import LearnerProfile


@admin.register(LearnerProfile)
class LearnerProfileAdmin(admin.ModelAdmin):
    """Which account owns which study record. The records themselves are private."""

    list_display = ("name", "user", "created_at")
    fields = ("name", "user")
    readonly_fields = ("user",)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
