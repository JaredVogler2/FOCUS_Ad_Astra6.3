"""Admission, cut visibility and coverage of the eight independent EVENT feeds."""

import json
from contextlib import contextmanager, nullcontext
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from focus.codec import canonical_bytes, decode_canonical
from focus.contracts.events import ObservationRun
from focus.ids import digest_id
from focus.performance import actuals
from focus.performance.actuals import (
    FEEDS,
    FixtureObservationReader,
    NormalizationContext,
    NotProbedObservationReader,
    ObservationError,
    SqlObservationReader,
    coverage_reasons,
    normalize,
    source_identity,
)

DIR = Path(__file__).resolve().parents[2] / "fixtures/inputs/manufacturing_demo/observations"
CUT = datetime(2026, 10, 26, 20, tzinfo=UTC)
CTX = NormalizationContext("DEMO-787", "DEMO", "787", CUT)
REQUIRED = (
    "lifecycle_events",
    "actual_intervals",
    "goal_amendments",
    "disruption_claims",
    "excusal_decisions",
)
OPTIONAL = ("attendance_evidence", "holding_evidence", "defect_evidence")


def document(feed):
    return json.loads((DIR / f"{feed}.json").read_bytes())


def sample(feed):
    return document(feed)["rows"][0]


def read_file(tmp_path, doc, at=CUT):
    name = doc["dataset"]
    (tmp_path / f"{name}.json").write_text(json.dumps(doc))
    return FixtureObservationReader(tmp_path).read(name, at)


def test_feed_statuses_and_coverage():
    receipts = tuple(b.receipt for b in FixtureObservationReader(DIR).read_all(CUT))
    assert {s.name for s in FEEDS if s.required} == set(REQUIRED)
    assert {s.name for s in FEEDS if not s.required} == set(OPTIONAL)
    assert len(receipts) == 8 and all(r.status == "ROWS" for r in receipts)
    assert coverage_reasons(None, CUT) == ("OBSERVATIONS_NOT_COLLECTED",)
    for r in receipts:
        others = tuple(x for x in receipts if x != r)

        def reasons(updated, rest=others):
            run = ObservationRun("DEMO-787", CUT, "FIXTURE", rest + (updated,))
            return coverage_reasons(run, CUT)

        prefix = f"COVERAGE_{r.feed.upper()}_"
        for status in ("ROWS", "CERTIFIED_EMPTY", "EMPTY_UNCERTIFIED", "FAILED", "NOT_PROBED"):
            changed = replace(
                r,
                status=status,
                complete=status not in ("FAILED", "NOT_PROBED"),
                rows_seen=0 if status != "ROWS" else 1,
            )
            expected = (
                ()
                if r.feed in OPTIONAL or status in ("ROWS", "CERTIFIED_EMPTY")
                else (prefix + status,)
            )
            assert reasons(changed) == expected
        for gap in (None, CUT - timedelta(microseconds=1)):
            assert reasons(replace(r, covered_through_utc=gap)) == (
                () if r.feed in OPTIONAL else (prefix + "BEHIND",)
            )
    early = CUT.replace(hour=10)
    empty = FixtureObservationReader(DIR).read_all(early)
    assert all(
        not b.rows and b.receipt.status == "CERTIFIED_EMPTY" and b.receipt.covered_through_utc == early
        for b in empty
    )
    assert all(b.receipt.status == "NOT_PROBED" for b in NotProbedObservationReader().read_all(CUT))


@pytest.mark.parametrize("feed", REQUIRED + OPTIONAL)
def test_missing_observed_at_is_quarantined_on_every_feed(tmp_path, feed):
    doc = document(feed)
    row = doc["rows"][0]
    del row["OBSERVED_AT_UTC"]
    doc["rows"] = [row]
    for at in (CUT.replace(hour=10), CUT):
        batch = read_file(tmp_path, doc, at)
        assert batch.rows == (row,)
        with pytest.raises(ObservationError, match="FIELD_REQUIRED"):
            normalize(feed, row, replace(CTX, as_of=at))
    for stamp, code in (("2026-10-26T12:00:00", "NAIVE_DATETIME"), ("xxxx", "BAD_DATETIME")):
        row["OBSERVED_AT_UTC"] = stamp
        receipt = read_file(tmp_path, doc).receipt
        assert (receipt.status, receipt.reason) == ("FAILED", code)


def test_fixture_failure_is_distinct_from_uncertified_or_certified_empty(tmp_path):
    doc = document("actual_intervals")
    missing = FixtureObservationReader(tmp_path).read("actual_intervals", CUT)
    assert missing.receipt.reason == "DATASET_MISSING"
    doc["rows"] = []
    assert read_file(tmp_path, doc).receipt.status == "EMPTY_UNCERTIFIED"
    doc["receipt"]["certified_empty"] = True
    assert read_file(tmp_path, doc).receipt.status == "CERTIFIED_EMPTY"
    doc["receipt"]["complete"] = False
    assert read_file(tmp_path, doc).receipt.reason == "RECEIPT_INCOMPLETE"
    doc["columns"].reverse()
    assert read_file(tmp_path, doc).receipt.reason == "SCHEMA_DRIFT"


def test_visibility_precedes_revision_priority_and_void_is_preserved(tmp_path):
    doc = document("actual_intervals")
    row = doc["rows"][0]
    doc["rows"] += [
        row | {"SOURCE_REVISION": "10", "OBSERVED_AT_UTC": "2026-10-26T17:00:00Z", "IS_VOIDED": True},
        row | {"SOURCE_REVISION": "9", "OBSERVED_AT_UTC": "2026-10-26T12:45:00Z"},
    ]
    assert read_file(tmp_path, doc, CUT.replace(hour=16)).rows == (doc["rows"][2],)
    current = read_file(tmp_path, doc)
    assert current.rows == (doc["rows"][1],)
    assert normalize(current.feed, current.rows[0], CTX).is_voided


def test_fact_identity_and_roundtrip():
    recipe = {
        "lifecycle_events": "EVT",
        "attendance_evidence": "EVT",
        "holding_evidence": "EVT",
        "actual_intervals": "AIV",
        "goal_amendments": "AMD",
        "defect_evidence": "DEF",
        "disruption_claims": "CLM",
        "excusal_decisions": "DEC",
    }
    for name, prefix in recipe.items():
        row = sample(name)
        if "EVIDENCE_REF" in row:
            row["EVIDENCE_REF"] = "private evidence reference"
        key, rev = source_identity(name, row)
        args = (CTX.scope, key)
        if prefix == "EVT":
            args = (CTX.scope, f"{name}:{key}#{rev}")
        elif prefix in ("AIV", "CLM", "DEC"):
            args = (*args, rev)
        fact = normalize(name, row, CTX)
        assert fact.id == digest_id(prefix, args)
        assert fact.source_key == key and fact.ingested_at == CUT
        raw = canonical_bytes(fact)
        assert decode_canonical(raw, type(fact)) == fact
        if ref := row.get("EVIDENCE_REF") or row.get("FEASIBILITY_REF"):
            assert ref.encode() not in raw
            assert sha256(ref.encode()).hexdigest().encode() in raw
        with pytest.raises(FrozenInstanceError):
            fact.id = "forged"
    claim = normalize("disruption_claims", sample("disruption_claims"), CTX)
    assert claim.evidence_shas == (sha256(b"kit-receipt-14").hexdigest(),)
    assert b"kit-receipt-14" not in canonical_bytes(claim)


def test_exact_line_job_and_person_resolution():
    row = sample("actual_intervals") | {"PERSON_KEY": " 007 ", "SOI": " Task-1 "}
    fact = normalize("actual_intervals", row, CTX)
    assert fact.person.native_id == " 007 " and fact.person.namespace == "fixture-demo"
    assert fact.work.job.native_id == " Task-1 "
    ctx = replace(CTX, phases={(1301, " Task-1 ", "WORK", 0): fact.work})
    assert normalize("actual_intervals", row, ctx) == fact
    for changed in (
        {"LINE_NUMBER": 1302},
        {"SOI": "Task-1"},
        {"SOI": " task-1 "},
        {"PHASE_ORDINAL": 1},
    ):
        with pytest.raises(ObservationError, match="UNKNOWN_PHASE"):
            normalize("actual_intervals", row | changed, ctx)
    assert source_identity("actual_intervals", row | {"SOURCE_EVENT_KEY": "x" * 129})[0].startswith(
        "invalid:"
    )


@pytest.mark.parametrize(
    ("feed", "change", "code"),
    [
        ("actual_intervals", {"END_UTC": "2026-10-26T10:01:00Z"}, "EMPTY_INTERVAL"),
        ("actual_intervals", {"LINE_NUMBER": "1301"}, "TYPE_MISMATCH"),
        ("actual_intervals", {"PHASE_ORDINAL": True}, "TYPE_MISMATCH"),
        ("actual_intervals", {"IS_VOIDED": "N"}, "BAD_BOOLEAN"),
        ("actual_intervals", {"IS_VOIDED": 0}, "BAD_BOOLEAN"),
        (
            "lifecycle_events",
            {"KIND": "REPORTED_COMPLETION", "VERIFIED": True},
            "REPORTED_NOT_VERIFIED",
        ),
        ("lifecycle_events", {"VERIFIED": True}, "VERIFIER_REQUIRED"),
        ("lifecycle_events", {"KIND": "DISAPPEARED"}, "DERIVED_ONLY"),
        ("lifecycle_events", {"KIND": "VOIDED"}, "SUPERSEDES_REQUIRED"),
        ("lifecycle_events", {"KIND": "PROGRESS", "SEGMENTS": "[1,1]"}, "BAD_SEGMENTS"),
        ("lifecycle_events", {"KIND": "PROGRESS", "SEGMENTS": [True]}, "BAD_SEGMENTS"),
        (
            "lifecycle_events",
            {"KIND": "PROGRESS", "PHASE_KIND": None, "SEGMENTS": [1]},
            "PHASE_REQUIRED",
        ),
        ("lifecycle_events", {"EFFECTIVE_AT_UTC": "2026-10-26T10:02:00Z"}, "EFFECTIVE_AFTER_RECORDED"),
        ("lifecycle_events", {"RECORDED_AT_UTC": "2026-10-26T10:02:00Z"}, "OBSERVED_BEFORE_RECORDED"),
        ("lifecycle_events", {"SOURCE_EVENT_KEY": "é"}, "UNVERIFIED_CODEPAGE"),
        ("defect_evidence", {"REWORK_CLASS": "X"}, "BAD_REWORK_CLASS"),
        ("defect_evidence", {"EVIDENCE_REF": None}, "ORIGIN_EVIDENCE_REQUIRED"),
        ("attendance_evidence", {"EVIDENCE_REF": None}, "ATTENDANCE_EVIDENCE_REQUIRED"),
        ("holding_evidence", {"EVIDENCE_REF": None}, "HOLDING_EVIDENCE_REQUIRED"),
        ("goal_amendments", {"FEASIBILITY_REF": None}, "FEASIBILITY_REQUIRED"),
        ("goal_amendments", {"WORK_REF": {"soi": "DEMO-1302-B2"}}, "BAD_JSON"),
        ("disruption_claims", {"EVIDENCE_REFS": "[]"}, "EVIDENCE_REQUIRED"),
        ("disruption_claims", {"CAUSE": "FREE_PASS"}, "BAD_CAUSE"),
        ("excusal_decisions", {"AUTHORITY_ROLE": "mechanic"}, "AUTHORITY_NOT_REVIEWER"),
        ("excusal_decisions", {"DECISION": "INVALID"}, "BAD_DECISION"),
    ],
)
def test_malformed_source_is_quarantinable(feed, change, code):
    with pytest.raises(ObservationError) as caught:
        normalize(feed, sample(feed) | change, CTX)
    assert caught.value.code == code


def test_sql_reads_all_feeds_under_one_snapshot(monkeypatch):
    calls = []
    conn = SimpleNamespace(close=lambda: calls.append("CLOSE"))
    store = SimpleNamespace(
        catalog="fixture-catalog", factory=SimpleNamespace(connect_reader=lambda: conn)
    )

    @contextmanager
    def transaction(c):
        assert c is conn
        calls.append("BEGIN")
        yield
        calls.append("END")

    def producer(c, catalog, spec):
        assert c is conn and catalog == "fixture-catalog"
        calls.append(spec.name)
        # RowsPublished on EVENT is the latest increment, never the cumulative count.
        return document(spec.name)["receipt"] | {"rows_published": 0}

    def sql_value(col, v):
        if col.endswith("_UTC"):
            return datetime.fromisoformat(v).replace(tzinfo=None)
        if col == "SHIFT_DATE":
            return date.fromisoformat(v)
        return v

    def query(c, spec, at, catalog):
        assert c is conn and at == CUT and catalog == "fixture-catalog"
        rows = document(spec.name)["rows"]
        return nullcontext([tuple(sql_value(k, row[k]) for k in spec.projection) for row in rows])

    monkeypatch.setattr(actuals, "landing_snapshot_transaction", transaction)
    monkeypatch.setattr(actuals, "_producer", producer)
    monkeypatch.setattr(actuals, "open_source_query", query)
    monkeypatch.setattr(actuals, "fetch_batches", lambda rows: ((row,) for row in rows))
    assert SqlObservationReader(store).read_all(CUT) == FixtureObservationReader(DIR).read_all(CUT)
    assert calls == ["BEGIN", *[s.name for s in FEEDS], "END", "CLOSE"]


def test_live_unapproved_producers_and_age_label():
    from focus.policy import load_policy

    policy = load_policy(Path(__file__).resolve().parents[2], "grading-demo-v1")
    # A configured reader by itself is no evidence of a live producer approval.
    unapproved = actuals.read_batches(policy, "live", object(), CUT)
    assert len(unapproved) == 8 and all(b.receipt.status == "NOT_PROBED" for b in unapproved)
    batches = actuals.read_batches(policy, "fixture", FixtureObservationReader(DIR), CUT)
    run = ObservationRun(CTX.scope, CUT, "FIXTURE", tuple(b.receipt for b in batches))
    assert actuals.freshness(None, CUT, policy) == "UNKNOWN"
    assert actuals.freshness(run, CUT + timedelta(days=1), policy) == "CURRENT"
    assert actuals.freshness(run, CUT + timedelta(days=1, microseconds=1), policy) == "STALE"
    assert coverage_reasons(run, CUT) == ()


def test_cited_defect_origin_keeps_only_category_and_hash():
    row = sample("disruption_claims") | {
        "CAUSE": "REWORK_INJECTION",
        "EVIDENCE_REFS": ["DEFECT:producer tag référence"],
    }
    fact = normalize("disruption_claims", row, CTX)
    assert fact.evidence_shas == ("DEFECT:" + sha256("producer tag référence".encode()).hexdigest(),)
    assert b"producer tag" not in canonical_bytes(fact)


def test_job_level_fact_and_optional_evidence_preserve_unknowns():
    row = sample("lifecycle_events") | {
        "KIND": "COMPLETED",
        "VERIFIED": False,
        "PHASE_KIND": None,
        "EVIDENCE_REF": None,
    }
    event = normalize("lifecycle_events", row, CTX)
    assert event.work is None and event.job.line == 1301 and event.job.native_id == "DEMO-1301-A1"
    assert not event.verified and event.evidence_sha is None
    correction = row | {
        "KIND": "CORRECTION",
        "SOURCE_EVENT_KEY": "fixed",
        "SUPERSEDES_EVENT_KEY": "A1-START",
    }
    fact = normalize("lifecycle_events", correction, replace(CTX, event_ids={"A1-START": event.id}))
    assert fact.supersedes_key == "A1-START" and fact.supersedes == event.id


def test_sql_receipt_status_and_watermark(monkeypatch):
    spec = FEEDS[0]
    sql = SqlObservationReader(SimpleNamespace(catalog="test-catalog"))

    def missing(*args):
        raise actuals._Invalid("RECEIPT_MISSING")

    monkeypatch.setattr(actuals, "_producer", missing)
    assert sql._read(None, spec, CUT).receipt.reason == "RECEIPT_MISSING"
    receipt = dict(document(spec.name)["receipt"])
    monkeypatch.setattr(actuals, "_producer", lambda *_: receipt)
    monkeypatch.setattr(actuals, "open_source_query", lambda *_: nullcontext([]))
    monkeypatch.setattr(actuals, "fetch_batches", lambda rows: rows)
    assert sql._read(None, spec, CUT).receipt.status == "CERTIFIED_EMPTY"
    receipt["covered_through_utc"] = CUT - timedelta(seconds=1)
    assert sql._read(None, spec, CUT).receipt.status == "EMPTY_UNCERTIFIED"
    receipt["complete"] = False
    assert sql._read(None, spec, CUT).receipt.reason == "RECEIPT_INCOMPLETE"


def test_origin_reference_never_crosses_aircraft_lines():
    from focus.ids import JobKey, PhaseKey

    row = sample("defect_evidence")
    work = PhaseKey(JobKey("DEMO", "787", 1303, row["SOI"], None, None, None, None), "WORK", 0)
    root = PhaseKey(replace(work.job, native_id=row["ROOT_SOI"]), "RELEASE", 0)
    phases = {
        (1303, row["SOI"], "WORK", 0): work,
        (1304, row["ROOT_SOI"], "RELEASE", 0): replace(root, job=replace(root.job, line=1304)),
    }
    with pytest.raises(ObservationError, match="UNKNOWN_PHASE"):
        normalize("defect_evidence", row, replace(CTX, phases=phases))
    phases[(1303, row["ROOT_SOI"], "RELEASE", 0)] = root
    assert normalize("defect_evidence", row, replace(CTX, phases=phases)).job == work.job
