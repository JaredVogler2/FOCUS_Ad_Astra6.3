"""Cross the actual capture, admission and readback boundaries for per-aircraft rates."""

import os
from dataclasses import replace
from datetime import timedelta
from fractions import Fraction
from uuid import uuid4

import pytest

from focus.calendar import site_timezone
from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data import projections
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit, readback
from focus.data.datasets import FixtureDatasetReader
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_builder import AdmissionContext, admit, build_snapshot, rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sourcetime import TimezonePolicy
from focus.economics.registry import EconomicsRegistry
from focus.economics.repository import build_economics
from focus.policy import load_policy_set
from focus.timebase import from_minute

CUT = FIXTURE_CLOCK.now() - timedelta(minutes=20)
LINE_TABLE = "focus.SnapshotAircraftEconomics"
SUMMARY = "focus.SnapshotEconomicsSummary"
CUSTOMERS = {
    1301: ("BA", "British Airways", 10, 8437207, "2026-10-31T04:00:00+00:00"),
    1302: ("AC", "Air Canada", 8, 5526443, "2026-10-31T04:00:00+00:00"),
    1303: ("UA", "United Airlines", 9, 7596007, "2026-11-01T04:00:00+00:00"),
    1304: ("JL", "Japan Airlines", 9, 6428113, "2026-11-01T04:00:00+00:00"),
    1305: ("SQ", "Singapore Airlines", 10, 5534034, "2026-11-02T05:00:00+00:00"),
    1306: ("NH", "ANA", 9, 5650863, "2026-11-02T05:00:00+00:00"),
}


def _capture(store, reader=None, *, sql=False):
    cfg = load_settings({})
    req = AcquireRequest(
        "fixture", cfg.scope_key, CUT, "economic-" + uuid4().hex if sql else "economics-14"
    )
    repo = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, load_policy_set(cfg), repo, Snapshots(store), reader=reader)
    result = acquire_admit(req, deps)
    assert result.status == "COMPLETE" and result.outcome in ("PROMOTED", "SUPERSEDED"), result
    snapshot = rebuild_from_run(
        result.run_id, repo, deps.policy, req.code_ref, settings=cfg, policy_set=deps.policy_set
    )
    assert snapshot.id == result.snapshot_id
    assert snapshot.payload.raw == deps.snapshots.get(snapshot.id).payload.raw
    rows = projections.projection_rows(snapshot)
    manifest = projections.projection_manifest(rows)
    sources = repo.read_evidence(result.run_id)
    assert manifest.sha256 == strict_loads(sources.manifest)["snapshot"]["projection_manifest_sha"]
    deps.snapshots.verify(snapshot.id, manifest)
    assert len(rows[LINE_TABLE]) == 6 and len(rows[SUMMARY]) == 1
    return snapshot, deps, rows


def _check_demo(snapshot, deps, rows):
    economics = build_economics(snapshot, deps.policy)
    registry = EconomicsRegistry(economics, deps.policy)
    assert set(economics) == set(CUSTOMERS)
    for line, (customer, operator, model, rate, due) in CUSTOMERS.items():
        e = economics[line]
        assert (e.customer_code, e.operator_name, e.minor_model) == (customer, operator, model)
        assert e.authority == "ASSUMED" and e.status == "KNOWN" and e.selector == "CUSTOMER_MODEL"
        assert e.daily_rate_cents == rate
        assert e.daily_rate_text == f"{rate // 100}.{rate % 100:02}00"
        assert e.rate_table_id and e.rate_table_sha and e.rate_table_rate_text
        assert from_minute(e.due_minute).isoformat() == due
        assert registry.penalty(line, e.due_minute) == 0
        assert registry.penalty(line, e.due_minute + 1) == Fraction(rate, 1440)
    summary = rows[SUMMARY][0]
    assert summary["RateKnown"] == summary["DueKnown"] == summary["PricedKnown"] == 6
    assert summary["UnknownByReasonJson"] == "{}"
    saved = strict_loads(snapshot.payload.raw)["sections"]["economics"]
    assert canonical_bytes(saved) == canonical_bytes([economics[line] for line in sorted(economics)])
    with pytest.raises(TypeError):
        snapshot.sections["economics"][1301] = economics[1302]


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable source replica required"
)
def test_sql_server_customer_model_rates_exact_readback(_disposable, capsys):
    snapshot, deps, rows = _capture(_disposable, sql=True)
    _check_demo(snapshot, deps, rows)
    with _disposable.transaction() as cur:
        cur.execute(
            f"SELECT LineNumber, DailyRateText, RateTableRateText FROM {_disposable.resolve(LINE_TABLE)} WHERE SnapshotId=%s ORDER BY LineNumber",
            (snapshot.id,),
        )
        result = cur.fetchall()
    assert len(result) == 6
    for line, rate, stored in result:
        assert rate == snapshot.sections["economics"][line].daily_rate_text
        assert Fraction(rate) == Fraction(stored)
    with capsys.disabled():
        print(
            "A212",
            canonical_bytes(
                {"snapshot": snapshot.id, "rates": result, "manifest_verified": True}
            ).decode(),
        )


def test_actual_run_and_replay_of_assumed_terms(tmp_path):
    snapshot, deps, rows = _capture(FixtureStore(tmp_path))
    _check_demo(snapshot, deps, rows)
    run = deps.repo.read_run(snapshot.source_run_id)
    timezones = {d.name: d.source_timezone for d in run.datasets if d.source_timezone}
    ctx = AdmissionContext(
        run,
        readback(run, deps.repo),
        deps.policy,
        deps.policy_set,
        deps.settings,
        TimezonePolicy.from_settings(timezones, site_timezone(deps.policy)),
        CUT,
        run.mode,
    )
    historical = build_snapshot(admit(replace(ctx, admission_revision=6)))
    assert "economics" not in historical.sections
    assert LINE_TABLE not in projections.projection_rows(historical)
    assert historical.id != snapshot.id


def test_economics_value_does_not_reject_run(tmp_path):
    class DamagedTerm(FixtureDatasetReader):
        def capture(self, spec, path, cutoff):
            if spec.name != "econ_term":
                return super().capture(spec, path, cutoff)
            raw = strict_loads((path / "econ_term.json").read_bytes())
            (target,) = [r for r in raw["rows"] if (r["CustomerCode"], r["MinorModel"]) == ("BA", 10)]
            target["DailyRate"] = "12,5"
            (tmp_path / "econ_term.json").write_bytes(canonical_bytes(raw))
            return super().capture(spec, tmp_path, cutoff)

    snapshot, deps, rows = _capture(FixtureStore(tmp_path / "store"), DamagedTerm(clock=FIXTURE_CLOCK))
    econ = build_economics(snapshot, deps.policy)
    assert econ[1301].reasons[0] == "ECON_ROW_INVALID" and econ[1301].daily_rate_cents is None
    assert {l for l, e in econ.items() if e.status == "KNOWN"} == set(CUSTOMERS) - {1301}
    assert rows[SUMMARY][0]["PricedKnown"] == 5
    assert snapshot.gaps_summary["ECON_ROW_INVALID"] == 1
    assert snapshot.gaps_summary["SOURCE_ROW_INVALID"] == 1


def test_missing_operator_pair_does_not_borrow_the_aircraft_master_customer(tmp_path):
    class MissingPair(FixtureDatasetReader):
        def capture(self, spec, path, cutoff):
            if spec.name not in ("econ_mapping_revision", "econ_aircraft_mapping"):
                return super().capture(spec, path, cutoff)
            doc = strict_loads((path / (spec.name + ".json")).read_bytes())
            if spec.name == "econ_mapping_revision":
                doc["rows"][0]["RowCount"] += 1
            else:
                doc["rows"][0]["CustomerCode"] = "QR"
            (tmp_path / (spec.name + ".json")).write_bytes(canonical_bytes(doc))
            return super().capture(spec, tmp_path, cutoff)

    snap, deps, rows = _capture(FixtureStore(tmp_path / "run"), MissingPair(clock=FIXTURE_CLOCK))
    e = build_economics(snap, deps.policy)[1301]
    assert e.customer_code == "QR" and e.reasons[0] == "NO_EFFECTIVE_TERM"
    assert snap.customer_by_line[1301] == "BA" and e.daily_rate_cents is None
    assert rows[SUMMARY][0]["AircraftWithoutRateJson"] == "[1301]"
    assert snap.gaps_summary["MAPPING_ROWCOUNT_MISMATCH"] == 1
