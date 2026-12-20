"""Verify the checked summary and exercise the reducer without retaining private XML."""

import importlib.util
import json
from pathlib import Path
from xml.etree.ElementTree import Element

import pytest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("role_receipt", HERE / "receipt.py")
receipt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(receipt)


def _props(data):
    result = []
    for name, (fixture, routes) in receipt.CASES.items():
        rows = [
            dict(group, width=width, layout=layout, passed=True, overflow=0, private_text="omit")
            for group in data["groups"]
            if group["persona"] in routes
            for width in data["widths"]
            for layout in data["layouts"]
        ]
        result.append(
            Element(
                "property",
                name=name,
                value=json.dumps({"synthetic": True, "fixture": fixture, "checks": rows, "failed": 0}),
            )
        )
    return result


def test_checked_browser_result():
    tests = json.loads((HERE / "tests.json").read_text())
    data = json.loads((HERE / "visits.json").read_text())
    assert tests["commit"] == data["commit"] == "802f0c73b33d392552ad0ad8f6c8697cbe63adc6"
    assert tests["junit_sha256"] == data["junit_sha256"]
    assert tests["totals"] == {"passed": 212}
    assert (
        sum(c["passed"] for file in tests["files"].values() for c in file["functions"].values()) == 212
    )
    assert data["passed"] == data["visits"] == 760
    assert data["states"] == {"blocked": 112, "empty": 16, "ready": 520, "unknown": 112}
    assert data["keyboard"] == {"first-control": 736, "heading": 24}
    assert receipt.visits(_props(data)) == data["groups"]
    assert receipt.render(data) == (HERE / "visits.json").read_text()


@pytest.mark.parametrize(
    "change",
    [
        {"overflow": 1},
        {"width": 376},
        {"passed": False},
        {"state": "error"},
        {"keyboard": "unverified"},
        {"sha256": "0" * 64},
        {"sha256": "not-a-digest"},
        {"facts": -1},
        {"persona": "unregistered"},
        "duplicate",
        "missing",
        "missing_matrix",
        "unexpected_matrix",
    ],
)
def test_incomplete_or_mixed_visits_fail(change):
    props = _props(json.loads((HERE / "visits.json").read_text()))
    report = json.loads(props[0].get("value"))
    if change == "duplicate":
        report["checks"].append(report["checks"][0])
    elif change == "missing":
        report["checks"].pop()
    elif change == "missing_matrix":
        props.pop()
    elif change == "unexpected_matrix":
        props.append(Element("property", name="other"))
    else:
        report["checks"][0].update(change)
    props[0].set("value", json.dumps(report))
    with pytest.raises(ValueError):
        receipt.visits(props)
