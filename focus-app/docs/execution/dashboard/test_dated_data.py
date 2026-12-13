"""Reconcile the synthetic forecast and reject incomplete public exports."""

import json
from datetime import datetime, timedelta

import pytest

if __package__:
    from . import dated_data, hosted
else:
    import dated_data
    import hosted


@pytest.fixture
def data():
    return json.loads((dated_data.ROOT / "evidence/30/dated/reduced.json").read_bytes())


def test_published_export_checks_archive_and_removes_operator_names():
    source = dated_data.HTML.read_text(encoding="utf8")
    assert dated_data.render(source) == source
    html = hosted.preview().decode("utf8")
    assert "Carrier 01" in html and "Qatar Airways" not in html
    assert "connect-src 'none'" in html and 'content="noindex,nofollow,noarchive"' in html
    assert "https://" not in html
    assert html == hosted.preview().decode("utf8")


def test_dated_requires_inventory_cost_checks_and_physical_release(data):
    actual = dated_data.summary(data)
    assert (actual["scheduled"], actual["jobs"], actual["late"]) == (2299, 3040, 23)
    assert actual["cost"] == "$4,614,845.50"
    data["deliveries"][1]["penalty_cents"]["num"] += 1
    with pytest.raises(ValueError, match="LATE_COST_MISMATCH"):
        dated_data.summary(data)


@pytest.mark.parametrize("mode", ("forecast", "executable"))
def test_reject_skipped_proof(data, mode):
    data[mode]["final_validation"]["required_skips"] = ["V8"]
    with pytest.raises(ValueError, match="INVALID_PLAN"):
        dated_data.summary(data)


@pytest.mark.parametrize("field,limit", (("start", "release_floor"), ("successor_start", "release")))
def test_reject_early_work(data, field, limit):
    trace = data["material_and_precedence"]["example"]
    trace[field] = (datetime.fromisoformat(trace[limit]) - timedelta(minutes=1)).isoformat()
    with pytest.raises(ValueError, match="EARLY_START"):
        dated_data.summary(data)
