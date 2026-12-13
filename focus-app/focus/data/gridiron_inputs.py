"""Scoped, read-only projections of the nine canonical views used for weekly evidence.

Person rows only leave the two explicit streaming methods. Callers gate access and
tokenize a member before retaining any assignment information. No person index is built.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import re
import zlib
from collections import defaultdict
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from fractions import Fraction
from pathlib import Path

from focus.codec import _convert, canonical_bytes, content_sha256, decode_canonical, strict_loads
from focus.contracts.evaluation import Components
from focus.contracts.planning import FrozenGoal
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.ids import JobKey, digest_id
from focus.money import display_decimal
from focus.timebase import as_utc

_DRIFT = "CANONICAL_VIEW_DRIFT"
_UNREADABLE = "FEED_UNREADABLE"
_TEAM = "ScopeKey Team ShiftId ProductionDay"
_HEAD = _TEAM + " EvaluationId"
_FIELDS = {
    "TeamShift": _TEAM + " ShiftNumber WindowStartUtc WindowEndUtc Status EvaluationId Revision "
    "GoalId PlanOfRecordId PolicySha ComponentsPayload EvaluatedAtUtc Version",
    "JobOutcome": _HEAD + " Seq UnitId JobId Soi LineNumber PhaseKind PhaseOrdinal Minutes Outcome "
    "Origin OutOfSequence",
    "GoalOfRecord": _HEAD
    + " GoalId PlanId WindowEndUtc OvertimeEndUtc UnitCount MembershipSha Payload",
    # Use the frozen payload for both rational quantities. Display columns are rounded.
    "GoalUnit": _HEAD + " GoalId UnitSeq UnitId JobId PhaseKind SegmentOrdinal LineNumber GateBasis",
    "DefectOrigin": "ScopeKey EvidenceId JobId RootJobId ReworkClass OriginTeam IngestedAtUtc ContentSha",
    "DefectFeedCoverage": "ScopeKey ObservationRunId AsOfUtc Mode Status Complete CoveredThroughUtc "
    "RowsSeen Admitted ContentSha IsHead",
    "CrewMembership": _HEAD + " PlanId AssignmentId JobId PhaseKind SegmentOrdinal ElapsedMinutes "
    "CrewSize PersonId RoleCode IsSynthetic",
    "TeamAuthority": "ScopeKey PlanId SnapshotId AcceptedAtUtc PersonId EffectiveTeam EffectiveBasis",
    "EvaluateWatermark": "ScopeKey EvaluatedThroughUtc",
}
_TABLES = frozenset(
    [
        "TeamShiftPerformance",
        "JobOutcome",
        "FrozenGoal",
        "GoalUnit",
        "DefectEvidence",
        "ObservationFeedReceipt",
        "EvaluateWatermark",
        "PlanAssignment",
        "PlanCrewMember",
        "SnapshotTeamAuthority",
    ]
)
_PERSON = {"PlanCrewMember", "SnapshotTeamAuthority"}


def _snake(column):
    return re.sub(r"(?<!^)(?=[A-Z])", "_", column).lower()


_NAMES = {k: tuple(map(_snake, v.split())) for k, v in _FIELDS.items()}
_IDENTITY = _NAMES["JobOutcome"][:5]


class InputError(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class Row(dict):
    """Mapping for hashing and attribute access for the canonical pooling API."""

    __slots__ = ()

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name) from None


def _check(value):
    if not value:
        raise InputError(_DRIFT)


@contextmanager
def _reading():
    try:
        yield
    except InputError:
        raise
    except SqlError as exc:
        raise InputError(_DRIFT if exc.number in (207, 208) else _UNREADABLE) from None
    except (OSError, EOFError, zlib.error):
        raise InputError(_UNREADABLE) from None
    except (KeyError, AttributeError, IndexError, TypeError, ValueError, OverflowError):
        raise InputError(_DRIFT) from None


def _instant(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return as_utc(value if value.tzinfo is not None else value.replace(tzinfo=UTC))


def _decode(raw, cls):
    return decode_canonical(raw, cls) if isinstance(raw, (str, bytes)) else _convert(raw, cls, True)


def _week(label):
    monday = date.fromisoformat(label + "-1")
    year, week, day = monday.isocalendar()
    _check(day == 1 and label == f"{year:04d}-W{week:02d}")
    return monday, monday + timedelta(days=7)


def _row(kind, source):
    row = Row((k, source[k]) for k in _NAMES[kind])
    for key, value in row.items():
        if value is not None and key.endswith("_utc"):
            row[key] = _instant(value)
    if "production_day" in row and type(row.production_day) is not date:
        row["production_day"] = date.fromisoformat(row.production_day)
    if kind == "TeamShift":
        c = _decode(row.pop("components_payload"), Components)
        row.update(components=c, reasons=c.reasons)
    elif kind == "JobOutcome":
        if row.minutes is not None:
            val = row.minutes
            if isinstance(val, dict):
                val = display_decimal(_convert(val, Fraction, True))
            _check(not isinstance(val, float))
            row["minutes"] = Fraction(val)
    elif kind == "GoalOfRecord":
        g = _decode(row.payload, FrozenGoal)
        _check(
            (
                g.id,
                g.team,
                g.shift_id,
                g.plan_id,
                g.membership_sha,
                len(g.units),
                g.window.end,
                g.ot_window.end if g.ot_window else None,
            )
            == (
                row.goal_id,
                row.team,
                row.shift_id,
                row.plan_id,
                row.membership_sha,
                row.unit_count,
                row.window_end_utc,
                row.overtime_end_utc,
            )
        )
        row["payload"] = g
    for key in ("complete", "is_head", "is_synthetic", "out_of_sequence"):
        if key in row:
            _check(row[key] in (0, 1))
            row[key] = bool(row[key])
    return row


def _units(goals, rows):
    by_id = {g.goal_id: g for g in goals}
    seen = set()
    out = []
    for row in rows:
        goal = by_id[row.goal_id]
        _check(all(row[k] == goal[k] for k in _IDENTITY) and row.unit_seq > 0)
        u = goal.payload.units[row.unit_seq - 1]
        _check(
            u.id not in seen
            and (u.id, u.job.id, u.job.line, u.phase.kind, u.segment, u.gate_basis)
            == (
                row.unit_id,
                row.job_id,
                row.line_number,
                row.phase_kind,
                row.segment_ordinal,
                row.gate_basis,
            )
        )
        seen.add(u.id)
        row.update(
            standard_person_minutes=u.standard_person_minutes,
            spm=u.standard_person_minutes,
            behind_factor=u.behind_factor,
        )
        out.append(row)
    _check(len(seen) == sum(g.unit_count for g in by_id.values()))
    return tuple(sorted(out, key=lambda r: (r.goal_id, r.unit_seq)))


def _head(shift):
    return {k: shift[k] for k in _IDENTITY}


def _negative_control(path):
    """The fixture owns its negative-control coordinates, including the start week."""
    league = strict_loads((path.parent / "demo_league.json").read_bytes())
    step = league["generator"]["fixture_mismatch"]
    teams = {f["code"]: f["focus_team"] for f in league["franchises"]}
    first, _ = _week(league["start_iso_week"])
    target = first + timedelta(weeks=step["week"] - 1, days=step["day"] - 1)
    return {(teams[step["franchise"]], target, step["shift"], step["seq"]): step["extra_minutes"]}


class _Scoped:
    def _scope(self, scope):
        if self.scope != scope or not scope:
            raise InputError("SCOPE_MISMATCH")


class FixtureInputs(_Scoped):
    """Mirror the current-evaluation joins over a single synthetic demo history."""

    def __init__(self, scope, records: Mapping, *, corrected=False, mismatch=None):
        self.scope = scope
        self._scope(scope)
        self._inject = mismatch or {}
        self._sources = records
        with _reading():
            self._shifts = {}
            self._week_plan = {}
            self._heads = {}
            self._jobs = defaultdict(list)
            self._units = defaultdict(list)
            self._goals = {}
            self._assignments = defaultdict(list)
            self._defects = []
            self._build(corrected)

    @classmethod
    def from_directory(cls, scope, path, *, corrected=False, inject_mismatch=True):
        """Verify every uncompressed stream before admitting the fixture."""
        with _reading():
            records = _Directory(Path(path))
            mismatch = _negative_control(Path(path)) if inject_mismatch else None
            return cls(scope, records, corrected=corrected, mismatch=mismatch)

    def _read(self, table):
        rows = self._sources[table]
        if isinstance(rows, Mapping):
            rows = (rows,)
        for row in rows:
            _check(row.get("scope_key", self.scope) == self.scope)
            yield row

    def _build(self, corrected):
        latest = {}
        for source in self._read("TeamShiftPerformance"):
            e = source["evaluation"]
            self._scope(e["scope_key"])
            if not corrected and e["revision"] > 1:
                continue
            s = _row(
                "TeamShift",
                {
                    **source,
                    **e,
                    "components_payload": e["components"],
                    "evaluated_at_utc": e["knowledge_time_utc"],
                    "version": e["revision"],
                },
            )
            key = s.team, s.shift_id
            prev = latest.get(key)
            _check(prev is None or s.revision != prev.revision)
            if prev is None or s.revision > prev.revision:
                latest[key] = s
        self._shifts = {s.evaluation_id: s for s in latest.values()}
        _check(len(latest) == len(self._shifts))
        weeks = defaultdict(list)
        for s in latest.values():
            if s.goal_id:
                self._heads[s.goal_id] = s
            weeks[s.production_day.isocalendar()[:2]].append(s)
        for number, key in enumerate(sorted(weeks), 1):
            first = min(weeks[key], key=lambda s: s.window_start_utc)
            self._week_plan[number] = (
                first.plan_of_record_id,
                first.window_start_utc - timedelta(minutes=5),
            )
        for r in self._read("JobOutcome"):
            s = self._shifts.get(r["evaluation_id"])
            if not s:
                continue
            j = _row("JobOutcome", {**r["job"], **_head(s), "seq": r["seq"]})
            # P24-12: SQL refuses a mismatch. A single fixture-only negative control
            # changes a projected minute after the history itself has been verified.
            key = s.team, s.production_day, s.shift_number, j.seq
            if key in self._inject:
                j["minutes"] += self._inject[key]
            self._jobs[s.evaluation_id].append(j)
        for raw in self._read("FrozenGoal"):
            s = self._heads.get(raw["id"])
            if s:
                _check(raw["id"] not in self._goals)
                self._goals[raw["id"]] = raw
        for u in self._read("GoalUnit"):
            self._units[u["goal_id"]].append(u)
        for row in self._read("PlanAssignment"):
            s = latest.get((row["team"], row["shift_id"]))
            if s and row["plan_id"] == s.plan_of_record_id:
                self._assignments[s.evaluation_id].append(row)
        for raw in self._read("DefectEvidence"):
            job = _convert(raw["job"], JobKey, True)
            root = replace(job, native_id=raw["root_soi"]).id if raw["root_soi"] else None
            self._defects.append(
                _row(
                    "DefectOrigin",
                    {
                        **raw,
                        "scope_key": self.scope,
                        "evidence_id": raw["id"],
                        "job_id": job.id,
                        "root_job_id": root,
                        "ingested_at_utc": raw["ingested_at"],
                        "content_sha": content_sha256(
                            {k: v for k, v in raw.items() if k != "ingested_at"}
                        ),
                    },
                )
            )
        marks = tuple(self._read("EvaluateWatermark"))
        _check(len(marks) <= 1)
        self._watermark = _instant(marks[0]["evaluated_through_utc"]) if marks else None
        receipts = [r for r in self._read("ObservationFeedReceipt") if r["feed"] == "defect_evidence"]
        _check(len(receipts) <= 1)
        self._coverage = None
        if receipts:
            self._coverage = _row(
                "DefectFeedCoverage",
                {
                    **receipts[0],
                    "scope_key": self.scope,
                    "observation_run_id": digest_id("OBR", (self.scope, self._watermark, "FIXTURE")),
                    "as_of_utc": self._watermark,
                    "mode": "FIXTURE",
                    "is_head": True,
                },
            )

    def team_shifts(self, scope, teams, iso_week):
        self._scope(scope)
        with _reading():
            first, last = _week(iso_week)
            selected = set(teams)
            return tuple(
                sorted(
                    (
                        Row(s)
                        for s in self._shifts.values()
                        if s.team in selected and first <= s.production_day < last
                    ),
                    key=lambda s: (s.production_day, s.shift_number, s.team),
                )
            )

    def job_outcomes(self, scope, evals):
        self._scope(scope)
        return tuple(
            Row(j)
            for k in sorted(set(evals))
            for j in sorted(self._jobs.get(k, ()), key=lambda r: r.seq)
        )

    def goals_of_record(self, scope, evals):
        self._scope(scope)
        out = []
        with _reading():
            for k in sorted(set(evals) & self._shifts.keys()):
                s = self._shifts[k]
                g = self._goals.get(s.goal_id)
                if g:
                    ot = g["ot_window"]
                    out.append(
                        _row(
                            "GoalOfRecord",
                            {
                                **_head(s),
                                "goal_id": g["id"],
                                "plan_id": g["plan_id"],
                                "window_end_utc": g["window"]["end"],
                                "overtime_end_utc": ot["end"] if ot else None,
                                "unit_count": len(g["units"]),
                                "membership_sha": g["membership_sha"],
                                "payload": g,
                            },
                        )
                    )
            return tuple(out)

    def goal_units(self, scope, goal_ids):
        self._scope(scope)
        with _reading():
            rows = [self._heads[g] for g in set(goal_ids) & self._heads.keys()]
            goals = self.goals_of_record(scope, [s.evaluation_id for s in rows])
            return _units(
                goals,
                (
                    _row("GoalUnit", {**u, **_head(s)})
                    for s in rows
                    for u in self._units.get(s.goal_id, ())
                ),
            )

    def defect_feed_coverage(self, scope):
        self._scope(scope)
        return Row(self._coverage) if self._coverage else None

    def defect_origins(self, scope, start_utc, end_utc):
        self._scope(scope)
        first, last = as_utc(start_utc), as_utc(end_utc)
        return tuple(
            sorted(
                (Row(d) for d in self._defects if first <= d.ingested_at_utc < last),
                key=lambda d: d.evidence_id,
            )
        )

    def evaluate_watermark(self, scope):
        self._scope(scope)
        return self._watermark

    def crew_rows(self, scope, evals):
        self._scope(scope)
        with _reading():
            jobs = {
                (a["plan_id"], a["assignment_id"]): (self._shifts[k], a)
                for k in set(evals)
                for a in self._assignments.get(k, ())
            }
            if not jobs:
                return
            for person in self._read("PlanCrewMember"):
                ref = jobs.get((person["plan_id"], person["assignment_id"]))
                if ref:
                    s, a = ref
                    yield _row("CrewMembership", {**person, **a, **_head(s)})

    def team_authority(self, scope, week=None):
        self._scope(scope)
        with _reading():
            if not self._week_plan:
                return
            which = max(self._week_plan) if week is None else week
            if which not in self._week_plan:
                return
            plan, accepted = self._week_plan[which]
            for person in self._read("SnapshotTeamAuthority"):
                if person["week"] == which:
                    yield _row(
                        "TeamAuthority",
                        {
                            **person,
                            "scope_key": scope,
                            "plan_id": plan,
                            "snapshot_id": digest_id("SNP", ("gridiron_demo", plan)),
                            "accepted_at_utc": accepted,
                            "effective_basis": "EFFECTIVE_ASSIGNMENT",
                        },
                    )


class _Directory:
    """Fixed filenames only. Retain verified bytes on disk and verify each stream before use."""

    def __init__(self, path):
        self.path = path
        self.manifest = strict_loads((path / "manifest.json").read_bytes())
        _check(self.manifest.keys() == {k + ".jsonl.gz" for k in _TABLES})
        for k in _PERSON:
            self._verified(k)

    def _verified(self, table):
        name = table + ".jsonl.gz"
        with gzip.open(self.path / name, "rb") as stream:
            data = stream.read(64 * 1024 * 1024 + 1)
        _check(
            len(data) <= 64 * 1024 * 1024 and hashlib.sha256(data).hexdigest() == self.manifest[name]
        )
        return data

    def __getitem__(self, table):
        return (strict_loads(line) for line in io.BytesIO(self._verified(table)))


def _column(key):
    if key.endswith("Utc"):
        # Keep datetime2(6) precision independent of the DB-Lib datetime converter.
        return f"CONVERT(varchar(27),v.{key},126) AS {key}"
    if key == "ProductionDay":
        return f"CONVERT(char(10),v.{key},23) AS {key}"
    return f"v.{key}"


def _stamp(utc):
    return as_utc(utc).replace(tzinfo=None).isoformat(timespec="microseconds")


class SqlInputs(_Scoped):
    """Every query starts with one exact scope and uses only the worker's canonical grants."""

    def __init__(self, scope, store: SqlStore):
        self.scope = scope
        self._scope(scope)
        self.store = store

    def _rows(self, scope, kind, *, where="", args=(), selection=None):
        self._scope(scope)
        with _reading():
            fields = _FIELDS[kind].split()
            columns = ",".join(_column(key) for key in fields)
            name = "gridiron.v" + ("" if kind == "EvaluateWatermark" else "Canonical") + kind
            table = self.store.resolve(name)
            predicate = "v.ScopeKey=%s AND CONVERT(varbinary(256),v.ScopeKey)=%s"
            params = (scope, bytearray(scope.encode("utf-16le")))
            selected = None
            if selection is not None:
                key, ids = selection
                selected = set(ids)
                if not selected:
                    return
                _check(key in ("Team", "EvaluationId", "GoalId"))
                width = 80
                dtype = "nvarchar" if key == "Team" else "varchar"
                encoding = "utf-16le" if key == "Team" else "ascii"
                _check(
                    all(
                        type(v) is str
                        and 0 < len(v.encode(encoding)) <= width * (2 if key == "Team" else 1)
                        and "\x00" not in v
                        for v in selected
                    )
                )
                # OPENJSON avoids the parameter-count limit. Binary equality also excludes
                # case, accent and trailing-space aliases under the database collation.
                predicate += f""" AND EXISTS (SELECT 1 FROM OPENJSON(%s)
                    WITH (id {dtype}({width}) '$') x WHERE x.id=v.{key}
                    AND CONVERT(varbinary(160),x.id)=CONVERT(varbinary(160),v.{key}))"""
                params += (canonical_bytes(sorted(selected)).decode(),)
            if where:
                predicate += " AND " + where
            with self.store.transaction() as cursor:
                cursor.execute(f"SELECT {columns} FROM {table} v WHERE {predicate}", (*params, *args))
                _check([c[0] for c in cursor.description] == fields)
                for record in cursor:
                    values = dict(zip(_NAMES[kind], record, strict=True))
                    _check(values["scope_key"] == scope)
                    if selected is not None:
                        _check(values[_snake(key)] in selected)
                    yield _row(kind, values)

    def team_shifts(self, scope, teams, iso_week):
        with _reading():
            first, last = _week(iso_week)
            rows = self._rows(
                scope,
                "TeamShift",
                selection=("Team", teams),
                where="v.ProductionDay>=%s AND v.ProductionDay<%s",
                args=(first.isoformat(), last.isoformat()),
            )
            return tuple(sorted(rows, key=lambda s: (s.production_day, s.shift_number, s.team)))

    def job_outcomes(self, scope, evals):
        rows = self._rows(scope, "JobOutcome", selection=("EvaluationId", evals))
        return tuple(sorted(rows, key=lambda j: (j.evaluation_id, j.seq)))

    def goals_of_record(self, scope, evals):
        rows = self._rows(scope, "GoalOfRecord", selection=("EvaluationId", evals))
        return tuple(sorted(rows, key=lambda g: g.evaluation_id))

    def goal_units(self, scope, goal_ids):
        with _reading():
            selection = ("GoalId", set(goal_ids))
            goals = self._rows(scope, "GoalOfRecord", selection=selection)
            units = self._rows(scope, "GoalUnit", selection=selection)
            return _units(goals, units)

    def defect_feed_coverage(self, scope):
        rows = list(self._rows(scope, "DefectFeedCoverage", where="v.IsHead=1"))
        _check(len(rows) <= 1 and (not rows or rows[0].is_head))
        return rows[0] if rows else None

    def defect_origins(self, scope, start_utc, end_utc):
        rows = self._rows(
            scope,
            "DefectOrigin",
            where="v.IngestedAtUtc>=%s AND v.IngestedAtUtc<%s",
            args=(_stamp(start_utc), _stamp(end_utc)),
        )
        return tuple(sorted(rows, key=lambda d: d.evidence_id))

    def evaluate_watermark(self, scope):
        rows = list(self._rows(scope, "EvaluateWatermark"))
        _check(len(rows) <= 1)
        return rows[0].evaluated_through_utc if rows else None

    def crew_rows(self, scope, evals):
        yield from self._rows(scope, "CrewMembership", selection=("EvaluationId", evals))

    def team_authority(self, scope, week=None):
        # The view grants only the head executable snapshot, with no historical accessor.
        yield from self._rows(scope, "TeamAuthority")
