"""Read all marked facts in both modes, on the same immutable demo cut."""

from tests.ui.check_workflows import LAYOUTS, VIEWS_27, login, navigate
from tests.ui.test_pooled import pooled_host, svc, test_pooled_score_matches_shift_and_rollup

__all__ = ("pooled_host", "svc", "test_pooled_score_matches_shift_and_rollup")


def test_layout_parity(page, dashboard_demo):
    login(page, dashboard_demo, "manager")
    for view in VIEWS_27:
        readings = []
        for layout in LAYOUTS:
            surface = navigate(page, dashboard_demo, layout, view)
            readings.append(
                surface.locator("[data-metric],td[data-value],.focus-chart td").all_text_contents()
            )
        assert readings[0] == readings[1], view
