"""Key-only reads of the sealed qualification projection, independently of the SQL view.

The CLI authorizes the snapshot scope and verifies its projection manifest before
calling. The projection describes certification windows, never duty feasibility.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from typing import NamedTuple

from focus.codec import canonical_bytes, strict_loads
from focus.data.fixture_store import FixtureStore
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.ids import require_id

type Store = FixtureStore | SqlStore
_WHOLE = {"QUALIFIED_WHOLE_WINDOW", "NO_REQUIREMENTS"}
_MISMATCH = "PROJECTION_READBACK_MISMATCH"


class _Row(NamedTuple):
    job_id: str
    phase_id: str
    slot: int
    role: str
    crew_count: int
    team: str
    bundle_id: str
    pool_id: str
    shift_id: str
    date: str
    shift: int
    projected: bool
    person: str | None
    decision: str | None
    start: datetime | str | None
    end: datetime | str | None
    count: int | None
    intervals: str | None
    executable: bool
    forecast: bool

    def slot_info(self):
        return {key: getattr(self, key) for key in _Row._fields[:7]}

    def shift_info(self):
        return {key: getattr(self, key) for key in _Row._fields[:11]}

    def person_info(self):
        first = [_stamp(self.start), _stamp(self.end)]
        pieces = strict_loads(self.intervals) if self.intervals is not None else [first]
        if (
            not isinstance(pieces, list)
            or len(pieces) != self.count
            or not pieces
            or pieces[0] != first
        ):
            raise SqlError(_MISMATCH)
        return {"person": self.person, "decision": self.decision, "qualified_intervals": pieces}


def _stamp(value):
    if isinstance(value, datetime):
        return value.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z")
    return value


def _fixture_rows(store, sid, *, job=None, person=None, day=None, shift=None):
    tables = store.get("artifact:" + sid).get("rows", {})

    def rows(table):
        table = "focus.Snapshot" + table
        if table not in tables:
            raise SqlError("ELIGIBILITY_DEFERRED")
        for row in tables[table]:
            if row["SnapshotId"] != sid:
                raise SqlError(_MISMATCH)
            yield row

    # Restrict indexes to the requested person early. A person query must not
    # cross every open job with every future shift of its team.
    people = {p["PersonId"]: p for p in rows("Person") if person is None or p["PersonId"] == person}
    members = {(m["PoolId"], m["PersonId"]): m for m in rows("PoolMember") if m["PersonId"] in people}
    person_pools = {k[0] for k in members} if person is not None else None
    pools = defaultdict(list)
    by_pool = {}
    for p in rows("Pool"):
        if person_pools is not None and p["PoolId"] not in person_pools:
            continue
        if day is not None and day.isoformat() != p["ShiftDate"]:
            continue
        if shift is not None and shift != p["ShiftNumber"]:
            continue
        pools[p["Team"]].append(p)
        by_pool[p["PoolId"]] = p

    jobs = {
        j["JobId"]: j
        for j in rows("Job")
        if (job is None or j["JobId"] == job) and j["Disposition"] == "ADMITTED"
    }
    phases = {
        (p["JobId"], p["PhaseId"])
        for p in rows("Phase")
        if p["Status"] == "OPEN" and p["JobId"] in jobs
    }
    demands = [
        d
        for d in rows("RoleDemand")
        if d["BlockedReason"] is None
        and (d["JobId"], d["PhaseId"]) in phases
        and d["DemandTeam"] in pools
    ]
    bundles = {d["BundleId"] for d in demands}
    decisions = defaultdict(list)
    qualified = defaultdict(list)
    for q in rows("Qualification"):
        pool = by_pool.get(q["PoolId"])
        if pool is None or q["BundleId"] not in bundles:
            continue
        if person is not None:
            if q["PersonId"] != person or q["Decision"] == "NOT_QUALIFIED":
                continue
            qualified[pool["Team"], q["BundleId"]].append(pool)
        decisions[q["PoolId"], q["BundleId"]].append(q)
    for d in demands:
        team = d["DemandTeam"]
        matching = pools[team] if person is None else qualified.get((team, d["BundleId"]), ())
        for p in matching:
            ident = p["PoolId"]
            head = (
                d["JobId"],
                d["PhaseId"],
                d["SlotOrdinal"],
                d["RoleCode"],
                d["CrewCount"],
                d["DemandTeam"],
                d["BundleId"],
                ident,
                p["ShiftId"],
                p["ShiftDate"],
                p["ShiftNumber"],
                p["EligibilityProjected"],
            )
            matches = decisions.get((ident, d["BundleId"]))
            if not matches:
                if person is None:
                    yield _Row(*head, None, None, None, None, None, None, False, False)
                continue
            for q in matches:
                pid = q["PersonId"]
                if pid not in people or (ident, pid) not in members:
                    raise SqlError(_MISMATCH)
                member = members[ident, pid]
                executable = (
                    jobs[d["JobId"]]["ExecutableEligible"]
                    and member["IsExecutable"]
                    and not people[pid]["IsSynthetic"]
                )
                yield _Row(
                    *head,
                    pid,
                    q["Decision"],
                    q["QualifiedFromUtc"],
                    q["QualifiedToUtc"],
                    q["QualifiedPieces"],
                    q["QualifiedIntervalsJson"],
                    executable,
                    member["IsForecast"],
                )


def _sql_rows(cur, store, sid, *, job=None, person=None, day=None, shift=None, view=False):
    # Filter by indexed transport ids before returning any data. Byte predicates protect
    # against collation aliases. SQL joins persisted facts, Python checks the purpose.
    if view:
        source = store.resolve("focus.vEligiblePersonJobShift")
        query = f"""SELECT JobId, PhaseId, SlotOrdinal, RoleCode, CrewCount, DemandTeam, BundleId,
          PoolId, ShiftId, ShiftDate, ShiftNumber, 1, PersonId, Decision, QualifiedFromUtc,
          QualifiedToUtc, QualifiedPieces, QualifiedIntervalsJson, EligibleExecutable, EligibleForecast
          FROM {source} pl WHERE """
    else:

        def table(name):
            return store.resolve("focus.Snapshot" + name)

        query = f"""SELECT d.JobId,d.PhaseId,d.SlotOrdinal,d.RoleCode,d.CrewCount,d.DemandTeam,d.BundleId,
          pl.PoolId,pl.ShiftId,pl.ShiftDate,pl.ShiftNumber,pl.EligibilityProjected,
          q.PersonId,q.Decision,q.QualifiedFromUtc,q.QualifiedToUtc,q.QualifiedPieces,q.QualifiedIntervalsJson,
          j.ExecutableEligible,m.IsExecutable,pe.IsSynthetic,m.IsForecast
          FROM {table("RoleDemand")} d
          JOIN {table("Job")} j ON j.SnapshotId=d.SnapshotId AND j.JobId=d.JobId
          JOIN {table("Phase")} ph ON ph.SnapshotId=d.SnapshotId AND ph.PhaseId=d.PhaseId AND ph.JobId=d.JobId
          JOIN {table("Pool")} pl ON pl.SnapshotId=d.SnapshotId AND pl.Team=d.DemandTeam
              AND CONVERT(varbinary(160),pl.Team)=CONVERT(varbinary(160),d.DemandTeam)
          LEFT JOIN {table("Qualification")} q ON q.SnapshotId=pl.SnapshotId AND q.PoolId=pl.PoolId AND q.BundleId=d.BundleId
          LEFT JOIN {table("PoolMember")} m ON m.SnapshotId=q.SnapshotId AND m.PoolId=q.PoolId AND m.PersonId=q.PersonId
          LEFT JOIN {table("Person")} pe ON pe.SnapshotId=m.SnapshotId AND pe.PersonId=m.PersonId
          WHERE d.BlockedReason IS NULL
              AND CONVERT(varbinary(24),j.Disposition)=CONVERT(varbinary(24),'ADMITTED')
              AND CONVERT(varbinary(12),ph.Status)=CONVERT(varbinary(12),'OPEN') AND """
    params = []
    for col, value in (
        ("pl.SnapshotId", sid),
        ("pl.JobId" if view else "d.JobId", job),
        ("q.PersonId", person),
    ):
        if value is not None:
            query += f"{col}=%s AND CONVERT(varbinary(80),{col})=%s AND "
            params.extend((value, bytearray(value.encode("ascii"))))
    if day is not None:
        query += "pl.ShiftDate=%s AND "
        params.append(day.isoformat())
    if shift is not None:
        query += "pl.ShiftNumber=%s AND "
        params.append(shift)
    cur.execute(query + "1=1", tuple(params))
    for result in iter(lambda: cur.fetchmany(512), []):
        if not result:
            break
        for row in result:
            prefix = (*row[:9], row[9].isoformat(), *row[10:18])
            if view:
                yield _Row(*prefix, bool(row[18]), bool(row[19]))
            else:
                eligible, member, synthetic, forecast = row[18:]
                if row[12] is not None and (synthetic is None or member is None):
                    raise SqlError(_MISMATCH)
                yield _Row(*prefix, eligible and member and not synthetic, forecast)


def _qualified(row):
    return row.projected and (row.decision in _WHOLE or row.decision == "QUALIFIED_PART_WINDOW")


def _group(rows, purpose, *, view=False):
    groups = {}
    deferred = False
    for row in rows:
        if not row.projected:
            deferred = True
            continue
        key = (row.date, row.shift, row.phase_id, row.slot, row.pool_id)
        if key not in groups:
            groups[key] = {**row.shift_info(), "people": []}
        if (view or _qualified(row)) and (row.executable if purpose == "EXECUTABLE" else row.forecast):
            groups[key]["people"].append(row.person_info())
    shifts = []
    for key in sorted(groups):
        group = groups[key]
        group["people"].sort(key=lambda p: p["person"])
        shifts.append(group)
    return shifts, deferred


def _diff(shifts, observed):
    def records(groups):
        for group in groups:
            slot = {k: v for k, v in group.items() if k != "people"}
            for person in group["people"]:
                yield canonical_bytes(slot | person)

    expected, actual = Counter(records(shifts)), Counter(records(observed))
    return [
        {"only_in": side, **strict_loads(row)}
        for side, difference in (("projection", expected - actual), ("sql", actual - expected))
        for row in sorted(difference.elements())
    ]


def job_shifts(
    store: Store,
    snapshot_id: str,
    job_id: str,
    day: date | None,
    shift: int | None,
    purpose: str,
    compare_sql: bool,
) -> dict:
    """Return only projected role slots. A projected slot may have zero eligible people."""
    require_id(snapshot_id, "SNP")
    require_id(job_id, "JOB")
    if purpose not in {"EXECUTABLE", "FORECAST"}:
        raise ValueError("INVALID_PURPOSE")
    filters = {"job": job_id, "day": day, "shift": shift}
    diff = []
    if isinstance(store, FixtureStore):
        if compare_sql:
            return {"status": "unavailable", "code": "SQL_REQUIRED", "shifts": []}
        shifts, deferred = _group(_fixture_rows(store, snapshot_id, **filters), purpose)
    else:
        with store.transaction() as cur:
            shifts, deferred = _group(_sql_rows(cur, store, snapshot_id, **filters), purpose)
            if compare_sql:
                observed, _ = _group(
                    _sql_rows(cur, store, snapshot_id, view=True, **filters), purpose, view=True
                )
                diff = _diff(shifts, observed)
    if deferred and not shifts and not diff:
        return {"status": "unavailable", "code": "ELIGIBILITY_NOT_PROJECTED", "shifts": []}
    result = {"status": "ok", "shifts": shifts}
    if compare_sql:
        result["diff"] = diff
        if diff:
            result.update(status="invalid", code="ELIGIBILITY_PARITY_DIFFERENCE")
    return result


def _slots(rows):
    slots = {}
    for row in rows:
        if not _qualified(row):
            continue
        key = row.job_id, row.phase_id, row.slot
        if key not in slots:
            slots[key] = {
                **row.slot_info(),
                "qualified_shifts": 0,
                "whole_window_shifts": 0,
                "executable_shifts": 0,
                "forecast_shifts": 0,
            }
        item = slots[key]
        item["qualified_shifts"] += 1
        item["whole_window_shifts"] += int(row.decision in _WHOLE)
        item["executable_shifts"] += int(row.executable)
        item["forecast_shifts"] += int(row.forecast)
    return [slots[k] for k in sorted(slots)]


def person_slots(store: Store, snapshot_id: str, person_id: str) -> list[dict]:
    """Summarize matching slots over this person's projected shifts only."""
    require_id(snapshot_id, "SNP")
    require_id(person_id, "PER")
    if isinstance(store, FixtureStore):
        return _slots(_fixture_rows(store, snapshot_id, person=person_id))
    with store.transaction() as cur:
        return _slots(_sql_rows(cur, store, snapshot_id, person=person_id))
