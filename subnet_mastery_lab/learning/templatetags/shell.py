from django import template
from django.templatetags.static import static
from django.utils.html import format_html

from ..navigation import menu

register = template.Library()


@register.simple_tag
def icon(name, extra=""):
    """A decorative icon from the local sprite. Give the control its own text or label."""
    return format_html('<svg class="icon {}" aria-hidden="true" focusable="false"><use href="{}#{}"/></svg>',
                       extra, static("learning/icons.svg"), name)


@register.simple_tag(takes_context=True)
def navigation(context):
    match = getattr(context.get("request"), "resolver_match", None)
    groups, current = menu(match.url_name if match else None, context.get("nav_key"))
    return {"groups": groups, "current": current}
