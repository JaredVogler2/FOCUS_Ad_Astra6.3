"""Cross the actual capture, admission and readback boundaries for per-aircraft rates."""

import os
from dataclasses import replace
from datetime import timedelta
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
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
from focus.data.registry import REGISTRY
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


def _replica_empty_receipt(store, cfg, path):
    """Certify only intentionally empty replica relations verified against the input file."""
    entries = []
    for name in ("econ_contract_assignment", "econ_original_sale_basis", "econ_liability_checkpoint"):
        fixture = cfg.app_root / "fixtures/inputs/manufacturing_demo" / (name + ".json")
        doc = strict_loads(fixture.read_bytes())
        assert doc["receipt"]["certified_empty"] and not doc["rows"]
        with store.transaction() as cursor:
            table = store.resolve(REGISTRY[name].source_object)
            cursor.execute(f"SELECT COUNT_BIG(*) FROM {table}")
            assert cursor.fetchone() == (0,)
        entries.append(
            {"dataset": name, "extraction_instant_utc": CUT, "status": "PUBLISHED", "rows": 0}
        )
    path.write_bytes(canonical_bytes({"extraction_instant_utc": CUT, "datasets": entries}))
    return path


def _capture(store, reader=None, *, sql=False, cfg=None, certify=True):
    cfg = cfg or load_settings({})
    req = AcquireRequest(
        "fixture", cfg.scope_key, CUT, "economic-" + uuid4().hex if sql else "economics-14"
    )
    repo = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, load_policy_set(cfg), repo, Snapshots(store), reader=reader)
    with TemporaryDirectory() as tmp:
        if sql and certify:
            req = replace(
                req, stage_receipt_path=_replica_empty_receipt(store, cfg, Path(tmp) / "stage.json")
            )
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


def test_missing_operator_pair_uses_same_model_mean_and_never_borrows_the_master_customer(tmp_path):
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
    assert e.customer_code == "QR" and e.reasons[0] == "MODEL_RATE_ESTIMATE"
    assert snap.customer_by_line[1301] == "BA" and e.daily_rate_cents == Fraction(70874150, 11)
    assert e.operator_name == "Qatar Airways" and e.rate_table_rate_text is None
    assert e.authority == "ASSUMED" and "n=11" in e.rate_source_reference
    assert rows[SUMMARY][0]["AircraftWithoutRateJson"] == "[]"
    assert EconomicsRegistry(snap.sections["economics"], deps.policy).penalty(
        1301, e.due_minute + 1
    ) == Fraction(70874150, 11 * 1440)
    assert snap.gaps_summary["MAPPING_ROWCOUNT_MISMATCH"] == 1


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable source replica required"
)
def test_sql_server_same_model_mean_exact_readback(_disposable, capsys):
    """D-36. The rounded S07 decimal cannot replace the exact sealed rate."""

    # Use the real SQL reader and one snapshot transaction across all source
    # datasets. Restore the disposable input even when a read or assertion fails.
    from focus.codec import content_sha256

    source = _disposable.resolve("WEB_APP.FOCUS_SOL_TESTING2_AircraftMapping")
    with _disposable.transaction() as cur:
        cur.execute(
            f"SELECT MappingRevisionId,CustomerCode,SourceContentSha256 FROM {source} WHERE LineNumber=1301"
        )
        ((revision, code, old_sha),) = cur.fetchall()
        assert code == "BA"
        cur.execute(
            f"UPDATE {source} SET CustomerCode='QR',SourceContentSha256=%s WHERE MappingRevisionId=%s AND LineNumber=1301",
            (content_sha256((1301, "QR", 10)), str(revision)),
        )
    try:
        snap, deps, rows = _capture(_disposable, sql=True)
    finally:
        with _disposable.transaction() as cur:
            cur.execute(
                f"UPDATE {source} SET CustomerCode=%s,SourceContentSha256=%s WHERE MappingRevisionId=%s AND LineNumber=1301",
                (code, old_sha, str(revision)),
            )
    economics = build_economics(snap, deps.policy)
    e = economics[1301]
    assert snap.customer_by_line[1301] == "BA"
    assert (e.customer_code, e.operator_name, e.minor_model) == ("QR", "Qatar Airways", 10)
    assert e.authority == "ASSUMED" and e.daily_rate_cents == Fraction(70874150, 11)
    assert EconomicsRegistry(economics, deps.policy).penalty(1301, e.due_minute + 1) == Fraction(
        70874150, 11 * 1440
    )
    sealed = strict_loads(deps.snapshots.get(snap.id).payload.raw)["sections"]["economics"]
    (stored,) = [term for term in sealed if term["line"] == 1301]
    assert stored["daily_rate_cents"] == {"num": 70874150, "den": 11}
    with _disposable.transaction() as cur:
        cur.execute(
            f"""SELECT ReasonCodes, DailyRateText, RateSourceReference, RateTableRateText
                FROM {_disposable.resolve(LINE_TABLE)}
                WHERE SnapshotId=%s AND LineNumber=%s""",
            (snap.id, 1301),
        )
        ((codes, text, source, owner_text),) = cur.fetchall()
    assert codes == "MODEL_RATE_ESTIMATE;ASSUMED_PLANNING_TERM"
    assert text == "64431.0455" and owner_text is None
    assert source == f"D-36 MODEL_RATE_ESTIMATE 787-10 n=11 cents=70874150/11 sha256={e.rate_table_sha}"
    assert rows[SUMMARY][0]["PricedKnown"] == len(CUSTOMERS)
    with capsys.disabled():
        print(
            "D-36",
            canonical_bytes(
                {
                    "snapshot": snap.id,
                    "line": 1301,
                    "cents": stored["daily_rate_cents"],
                    "reason_codes": codes,
                    "source": source,
                    "daily_rate_text": text,
                    "rate_table_rate_text": owner_text,
                    "manifest_verified": True,
                }
            ).decode(),
        )


def test_d36_missing_line_mapping_prices_each_model_without_inventing_customer(tmp_path):
    class NoMapping(FixtureDatasetReader):
        def capture(self, spec, path, cutoff):
            if spec.name != "econ_aircraft_mapping":
                return super().capture(spec, path, cutoff)
            file = spec.name + ".json"
            doc = strict_loads((path / file).read_bytes())
            doc["rows"] = [r for r in doc["rows"] if r["LineNumber"] >= 1304]
            (tmp_path / file).write_bytes(canonical_bytes(doc))
            return super().capture(spec, tmp_path, cutoff)

    snap, deps, rows = _capture(FixtureStore(tmp_path / "cut"), NoMapping(clock=FIXTURE_CLOCK))
    assert rows[SUMMARY][0]["RateKnown"] == 6
    assert snap.gaps_summary["MODEL_RATE_ESTIMATE"] == 3
    for line, amount in (
        (1301, Fraction(70874150, 11)),
        (1302, Fraction(155363442, 31)),
        (1303, Fraction(81716776, 13)),
    ):
        term = snap.sections["economics"][line]
        assert term.daily_rate_cents == amount
        assert term.authority == "ASSUMED" and term.operator_name is term.customer_code is None
        assert term.reasons == ("MODEL_RATE_ESTIMATE", "ASSUMED_PLANNING_TERM", "AIRCRAFT_NOT_MAPPED")
    # The old sealed rule remains executable for historical snapshots.
    run = deps.repo.read_run(snap.source_run_id)
    zones = {d.name: d.source_timezone for d in run.datasets if d.source_timezone}
    ctx = AdmissionContext(
        run,
        readback(run, deps.repo),
        deps.policy,
        deps.policy_set,
        deps.settings,
        TimezonePolicy.from_settings(zones, site_timezone(deps.policy)),
        CUT,
        run.mode,
        admission_revision=7,
    )
    prior = build_snapshot(admit(ctx))
    assert prior.id != snap.id
    assert prior.sections["economics"][1301].reasons == ("AIRCRAFT_NOT_MAPPED",)
    assert prior.sections["economics"][1301].daily_rate_cents is None


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable source replica required"
)
def test_sql_uncertified_empty_contracts_do_not_trigger_prices(_disposable):
    snap, _, rows = _capture(_disposable, sql=True, certify=False)
    assert snap.gaps_summary["ECON_SELECTOR_UNAVAILABLE"] == 6
    assert rows[SUMMARY][0]["RateKnown"] == 0
    assert all(t.daily_rate_cents is None for t in snap.sections["economics"].values())
