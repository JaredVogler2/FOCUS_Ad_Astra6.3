"""Reduce a clean synthetic JUnit suite to approved fields and complete role/view groups."""

import json
import re
import sys
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

from focus.web.views import GRIDIRON_VIEWS
from tests.ui.check_workflows import WORKFLOWS

WIDTHS = (375, 390, 820, 1280)
LAYOUTS = ("ios", "classic")
LEAGUE = ("gr-player", "gr-lead")
CASES = {
    "focus-matrix": ("manufacturing_demo", WORKFLOWS),
    **{role + "-matrix": ("gridiron_demo", {role: [v.id for v in GRIDIRON_VIEWS]}) for role in LEAGUE},
}


def visits(props):
    seen, checks = set(), {}
    for prop in props:
        name = prop.attrib["name"]
        if name not in CASES or name in seen:
            raise ValueError("UNEXPECTED_MATRIX")
        seen.add(name)
        fixture, routes = CASES[name]
        report = json.loads(prop.attrib["value"])
        if (
            report["synthetic"] is not True
            or report["fixture"] != fixture
            or type(report["failed"]) is not int
            or report["failed"]
        ):
            raise ValueError("INVALID_MATRIX")
        expected = {
            (persona, view, layout, width)
            for persona, views in routes.items()
            for view in views
            for layout in LAYOUTS
            for width in WIDTHS
        }
        for row in report["checks"]:
            key = (row["persona"], row["view"], row["layout"], row["width"])
            if type(row["width"]) is not int or key not in expected:
                raise ValueError("UNEXPECTED_VISIT")
            expected.remove(key)
            if (
                row["passed"] is not True
                or type(row["overflow"]) is not int
                or row["overflow"] != 0
                or row["keyboard"] not in {"heading", "first-control"}
                or row["state"] not in {"ready", "unknown", "empty", "blocked"}
                or not re.fullmatch("[a-f0-9]{64}", row["sha256"])
            ):
                raise ValueError("INVALID_RESULT")
            result = {k: row[k] for k in ("persona", "view", "keyboard", "sha256", "state")}
            if name == "focus-matrix":
                if type(row["facts"]) is not int or row["facts"] < 0:
                    raise ValueError("INVALID_FACTS")
                result["facts"] = row["facts"]
            if checks.setdefault(key[:2], result) != result:
                raise ValueError("PARITY_MISMATCH")
        if expected:
            raise ValueError("INCOMPLETE_VISITS")
    if seen != CASES.keys():
        raise ValueError("MISSING_MATRIX")
    return [checks[k] for k in sorted(checks)]


def report(path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "recheck"))
    from summarize import summary

    tests = summary(Path.cwd(), path)
    if set(tests["totals"]) != {"passed"} or not tests["totals"]["passed"]:
        raise ValueError("INCOMPLETE_UI_SUITE")
    suites = ElementTree.parse(path)
    rows = visits(suites.findall("testsuite/properties/property"))
    n = len(WIDTHS) * len(LAYOUTS)
    return tests, {
        "commit": tests["commit"],
        "junit_sha256": tests["junit_sha256"],
        "synthetic": True,
        "layouts": LAYOUTS,
        "widths": WIDTHS,
        "height": 900,
        "visits": n * len(rows),
        "passed": n * len(rows),
        "overflow": 0,
        "states": {k: v * n for k, v in Counter(r["state"] for r in rows).items()},
        "keyboard": {k: v * n for k, v in Counter(r["keyboard"] for r in rows).items()},
        "groups": rows,
    }


def render(data):
    head = {k: v for k, v in data.items() if k != "groups"}
    rows = [json.dumps(row, sort_keys=True) for row in data["groups"]]
    return (
        json.dumps(head, sort_keys=True, indent=2)[:-2]
        + ',\n  "groups": [\n    '
        + ",\n    ".join(rows)
        + "\n  ]\n}\n"
    )


if __name__ == "__main__":
    _, source, out = sys.argv
    tests, data = report(Path(source))
    from summarize import render as render_tests

    root = Path(out)
    root.mkdir()
    (root / "visits.json").write_text(render(data))
    (root / "tests.json").write_text(render_tests(tests))
