"""The one description of the application's navigation: sidebar, breadcrumbs and page search use it."""

from django.urls import reverse

# (key, label, url name, icon, other url names that belong to this entry)
GROUPS = (
    ("Overview", (
        ("dashboard", "Dashboard", "dashboard", "layout-dashboard", ()),
        ("continue", "Continue Learning", "continue", "circle-play", ()),
    )),
    ("Learn", (
        ("syllabus", "Networking Syllabus", "syllabus", "waypoints", ()),
        ("academy", "Learning Academy", "academy", "graduation-cap", ("module",)),
        ("subnet", "Subnet Mastery", "subnet_hub", "binary", (
            "mastery", "start", "diagnostic", "diagnostic_result", "practice", "practice_question", "binary",
            "puzzles", "curriculum", "lesson", "explorer", "design", "design_attempt", "design_demo", "explain", "reflection", "recall",
            "recall_session")),
        ("map", "Knowledge Map", "knowledge_map", "waypoints", ()),
    )),
    ("Practise", (
        ("simulator", "Network Simulator", "simulator", "network", ("workspace", "sim_manage")),
        ("labs", "Practical Labs", "labs", "flask-conical", ()),
        ("troubleshoot", "Troubleshooting", "troubleshoot", "wrench", ()),
    )),
    ("Study", (
        ("notes", "Notes and Bookmarks", "notes", "bookmark", ()),
        ("study", "Smart Study", "study", "brain", ("study_play",)),
        ("intensive", "Intensive Study", "intensive", "timer", ("intensive_play",)),
        ("review", "Reviews Due", "review", "calendar-clock", ()),
    )),
    ("Assess", (
        ("challenge", "Challenge Mode", "challenge", "trophy", ("challenge_play",)),
        ("assessments", "Available Assessments", "assessments", "clipboard-check", ("assessment",)),
    )),
    ("Analytics", (
        ("progress", "Progress", "progress", "chart-column", ()),
        ("performance", "Performance", "performance", "activity", ()),
        ("mistakes", "Common Mistakes", "mistakes", "triangle-alert", ()),
    )),
    ("System", (
        ("settings", "Settings", "settings", "settings", ()),
        ("help", "Help", "help", "circle-question-mark", ()),
    )),
)


def menu(url_name, override=None):
    """The sidebar groups with the active entry marked, and (group, entry) for breadcrumbs."""
    groups, current = [], None
    for group, entries in GROUPS:
        items = []
        for key, label, name, icon, also in entries:
            active = key == override if override else url_name == name or url_name in also
            item = {"key": key, "label": label, "url": reverse(name), "icon": icon, "active": active,
                    "is_page": url_name == name}
            if active:
                current = {"group": group, "item": item}
            items.append(item)
        groups.append({"label": group, "items": items})
    return groups, current
