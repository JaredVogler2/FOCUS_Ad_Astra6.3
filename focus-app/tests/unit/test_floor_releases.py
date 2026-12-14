"""Release-only deltas at synthetic floor cuts and protection of observed business facts."""

from collections import Counter
from contextlib import closing
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from focus.calendar import ShiftPolicy, shifts_between
from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.data.fullscale_fixture import FleetSpec, build_fleet
from focus.data.registry import REGISTRY
from focus.policy import load_policy_set
from focus.sim.db import open_db
from focus.sim.feedback import finish, inject_rework
from focus.sim.runner import _fleet_profile, _identity, _json
from focus.sim.state import Replica
from focus.sim.traits import FloorSpec
from focus.timebase import from_minute
from tools.scoring_lab.experiments import _cache_key
from tools.scoring_lab.report import plain


def test_new_profile_option_preserves_static_run_and_lab_identities():
    static = FleetSpec(
        aircraft=3, team_count=6, baseline_tasks=16, rework_tasks=8, seed=3, horizon_days=38
    )
    prior = asdict(static)
    del prior["release_lead_days"]
    del prior["etrac_dates"]
    del prior["rework_weights"]
    del prior["cs722_profile"]
    assert _fleet_profile(static) == prior
    assert plain(static) == plain(prior)
    assert _cache_key({"fleet": static}) == _cache_key({"fleet": prior})
    keys = set()
    for lead in (0, 29, 30):
        f = replace(static, release_lead_days=lead)
        assert plain(f) == dict(plain(prior), release_lead_days=lead)
        assert _fleet_profile(f) == dict(prior, release_lead_days=lead)
        keys.add(_cache_key({"fleet": f}))
    assert len(keys) == 3 and _cache_key({"fleet": prior}) not in keys
    assert _identity(_fleet_profile(static)) == _identity(prior)
    assert _json(prior) == _json(plain(static))
    complete = replace(static, release_lead_days=30, etrac_dates="complete")
    assert _fleet_profile(complete) == dict(prior, release_lead_days=30, etrac_dates="complete")
    assert plain(complete) == plain(_fleet_profile(complete))
    assert _cache_key({"fleet": complete}) not in keys


def _fact(name, row):
    # The changed pull time is not part of a business fact.
    return name, canonical_bytes({k: v for k, v in row.items() if k != REGISTRY[name].row_clock_column})


def test_arrivals_are_exact_differences_with_no_template_replacement():
    spec = FleetSpec(
        aircraft=5,
        baseline_tasks=53,
        rework_tasks=31,
        horizon_days=65,
        release_lead_days=23,
        late_part_percent=100,
    )
    fleet = build_fleet(spec)
    linked = tuple(fleet.datasets.generators)

    def source(at):
        return Counter(_fact(n, r) for n in linked for r in at.iter_rows(n))

    seen = source(fleet)
    cursor = fleet.cut_date
    for cut in (
        datetime(2026, 11, 2, 4, 59, tzinfo=UTC),
        datetime(2026, 11, 2, 5, tzinfo=UTC),
        datetime(2026, 12, 17, 12, tzinfo=UTC),
    ):
        next_fleet = build_fleet(spec, cutoff=cut)
        delta = Counter(_fact(n, r) for n, r in fleet.iter_arrivals(cursor, next_fleet.cut_date))
        assert not (delta & seen)
        seen.update(delta)
        assert seen == source(next_fleet)
        cursor = next_fleet.cut_date
        assert not list(fleet.iter_arrivals(cursor, cursor))
    with pytest.raises(ValueError, match="INVALID_RELEASE_WINDOW"):
        list(fleet.iter_arrivals(cursor, fleet.cut_date))
    with pytest.raises(ValueError, match="INSUFFICIENT"):
        list(fleet.iter_arrivals(cursor, cursor + timedelta(days=65)))


def test_daily_release_cannot_replace_actuals_kit_receipts_slips_or_new_defects(tmp_path):
    spec = FleetSpec(
        aircraft=2,
        baseline_tasks=96,
        rework_tasks=72,
        late_part_percent=100,
        seed=3,
        release_lead_days=29,
        horizon_days=60,
    )
    fleet = build_fleet(spec)
    day = fleet.cut_date
    tomorrow = day + timedelta(days=1)
    cfg = load_settings({})
    policy = ShiftPolicy.from_policy(load_policy_set(cfg).planning)
    shifts = shifts_between(day, tomorrow, policy, cfg.site)
    floor = FloorSpec(planned_absence=0)
    with closing(open_db(tmp_path / "study.db")) as con:
        replica = Replica(con, fleet, policy.timezone)

        def observe(n):
            shift = shifts[n]
            replica.pull(shift, from_minute(shift.start) - timedelta(minutes=20), 3, floor)

        observe(0)
        # Use two real shared SKUs with affected jobs appearing only in the second cut.
        old = list(replica.rows("etracs_active"))
        new = [r for name, r in fleet.iter_arrivals(day, tomorrow) if name == "etracs_active"]
        common = sorted({r["ITEM_NUMBER"] for r in old} & {r["ITEM_NUMBER"] for r in new})
        arrival, slip, future = common[:3]
        effective = from_minute(shifts[0].end)
        for part in old:
            if part["ITEM_NUMBER"] == arrival:
                replica.remove(effective, "etracs_active", part)
            elif part["ITEM_NUMBER"] == slip:
                replica.upsert(effective, "etracs_active", dict(part, ETRAC_ECD="2026-12-20"))
            elif part["ITEM_NUMBER"] == future:
                replica.remove(from_minute(shifts[3].end), "etracs_active", part)
        master = next(r for r in replica.rows("master_task_list") if r["IS_REWORK"])
        soi = master["SHOP_ORDER_IDENTIFIER"]
        job = SimpleNamespace(line=1201, native_id=soi)
        finish(replica, job, shifts[0].start + 15, shifts[0].start + 80)
        inject_rework(replica, shifts[0], effective, job, "PROD-01", 110, "NCR:3", "phase")
        for n in (1, 2):
            observe(n)
            assert replica.release_counts == {"released_baseline": 0, "released_rework": 0}
        assert not any(row["ITEM_NUMBER"] == arrival for row in replica.rows("etracs_active"))
        before = list(replica.rows("master_task_list"))
        unchanged = {r["RECORD_KEY"]: r for r in before}
        assert any(r["SHOP_ORDER_IDENTIFIER"].startswith("SIM-") for r in before)
        observe(3)
        after = list(replica.rows("master_task_list"))
        assert len(after) == len(before) + len(new)
        assert all(r == unchanged[r["RECORD_KEY"]] for r in after if r["RECORD_KEY"] in unchanged)
        assert (
            replica.get("neo_graph_rework", LINE_NUMBER=1201, CHILD_SOI=soi)["CHILD_STATUS"]
            == "COMPLETE"
        )
        assert (
            replica.get("buyoff_plan", LINE_NUMBER=1201, SHOP_ORDER_IDENTIFIER=soi)["SHOP_ORDER_STATUS"]
            == "COMPLETE"
        )
        assert replica.tally["pnet_dag"] == [0, 0]
        parts = {r["RECORD_ID"]: r for r in replica.rows("etracs_active")}
        for row in new:
            record = row["RECORD_ID"]
            if row["ITEM_NUMBER"] == arrival:
                assert record not in parts
            elif row["ITEM_NUMBER"] == slip:
                assert parts[record]["ETRAC_ECD"] == "2026-12-20"
            else:
                assert parts[record] == row
        assert not any(row["ITEM_NUMBER"] == arrival for row in parts.values())
        assert all(
            row["ETRAC_ECD"] == "2026-12-20" for row in parts.values() if row["ITEM_NUMBER"] == slip
        )
        assert any(row["ITEM_NUMBER"] == future for row in parts.values())
