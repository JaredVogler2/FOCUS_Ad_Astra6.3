"""Navigation metadata shared by the iOS and Classic workspaces.

The catalog describes destinations, never authorization. The API checks the
caller's identity and grants on every request, including deep links.
"""

from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from focus.config import Settings


class View(NamedTuple):
    id: str
    label: str
    group: str
    icon: str


VIEWS = (
    View("team-lead", "Team Lead", "Operate", "crew"),
    View("mechanic", "Mechanic", "Operate", "tools"),
    View("supply", "Supply Chain", "Operate", "box"),
    View("gantt", "Worker Gantt", "Operate", "gantt"),
    View("shiftbook", "Shift Book", "Operate", "book"),
    View("myday", "My Day", "Operate", "plan"),
    View("management", "Management", "Plan", "plane"),
    View("staffing", "Staffing", "Plan", "crew"),
    View("scenario", "Scenario", "Plan", "branches"),
    View("project", "Project", "Plan", "tiles"),
    View("budget", "Schedule Budget", "Plan", "clock"),
    View("commitments", "Commitments", "Plan", "shield"),
    View("economics", "Economics", "Plan", "money"),
    View("capacity", "Capacity", "Plan", "bars"),
    View("performance", "Shift Performance", "Perform", "forecast"),
    View("ie", "Industrial Engineering", "Improve", "tools"),
    View("development", "Development", "Improve", "person"),
)
SUPPLEMENTARY = (
    View("inbox", "Support inbox", "Supplementary", "rows"),
    View("quality", "Quality", "Supplementary", "shield"),
    View("twin", "Digital Twin", "Supplementary", "box"),
    View("arena", "Arena & Recognition", "Supplementary", "award"),
    View("turnover", "Turnover", "Supplementary", "arrow"),
    View("history", "History", "Supplementary", "clock"),
    View("rollups", "Performance Over Time", "Supplementary", "forecast"),
    View("objective", "Objective & Readiness", "Supplementary", "target"),
)
GRIDIRON_VIEWS = (
    View("gridiron-league", "League", "Gridiron", "award"),
    View("gridiron-schedule", "Schedule", "Gridiron", "plan"),
    View("gridiron-standings", "Standings", "Gridiron", "bars"),
    View("gridiron-team", "Team", "Gridiron", "crew"),
    View("gridiron-game", "Gamecenter", "Gridiron", "tiles"),
    View("gridiron-player", "Player", "Gridiron", "person"),
    View("gridiron-leaders", "Leaders", "Gridiron", "rows"),
    View("gridiron-about", "About Gridiron", "Gridiron", "info"),
)
GRIDIRON = GRIDIRON_VIEWS
MOBILE_TABS = ("team-lead", "myday", "management", "performance", "more")
_TAB_LABELS = ("Team Lead", "My Day", "Fleet", "Performance", "More")


def view_registry(settings: "Settings") -> list[dict]:
    """Return fresh JSON records. More is a navigation action, not a view."""
    catalog = VIEWS + SUPPLEMENTARY + (GRIDIRON if settings.gridiron_enabled else ())
    tabs = {view: (i, _TAB_LABELS[i]) for i, view in enumerate(MOBILE_TABS)}
    return [
        {
            **view._asdict(),
            "mobile_order": tabs[view.id][0] if view.id in tabs else None,
            "mobile_label": tabs[view.id][1] if view.id in tabs else None,
        }
        for view in catalog
    ]
