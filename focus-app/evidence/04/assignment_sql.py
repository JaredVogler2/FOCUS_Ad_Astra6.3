"""Storage test only. Exercise the disposable SQL smoke database in a rolled-back transaction.

The existing smoke run and policy supply placeholder foreign keys. The inputs and
candidate are test vectors, never a production snapshot or an accepted plan.
"""

import os
from collections.abc import Callable
from contextlib import closing
from decimal import Decimal
from fractions import Fraction
from time import perf_counter_ns

from focus.codec import strict_loads
from focus.data.sql import (
    SqlCatalog,
    SqlConnectionFactory,
    bulk_insert,
    encode_payload,
    verify_readback,
)
from focus.money import display_cents

from .projections import POLICY, ROOT, RUN
from .rehearse import settings

SCOPE = "SITE=DEMO;PROGRAM=787"
SNAPSHOT = "focus.Snapshot"
CANDIDATE = "focus.CandidatePlan"


def _empty(cur, catalog, snapshot):
    cur.execute(
        f"""SELECT DATABASE_PRINCIPAL_ID('slot_source'), DATABASE_PRINCIPAL_ID('slot_pipeline'),
            (SELECT COUNT_BIG(*) FROM {catalog.resolve(SNAPSHOT)} WHERE SnapshotId=%s),
            (SELECT COUNT_BIG(*) FROM {catalog.resolve(CANDIDATE)} WHERE SnapshotId=%s)""",
        (snapshot, snapshot),
    )
    if cur.fetchone() != (None, None, 0, 0):
        raise RuntimeError("Unexpected assignment rows or test principals")


def _readback(cur, catalog, table, row, payload):
    """Read all inserted columns, including exact cents projections and the unrounded payload."""
    columns = catalog.bulk_columns(table, row)
    key = columns[0]  # SnapshotId or CandidateId, the first field in each test projection.
    projection = ",".join(c.quoted for c in columns)
    cur.execute(
        f"SELECT {projection} FROM {catalog.resolve(table)} WHERE {key.quoted}=%s",
        (row[key.name],),
    )
    records = cur.fetchall()
    if records != [tuple(row.values())]:
        raise RuntimeError(f"{table} assignment readback mismatch")
    stored = dict(zip(row, records[0], strict=True))
    return strict_loads(verify_readback(stored["PayloadGzip"], payload.raw))


def _rates(cur, catalog, expected):
    target = catalog.resolve("focus.vActiveCustomerModelRate")
    cur.execute(
        f"""SELECT RateTableId, CustomerCode, MinorModel, DailyRateText, DailyRate, PriceStatus
              FROM {target} WHERE ScopeKey=%s""",
        (SCOPE,),
    )
    rates = {}
    revisions = set()
    for revision, customer, model, text, value, status in cur.fetchall():
        revisions.add(revision)
        key = (customer, model)
        price = (None, "UNPRICED_OPERATOR_MODEL") if text is None else (Decimal(text), "PRICED")
        if key in rates or (value, status) != price:
            raise RuntimeError("Duplicate or inconsistent customer/model rate")
        rates[key] = text
    if len(revisions) != 1 or not rates or rates != expected:
        raise RuntimeError("Active SQL rate revision does not match fixture coverage")
    return rates, revisions.pop()


def _candidate(snapshot, count, result, payload, elapsed_ms):
    known, unknown = result["known"], result["unknown"]
    counts = (known, unknown, result["assigned"], result["blocked"], result["deferred"])
    if (
        any(type(n) is not int or n < 0 for n in counts)
        or sum(counts[2:]) != count
        or known + unknown != count
    ):
        raise ValueError("Candidate does not reconcile with the aircraft census")
    return {
        "CandidateId": "CND-" + payload.content_sha,
        "SnapshotId": snapshot,
        "PolicyId": POLICY,
        "Purpose": "SCENARIO",
        "Mode": "FULL_SOLVE",
        "AlgorithmVersion": "storage-slot-trial-v1",
        "StopReason": "MOVE_LIMIT",
        "SolverStatus": "DISABLED",
        "GlobalOptimalityProven": False,
        "Seed": 0,  # Fixed test only, no stochastic search or wall-clock limit.
        "BudgetSeconds": 0,
        "ElapsedMs": elapsed_ms,
        "AircraftTotal": count,
        "CostKnownAircraft": known,
        "CostUnknownAircraft": unknown,
        "ControllableCostCentsDisplay": display_cents(Fraction(result["controllable_cents"]))
        if known
        else None,
        "UnavoidableCostCentsDisplay": display_cents(Fraction(result["unavoidable_cents"]))
        if known
        else None,
        "NvaMinutes": result["travel_minutes"],
        "OvertimeMinutes": 0,
        "CrewChanges": 0,
        "UnplacedForCapacity": result["deferred"],
        "DefendedCommitments": 0,
        "ExactCommitments": 0,
        "CostSteering": "none" if not known else "partial" if unknown else "full",
        "ContentSha": payload.content_sha,
        "PayloadGzip": payload.payload_gzip,
    }


def _trial(cur, catalog, header, source_payload, expected_rates, calculate):
    cur.execute("""
        SET NOCOUNT ON; SET XACT_ABORT ON;
        CREATE USER [slot_source] WITHOUT LOGIN;
        ALTER ROLE [focus_source_worker] ADD MEMBER [slot_source];
        CREATE USER [slot_pipeline] WITHOUT LOGIN;
        ALTER ROLE [focus_pipeline_worker] ADD MEMBER [slot_pipeline];
    """)
    cur.execute("EXECUTE AS USER = 'slot_source'")
    try:
        cur.execute("SELECT IS_MEMBER('db_owner'), IS_MEMBER('focus_source_worker')")
        if cur.fetchone() != (0, 1):
            raise RuntimeError("Source role check failed")
        bulk_insert(cur, catalog, SNAPSHOT, [header], columns=header)
    finally:
        cur.execute("REVERT")
    cur.execute("EXECUTE AS USER = 'slot_pipeline'")
    try:
        cur.execute("SELECT IS_MEMBER('db_owner'), IS_MEMBER('focus_pipeline_worker')")
        if cur.fetchone() != (0, 1):
            raise RuntimeError("Pipeline role check failed")
        source = _readback(cur, catalog, SNAPSHOT, header, source_payload)
        rates, revision = _rates(cur, catalog, expected_rates)
        started = perf_counter_ns()
        result = calculate(source, rates.copy())
        elapsed_ms = (perf_counter_ns() - started) // 1_000_000
        payload = encode_payload(result)
        candidate = _candidate(
            header["SnapshotId"], header["CensusAircraft"], result, payload, elapsed_ms
        )
        bulk_insert(cur, catalog, CANDIDATE, [candidate], columns=candidate)
        verified = _readback(cur, catalog, CANDIDATE, candidate, payload)
    finally:
        cur.execute("REVERT")
    return verified, {
        "purpose": "SCENARIO",
        "scope": "disposable smoke fixture with placeholder run and policy IDs",
        "source_role": "focus_source_worker",
        "candidate_role": "focus_pipeline_worker",
        "rate_revision": revision,
        "rate_pairs": len(rates),
        "unpriced_pairs": sum(v is None for v in rates.values()),
        "source_sha256": source_payload.content_sha,
        "candidate_sha256": payload.content_sha,
    }


def exercise(
    source: dict,
    expected_rates: dict[tuple[str, int], str | None],
    calculate: Callable[[dict, dict], dict],
) -> dict:
    """Store one job per aircraft. Calculate from the SQL readback and query the seeded rates."""
    if source.get("synthetic") is not True or not source.get("jobs"):
        raise ValueError("Synthetic assignment fixture required")
    cfg = settings(os.environ)
    catalog = SqlCatalog(ROOT)
    count = len(source["jobs"])
    payload = encode_payload(source)
    snapshot = "SNP-" + payload.content_sha
    header = {
        "SnapshotId": snapshot,
        "SourceRunId": RUN,
        "PolicyId": POLICY,
        "Namespace": "FIXTURE",
        "CensusAircraft": count,
        "CensusJobs": count,
        "AdmittedJobs": count,
        "BlockedJobs": 0,
        "QuarantinedJobs": 0,
        "ExcludedJobs": 0,
        "ContentSha": payload.content_sha,
        "PayloadGzip": payload.payload_gzip,
    }
    with closing(SqlConnectionFactory(cfg).connect()) as conn, closing(conn.cursor()) as cur:
        cur.execute(
            "SELECT DB_NAME(), USER_NAME(), @@TRANCOUNT, XACT_STATE(), CONVERT(int, SERVERPROPERTY('ProductMajorVersion'))"
        )
        database, user, depth, state, version = cur.fetchone()
        if (database, user, depth, state, version) != (cfg.sql_database, "dbo", 1, 1, 16):
            raise RuntimeError("Expected a disposable SQL Server 2022 test transaction")
        cur.execute(
            f"SELECT Mode, Status, PolicyId, ScopeKey FROM {catalog.resolve('focus.SourceRun')} "
            "WHERE SourceRunId=%s",
            (RUN,),
        )
        if cur.fetchone() != ("FIXTURE", "COMPLETE", POLICY, SCOPE):
            raise RuntimeError("Missing smoke fixture")
        _empty(cur, catalog, snapshot)
        try:
            result, receipt = _trial(cur, catalog, header, payload, expected_rates, calculate)
        finally:
            conn.rollback()
        _empty(cur, catalog, snapshot)
    return {"result": result, "sql": {**receipt, "rows_after_rollback": 0}}
