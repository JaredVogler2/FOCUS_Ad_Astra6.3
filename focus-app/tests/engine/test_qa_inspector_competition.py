"""A33. Two aircraft compete for a single qualified QA person under WAIT policy."""

from dataclasses import replace
from unittest.mock import patch

import pytest

from tests.unit.test_decoder import _admit, _check, _decode, _small_source


@pytest.fixture(scope="module")
def ctx(tmp_path_factory):
    fixture, rows = _small_source(["FX-1301-J01", "FX-1302-J01"])
    for r in rows["buyoff_plan"]:
        r["IN_PROCESS_QUALITY_INSP"] = 1
        rows["inspection_holds"].append(
            {
                "LINE_NUMBER": r["LINE_NUMBER"],
                "SOI": r["SHOP_ORDER_IDENTIFIER"],
                "SEQUENCE": 1,
                "AFTER_WORK_MINUTES": 40,
                "INSPECTOR_MINUTES": 45,
                "EVIDENCE_REF": r["SHOP_ORDER_IDENTIFIER"] + "-H1",
            }
        )
    for r in rows["flow_budget"]:
        r.update(CRITICAL_FLOW_MINUTES=70, TOTAL_LABOR_MINUTES=140)
    rows["soi_cert_requirements"][:] = [
        r for r in rows["soi_cert_requirements"] if r["CERT_CODE"] == "BASE"
    ]
    rows["mechanic_certs"][:] = [
        r for r in rows["mechanic_certs"] if r["CERT_CODE"] != "QA" or r["BEMS_ID"] == "FX-Q1-001"
    ]
    return _admit(tmp_path_factory.mktemp("competition"), fixture, wait=True)


def test_a33_one_inspector_never_overlaps_and_wait_duty_booked(ctx):
    d = _decode(ctx)
    assert not d.deferred
    inspections = sorted((p for p in d.placements.values() if p.kind == "IP_QA"), key=lambda p: p.start)
    first, second = inspections
    assert first.line != second.line and first.crew == second.crew and len(first.crew) == 1
    assert second.start == first.end + ctx.travel.changed_aircraft_minutes
    prior = [d.placements[ctx.phases[ip.phase_id].retained_crew_from] for ip in inspections]
    assert prior[0].end == prior[1].end == first.start
    assert set(prior[0].crew).isdisjoint(prior[1].crew)
    for ip, work in zip(inspections, prior, strict=True):
        for person in work.crew:
            waits = [r for r in d.ledger.items(person) if r.kind == "WAIT"]
            assert [(r.start, r.end, r.line) for r in waits] == [(work.end, ip.end, ip.line)]
    check = _check(ctx, d)
    assert check.valid and not check.required_skips, check.violations


def test_wait_failure_leaves_inspector_free_and_no_partial_wait(ctx):
    ledger = ctx.new_ledger()
    # The mechanics can work their first 40 minutes, but can't cover the hold.
    ledger.windows = {
        k: replace(w, regular_cap=40) if ctx.pools[w.pool_id].team == "PROD-A" else w
        for k, w in ledger.windows.items()
    }
    with patch.object(ctx, "new_ledger", return_value=ledger):
        d = _decode(ctx)
    for p in ctx.phases.values():
        if p.kind == "IP_QA":
            assert d.deferred[p.id] == "NO_FEASIBLE_PLACEMENT: WAIT_DUTY_INFEASIBLE"
    assert {p.kind for p in d.placements.values()} == {"WORK"}
    assert all(r.kind == "WORK" and ctx.pools[r.pool_id].team == "PROD-A" for r in ledger.all_items())
