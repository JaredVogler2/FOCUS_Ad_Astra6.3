"""Contrast of the actual CSS, chart palette, and rendered text pairs."""

import re
from pathlib import Path

from tests.ui.check_workflows import AUDIT, VIEWS_27, login, navigate

STATIC = Path("focus/web/static")


def _lum(value):
    def linear(i):
        c = int(value[i : i + 2], 16) / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return sum(w * linear(i) for w, i in ((0.2126, 1), (0.7152, 3), (0.0722, 5)))


def _ratio(a, b):
    x, y = sorted((_lum(a), _lum(b)))
    return (y + 0.05) / (x + 0.05)


def test_contrast_tokens():
    tokens = dict(re.findall(r"--([\w-]+): (#[0-9a-f]{6});", (STATIC / "css/focus.css").read_text()))
    pairs = [
        ("text", "bg"),
        ("muted", "bg"),
        ("primary-ink", "primary"),
        ("warning-ink", "warning-bg"),
        ("success", "success-bg"),
        ("error", "error-bg"),
        ("primary", "surface"),
    ]
    for ink, background in pairs:
        assert _ratio(tokens[ink], tokens[background]) >= 4.5, (ink, background)
    styles = (STATIC / "js/charts.js").read_text()
    palette = re.findall(
        r"#[a-f0-9]{6}", styles.partition("export const palette = [")[2].partition("];")[0]
    )
    assert len(palette) == 12 and "#b35c00" in palette
    # Protected bands have a separate outlined key. Check the outline and the duty marks.
    marks = re.findall(r"#[a-f0-9]{6}", styles.partition("WORK:")[2].partition("};")[0])
    assert marks
    for color in [*palette, *marks, tokens["primary"], tokens["muted"], tokens["warning"]]:
        assert _ratio(color, "#ffffff") >= 3, color


def test_visible_text(page, dashboard_demo):
    ctx = login(page, dashboard_demo, "manager")
    assert any(v["group"] == "Gridiron" for v in ctx["views"])
    for view in VIEWS_27:
        navigate(page, dashboard_demo, "ios", view)
        data = page.evaluate(AUDIT)
        assert data["contrast"] and not data["failures"], (view, data["failures"])
