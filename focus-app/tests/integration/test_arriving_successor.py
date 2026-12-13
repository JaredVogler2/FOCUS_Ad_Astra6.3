"""Successive pre-shift cuts must bind PNET and station gates to the actual released orders."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from focus.data.registry import REGISTRY
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.validation.plan import validate
from tests.integration.validator_cases import _move
from tests.unit.test_decoder import _admit, _small_source
from tests.unit.test_template import relation

SITE = ZoneInfo("America/New_York")


def _source(second):
    # One reusable model-9 pair. B is already released on 1301. On 1302
    # it first appears in the second source, ahead of its scheduled load.
    names = {"FX-1301-J01": "A", "FX-1301-J02": "B", "FX-1302-J01": "A"}
    if second:
        names["FX-1302-J02"] = "B"
    fixture, rows = _small_source(names)
    local = (
        datetime(2026, 10, 26, 14, 10, tzinfo=SITE)
        if second
        else datetime(2026, 10, 26, 5, 40, tzinfo=SITE)
    )
    fixture.cutoff = local.astimezone(UTC)
    future = {1301: "2026-10-27", 1302: "2026-10-28"}
    for window in list(rows["cs_windows"]):
        day = future[window["LINE_NUMBER"]]
        window.update(CS_OP_LOAD="2026-10-29", CS_OP_UNLOAD="2026-10-30")
        rows["cs_windows"].extend(
            [
                dict(window, CONTROL_STATION=700, CS_OP_LOAD="2026-10-26", CS_OP_UNLOAD="2026-10-26"),
                dict(window, CONTROL_STATION=741, CS_OP_LOAD=day, CS_OP_UNLOAD=day),
            ]
        )
    for dataset, key in (
        ("master_task_list", "SHOP_ORDER_IDENTIFIER"),
        ("buyoff_plan", "SHOP_ORDER_IDENTIFIER"),
        ("flow_budget", "JOB_NUMBER"),
        ("soi_cert_requirements", "SOI_ID"),
    ):
        for row in rows[dataset]:
            row[key] = names[row[key]]
            if dataset in ("master_task_list", "buyoff_plan"):
                row["SHOP_ORDER_STATUS"] = "AVAILABLE"
            if dataset == "master_task_list":
                row["MINOR_MODEL_IDENT"] = "9"
                row["CURRENT_CONTROL_STATION"] = "700" if row[key] == "A" else "741"
                row["FIRST_AVAILABLE"] = "2026-10-26T23:15:00"
            if dataset == "flow_budget":
                row.update(TOTAL_MECHANICS=1, TOTAL_LABOR_MINUTES=60, CRITICAL_FLOW_MINUTES=60)
    rows["pnet_dag"].append(
        dict(relation(pm="9", sm="9"), ORIGINAL_PRED_JOBNUMBER=None, ORIGINAL_SUC_JOBNUMBER=None)
    )
    for name, doc in fixture.datasets.items():
        stamp = fixture.cutoff.isoformat().replace("+00:00", "Z")
        receipt = doc["receipt"]
        receipt["captured_at_utc"] = stamp
        if "covered_through_utc" in receipt:
            receipt["covered_through_utc"] = stamp
        spec = REGISTRY[name]
        if spec.layer == "SOURCE" and spec.row_clock_column and not spec.cutoff_column:
            for row in rows[name]:
                row[spec.row_clock_column] = (
                    (local - timedelta(minutes=5)).replace(tzinfo=None).isoformat()
                )
    return fixture


@pytest.fixture(scope="module")
def successive(tmp_path_factory):
    return [
        _admit(tmp_path_factory.mktemp("released"), _source(second)).snapshot
        for second in (False, True)
    ]


@pytest.mark.parametrize("purpose", ["EXECUTABLE", "FORECAST"])
def test_newly_released_successor_obeys_the_later_of_station_load_and_local_release(
    successive, purpose
):
    before, after = successive
    assert before.cutoff < after.cutoff and before.id != after.id
    first = None
    for snap in successive:
        ctx = EngineContext.from_snapshot(snap, purpose)
        _, plan, check = solve(ctx, solver_enabled=False, max_moves=0)
        assert check.valid and not check.violations and not check.required_skips
        work = {(p.phase.job.line, p.phase.job.native_id): p for p in plan.assignments}
        expected = {(1301, "A"), (1301, "B"), (1302, "A")}
        if snap is after:
            expected.add((1302, "B"))
        assert work.keys() == expected == {(j.key.line, j.key.native_id) for j in ctx.jobs.values()}
        assert len(plan.dispositions) == len(expected)
        for line in (1301, 1302):
            if (line, "B") not in work:
                continue
            a, b = work[line, "A"], work[line, "B"]
            release = ctx.job_phases[snap.census.job_index[line, "A"]][-1]
            assert b.release_ids == (release.id,)
            load = snap.sections["cs_facts"].cs_facts[line, "741"].earliest_at
            assert b.start == max(load, a.end)
            assert (a.end > load) == (line == 1301)
            bad = _move(plan, b, b.start - timedelta(minutes=1))
            rejection = validate(snap, snap.policy, bad, purpose=purpose, kind="FINAL")
            expected_error = "PRECEDENCE_VIOLATION" if line == 1301 else "BEFORE_CS_EARLIEST"
            assert not rejection.valid and expected_error in {v.code for v in rejection.violations}
        if snap is before:
            first = plan
    # New orders do not change validation of an earlier plan against its own cut.
    again = validate(before, before.policy, first, purpose=purpose, kind="FINAL")
    assert again.valid and not again.required_skips and len(first.dispositions) == 3
