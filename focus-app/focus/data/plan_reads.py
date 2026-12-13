"""Scoped, column-only queries for the accepted executable and forecast displays.

The caller supplies a verified binding, never a candidate or a client-provided
snapshot ID. Fixture and SQL paths expose the same wire types. Only the
repository sees transport rows and it filters them before handing them back.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal
from heapq import nsmallest

from focus.codec import canonical_bytes
from focus.data.fixture_store import FixtureStore
from focus.data.pipeline_headers import source_headers
from focus.data.runtime_store import Pipelines
from focus.data.sql import SqlError
from focus.ids import JobKey, PhaseKey

# These transport columns describe row ownership, not the requester grant.
_SCOPED = {
    "PlanAssignment": "Team",
    "PlanJobDisposition": "Team",
    "SnapshotJob": "Team",
    "SnapshotRosterSpan": "Team",
    "SnapshotTeamAuthority": "EffectiveTeam",
    "SnapshotPool": "Team",
    "SnapshotRoleDemand": "DemandTeam",
}
_PLAN = frozenset(
    {
        "PlanAssignment",
        "PlanCrewMember",
        "PlanDuty",
        "PlanJobDisposition",
        "PlanAircraftOutcome",
        "CommitmentResult",
    }
)
_ASSIGNMENT = (
    "AssignmentId JobId PhaseId PhaseKind SegmentOrdinal LineNumber Soi Team ShiftId "
    "ShiftDate ShiftNumber StartUtc EndUtc ElapsedMinutes StandardPersonMinutesDisplay "
    "DurationBasis CrewSize Conditional ConditionalReasons CommitmentOutcome"
)
_MONEY = (
    "RateAuthority DailyRateCentsDisplay ControllableCostCentsDisplay "
    "UnavoidableCostCentsDisplay MarginalDayCostCentsDisplay"
)
_OUTCOME = (
    "LineNumber CustomerCode MinorModel DueUtc FinishUtc FinishState MinutesLate CostState "
    "CostUnknownReason CriticalityState CriticalityDisplay OpenJobs UnplannedOpenJobs"
)
_JOBS = "JobId LineNumber Soi Team Disposition ReasonCode ReleaseUtc"
_KEY = "PlanId"


def _value(value):
    if isinstance(value, datetime):
        return value.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def _match(item, conditions):
    return all(
        (item[key] in value if isinstance(value, frozenset) else item[key] == value)
        for key, value in conditions.items()
    )


def _optional_day(value):
    return date.fromisoformat(value) if value else None


def _work_ids(work):
    # Rebuild transport identities from the *whole* native tuple, not SOI alone.
    job = work["job"]
    key = JobKey(
        **{
            **job,
            "effective_from": _optional_day(job["effective_from"]),
            "effective_to": _optional_day(job["effective_to"]),
        }
    )
    return key.id, PhaseKey(key, work["kind"], work["ordinal"]).id


class PlanReads:
    """Use within one request, with a single SQL transaction per plan."""

    def __init__(self, store, scope_key, binding, teams, *, economics=False):
        self.store = store
        self.scope = scope_key
        self.binding = binding
        self.teams = None if teams is None else frozenset(teams)
        self.economics = economics
        self.fixture = isinstance(store, FixtureStore)
        self.plan_id = binding.plan_id
        self.snapshot_id = binding.snapshot_id
        self.cursor = None

    def __enter__(self):
        if not self.fixture:
            self._transaction = self.store.transaction()
            self.cursor = self._transaction.__enter__()
        return self

    def __exit__(self, *args):
        if not self.fixture:
            return self._transaction.__exit__(*args)

    def _target(self, table):
        return self.store.resolve("focus." + table)

    def _select(self, columns, sql, params):
        self.cursor.execute(sql, params)
        for row in self.cursor:
            yield dict(zip(columns, map(_value, row), strict=True))

    def _conditions(self, table, filters):
        conditions = {
            k: (frozenset(v) if isinstance(v, (set, frozenset, tuple, list)) else v)
            for k, v in filters.items()
            if v is not None
        }
        if table in _SCOPED and self.teams is not None:
            owner = _SCOPED[table]
            selected = conditions.get(owner, self.teams)
            if not isinstance(selected, frozenset):
                selected = frozenset([selected])
            conditions[owner] = self.teams & selected
        return conditions

    def _id(self, table):
        if table in _PLAN:
            return _KEY, self.plan_id
        if table.startswith("Snapshot") and table != "Snapshot":
            return "SnapshotId", self.snapshot_id
        raise SqlError("OBJECT_NOT_ALLOWLISTED")

    def _query(self, table, columns, conditions):
        """Compile identifiers only from the schema, bind every predicate value."""
        key, identity = self._id(table)
        fields = self.store.catalog.bulk_columns("focus." + table, columns)
        where = [f"[{key}]=%s"]
        args = [identity]
        cols = self.store.catalog.bulk_columns("focus." + table, conditions) if conditions else ()
        for column in cols:
            value = conditions[column.name]
            many = isinstance(value, frozenset)
            name = column.quoted
            exact = column.name in ("Team", "EffectiveTeam", "DemandTeam", "BemsId")
            if many and len(value) == 1:
                value = next(iter(value))
                many = False
            if many and (len(value) > 100 or exact):
                # Keep plan-size IN filters to one parameter. Check membership
                # by full bytes even on case- and whitespace-insensitive SQL.
                wide_type = "nvarchar(max)" if column.sql_type.startswith("n") else "varchar(max)"
                where.append(
                    f"CONVERT(varbinary(max),{name}) IN (SELECT CONVERT(varbinary(max),[item]) "
                    f"FROM OPENJSON(%s) WITH ([item] {wide_type} '$'))"
                    if exact
                    else f"{name} IN (SELECT [item] FROM OPENJSON(%s) WITH ([item] {column.sql_type} '$'))"
                )
                args.append(canonical_bytes(sorted(value)).decode())
            elif many:
                where.append(f"{name} IN (" + ",".join(["%s"] * len(value)) + ")")
                args.extend(sorted(value))
            elif exact:
                # Leave the indexed equality predicate available for team seeks.
                where.append(f"{name}=%s")
                args.append(value)
                where.append(f"CONVERT(varbinary(max),{name})=%s")
                args.append(
                    bytearray(value.encode("utf-16-le" if column.sql_type.startswith("n") else "ascii"))
                )
            else:
                where.append(f"{name}=%s")
                args.append(value)
        return (
            ",".join(f.quoted for f in fields),
            f"FROM {self._target(table)} WHERE " + " AND ".join(where),
            tuple(args),
        )

    def _iter(self, table, fields, **filters):
        columns = fields.split()
        conditions = self._conditions(table, filters)
        if any(isinstance(v, frozenset) and not v for v in conditions.values()):
            return
        key, identity = self._id(table)
        if self.fixture:
            for row in self.store.display_rows(self.scope, identity, table):
                if row[key] == identity and _match(row, conditions):
                    yield {k: row[k] for k in columns}
            return
        selection, query, args = self._query(table, columns, conditions)
        yield from self._select(columns, f"SELECT {selection} {query}", args)

    def rows(self, table, fields, **filters):
        return list(self._iter(table, fields, **filters))

    def assignments(self, team=None, shift_id=None, line=None, job_id=None, day=None, ids=None):
        rows = self.rows(
            "PlanAssignment",
            _ASSIGNMENT,
            Team=team,
            ShiftId=shift_id,
            ShiftDate=day,
            AssignmentId=ids,
            LineNumber=line,
            JobId=job_id,
        )
        return sorted(rows, key=lambda r: (r["StartUtc"], r["AssignmentId"]))

    def inspection_phases(self, kinds, assigned_jobs):
        """A hold belongs to its production job or its authorized inspector assignment."""
        fields = (
            "PhaseId JobId PhaseKind LineNumber ElapsedMinutes DemandTeam HoldAfterWorkMinutes "
            "BuyoffKind BlockedReasonsJson"
        )
        where = {"PhaseKind": kinds, "Status": "OPEN"}
        if self.teams is None:
            yield from self._iter("SnapshotPhase", fields, **where)
        elif self.fixture:
            visible = {r["JobId"] for r in self._iter("SnapshotJob", "JobId")}
            yield from self._iter("SnapshotPhase", fields, **where, JobId=visible | assigned_jobs)
        elif self.teams:
            # Keep the job census inside SQL. Only inspector work on the
            # selected teams can supply an additional authorized job.
            selection, query, args = self._query(
                "SnapshotPhase", fields.split(), self._conditions("SnapshotPhase", where)
            )
            jobs, owned, params = self._query(
                "SnapshotJob", ["JobId"], self._conditions("SnapshotJob", {})
            )
            query += f" AND (JobId IN (SELECT {jobs} {owned})"
            args += params
            if assigned_jobs:
                query += " OR JobId IN (SELECT [id] FROM OPENJSON(%s) WITH ([id] varchar(80) '$'))"
                args += (canonical_bytes(sorted(assigned_jobs)).decode(),)
            yield from self._select(fields.split(), f"SELECT {selection} {query})", args)

    def outcomes(self, line=None):
        columns = _OUTCOME + (" " + _MONEY if self.economics else "")
        rows = self.rows("PlanAircraftOutcome", columns, LineNumber=line)
        return {r["LineNumber"]: r for r in sorted(rows, key=lambda r: r["LineNumber"])}

    def job_details(self, job_ids):
        return {
            r["JobId"]: r
            for r in self.rows(
                "SnapshotJob", "JobId Description StatusClass Disposition", JobId=job_ids
            )
        }

    def jobs(self, *, line=None, team=None, disposition=None, after=None, limit=100):
        """Stable index seek on the immutable per-plan JOB transport id."""
        # Admission belongs to the source cut. Show the final plan outcome
        # for those same jobs, including jobs admitted but left unscheduled.
        admitted = disposition == "ADMITTED"
        table = "SnapshotJob" if admitted else "PlanJobDisposition"
        fields = "JobId" if admitted else _JOBS
        filters = {"Team": team, "LineNumber": line, "Disposition": disposition}
        conditions = self._conditions(table, filters)
        columns = fields.split()
        if any(isinstance(v, frozenset) and not v for v in conditions.values()):
            return [], 0, None
        if self.fixture:
            total = 0

            def candidates():
                nonlocal total
                for row in self._iter(table, fields, **filters):
                    total += 1
                    if after is None or row["JobId"] > after:
                        yield row

            page = nsmallest(limit + 1, candidates(), key=lambda row: row["JobId"])
        else:
            selection, query, args = self._query(table, columns, conditions)
            self.cursor.execute(f"SELECT COUNT_BIG(*) {query}", args)
            total = self.cursor.fetchone()[0]
            if after is not None:
                query += " AND JobId > %s"
                args += (after,)
            page = list(
                self._select(
                    columns, f"SELECT TOP (%s) {selection} {query} ORDER BY JobId", (limit + 1, *args)
                )
            )
        marker = [page[limit - 1]["JobId"]] if len(page) > limit else None
        page = page[:limit]
        if admitted:
            page = sorted(
                self.rows("PlanJobDisposition", _JOBS, JobId={r["JobId"] for r in page}),
                key=lambda r: r["JobId"],
            )
        return page, total, marker

    def dispositions(self, zone):
        """Aggregate counts only. No per-job detail can escape the fleet rollup."""
        counts = defaultdict(Counter)
        releases = Counter()

        def bucket(release, n):
            instant = datetime.fromisoformat(_value(release))
            releases[instant.astimezone(zone).date().isoformat()] += n

        if self.fixture:
            for row in self.store.display_rows(self.scope, self.plan_id, "PlanJobDisposition"):
                if row["PlanId"] == self.plan_id:
                    counts[row["LineNumber"]][row["Disposition"]] += 1
                    if row["ReleaseUtc"] and row["Disposition"] in {"SCHEDULED", "CONDITIONAL"}:
                        bucket(row["ReleaseUtc"], 1)
        else:
            # Separate aggregates prevent each release instant being sent
            # once per aircraft. Site dates are resolved using the same IANA
            # rules as the schedule, including local DST boundaries.
            self.cursor.execute(
                "SELECT LineNumber,Disposition,PlannedRelease,COUNT_BIG(*) FROM "
                "(SELECT LineNumber,Disposition,CASE WHEN Disposition IN ('SCHEDULED','CONDITIONAL') "
                f"THEN ReleaseUtc END AS PlannedRelease FROM {self._target('PlanJobDisposition')} "
                "WHERE PlanId=%s) AS jobs GROUP BY GROUPING SETS ((LineNumber,Disposition),(PlannedRelease))",
                (self.plan_id,),
            )
            for line, state, release, n in self.cursor:
                if line is not None:
                    counts[line][state] += n
                elif release is not None:
                    bucket(release, n)
        return counts, releases

    def people(self, ids):
        # SnapshotTeamAuthority is canonical for a person's own team. Do not
        # infer visibility from having worked on the same aircraft or job.
        if self.teams is not None:
            ids = {r["PersonId"] for r in self._iter("SnapshotTeamAuthority", "PersonId", PersonId=ids)}
        return {
            r["PersonId"]: r["BemsId"]
            for r in self._iter("SnapshotPerson", "PersonId BemsId", PersonId=ids)
        }

    def crews(self, assignments):
        crew = self.rows(
            "PlanCrewMember",
            "AssignmentId PersonId RoleCode IsSynthetic",
            AssignmentId={a["AssignmentId"] for a in assignments},
        )
        visible = self.people({m["PersonId"] for m in crew})
        result = defaultdict(list)
        for m in sorted(crew, key=lambda r: r["PersonId"]):
            if m["PersonId"] in visible:
                result[m["AssignmentId"]].append(
                    {
                        "person_id": m["PersonId"],
                        "display_name": visible[m["PersonId"]],
                        "role": m["RoleCode"],
                        "synthetic": m["IsSynthetic"],
                    }
                )
        return result

    def duties(self, person_ids, shift_ids):
        fields = (
            "PersonId DutySeq Kind StartUtc EndUtc FromLine ToLine ShiftId "
            "AssignmentId RegularMinutes OvertimeMinutes"
        )
        return sorted(
            self.rows("PlanDuty", fields, PersonId=person_ids, ShiftId=shift_ids),
            key=lambda d: (d["PersonId"], d["DutySeq"]),
        )

    def latest_checks(self, assignments):
        keys = {a["AssignmentId"]: (a["Team"], a["ShiftId"]) for a in assignments}
        if not keys:
            return {}
        found = {}
        if self.fixture:
            for row in self.store.display_checks(self.scope, self.plan_id, self.teams):
                check = row["check"]
                aid = check["assignment_id"]
                if (
                    check["plan_id"] == self.plan_id
                    and keys.get(aid) == (check["team"], check["shift_id"])
                    and (
                        aid not in found
                        or datetime.fromisoformat(check["checked_at"])
                        > datetime.fromisoformat(found[aid]["checked_at"])
                    )
                ):
                    found[aid] = {
                        k: check[k]
                        for k in ("rank", "allowed", "checked_at", "reasons", "source_run_id")
                    }
        else:
            self.cursor.execute(
                "WITH recent AS (SELECT AssignmentId,Team,ShiftId,[Rank],Allowed,CheckedAtUtc,"
                "ReasonCodes,SourceRunId,ROW_NUMBER() OVER (PARTITION BY AssignmentId "
                "ORDER BY CheckedAtUtc DESC, DispatchCheckId DESC) AS rn "
                f"FROM {self._target('DispatchCheck')} WHERE PlanId=%s AND AssignmentId IN "
                "(SELECT [id] FROM OPENJSON(%s) WITH ([id] varchar(80) '$'))) "
                "SELECT AssignmentId,Team,ShiftId,[Rank],Allowed,CheckedAtUtc,ReasonCodes,SourceRunId "
                "FROM recent WHERE rn=1",
                (self.plan_id, canonical_bytes(sorted(keys)).decode()),
            )
            for aid, team, shift, rank, allowed, at, codes, source in self.cursor:
                if keys.get(aid) == (team, shift):
                    found[aid] = {
                        "rank": rank,
                        "allowed": bool(allowed),
                        "checked_at": _value(at),
                        "reasons": codes.split(",") if codes else [],
                        "source_run_id": source,
                    }
        return found

    def proposals(self, team, shift_id):
        if self.teams is not None and team not in self.teams:
            return []
        if self.fixture:
            rows = []
            for ident, item in self.store.display_additions(self.scope, self.plan_id, (team,)):
                if (item["scope"], item["plan_id"], item["team"], item["shift_id"]) != (
                    self.scope,
                    self.plan_id,
                    team,
                    shift_id,
                ):
                    continue
                job, phase = _work_ids(item["work"])
                rows.append(
                    {
                        "proposal_id": ident,
                        "assessed_at": item["assessed_at"],
                        "job": job,
                        "phase": phase,
                        "soi": item["work"]["job"]["native_id"],
                        "line": item["work"]["job"]["line"],
                        "feasible": not item["reasons"],
                        "reasons": item["reasons"],
                    }
                )
        else:
            self.cursor.execute(
                "SELECT TOP (1) WITH TIES ProposalId,AssessedAtUtc,JobId,PhaseId,Soi,LineNumber,Feasible,ReasonCodes "
                f"FROM {self._target('AdditionProposal')} WHERE PlanId=%s AND ShiftId=%s "
                "AND CONVERT(varbinary(160),Team)=%s AND CONVERT(varbinary(256),ScopeKey)=%s "
                "ORDER BY AssessedAtUtc DESC",
                (
                    self.plan_id,
                    shift_id,
                    bytearray(team.encode("utf-16-le")),
                    bytearray(self.scope.encode("utf-16-le")),
                ),
            )
            rows = [
                {
                    "proposal_id": ident,
                    "assessed_at": _value(at),
                    "job": job,
                    "phase": phase,
                    "soi": soi,
                    "line": line,
                    "feasible": bool(ok),
                    "reasons": codes.split(",") if codes else [],
                }
                for ident, at, job, phase, soi, line, ok, codes in self.cursor
            ]
        latest = max((r["assessed_at"] for r in rows), key=datetime.fromisoformat, default=None)
        return sorted((r for r in rows if r["assessed_at"] == latest), key=lambda r: r["proposal_id"])

    def report(self):
        """Use the exact objective the accepting pipeline recorded for *this* plan."""
        purpose = self.binding.purpose.lower()
        if self.fixture:
            entries = self.store.get("pipelines:" + self.scope).get("runs", {})
            run = max(
                (
                    (r["sequence"], key)
                    for key, r in entries.items()
                    if r.get(purpose + "_plan_id") == self.plan_id
                ),
                default=None,
            )
            pipeline_id = run[1] if run else None
        else:
            key = "ExecutablePlanId" if purpose == "executable" else "ForecastPlanId"
            self.cursor.execute(
                f"SELECT TOP (1) PipelineId FROM {self._target('PipelineRun')} WHERE {key}=%s "
                "AND ScopeKey=%s ORDER BY CreatedAtUtc DESC, PipelineId DESC",
                (self.plan_id, self.scope),
            )
            pipeline_id = (self.cursor.fetchone() or (None,))[0]
        if pipeline_id:
            report = Pipelines(self.store).status(self.scope, pipeline_id)
            if report and report.get(purpose + "_plan_id") == self.plan_id:
                return report
        return None

    def gaps(self):
        headers = source_headers(self.store, self.scope, self.binding.source_run_id)
        if not headers:
            return None
        counts = headers["gap_counts"]
        return [
            {"code": k, "count": n} for k, n in sorted(counts.items(), key=lambda p: (-p[1], p[0]))[:10]
        ]

    def calendar_gaps(self, line):
        """Only post-admission coverage checks of this line at the bound data cut."""
        source = self.binding.source_run_id
        codes = ("CALENDAR_ENDS_BEFORE_DUE", "CALENDAR_NO_DAYS_LEFT")
        if self.fixture:
            return [
                {"code": row["code"], "effect": row["effect"]}
                for row in self.store.display_rows(self.scope, source, "ReadinessGap")
                if row["line"] == line and row["code"] in codes
            ]
        return list(
            self._select(
                ["code", "effect"],
                f"SELECT GapCode,Effect FROM {self._target('ReadinessGap')} "
                "WHERE SourceRunId=%s AND LineNumber=%s AND GapCode IN (%s,%s) ORDER BY GapSeq",
                (source, line, *codes),
            )
        )

    def completion_history(self, line):
        """Only finalized outcomes. A history lookup never opens assignment detail."""
        if self.fixture:
            state = self.store.display_publication(self.scope)
            rows = []
            for purpose, changes in state.get("history", {}).items():
                for entry in changes:
                    plan_id = entry["plan_id"]
                    for outcome in self.store.display_rows(self.scope, plan_id, "PlanAircraftOutcome"):
                        if outcome["LineNumber"] == line and outcome["PlanId"] == plan_id:
                            rows.append(
                                {
                                    "plan_id": plan_id,
                                    "purpose": purpose,
                                    "accepted_at": entry["accepted_at"],
                                    "finish_utc": outcome["FinishUtc"],
                                    "finish_state": outcome["FinishState"],
                                }
                            )
            return sorted(rows, key=lambda r: (r["accepted_at"], r["plan_id"]), reverse=True)
        fields = ["plan_id", "purpose", "accepted_at", "finish_utc", "finish_state"]
        return list(
            self._select(
                fields,
                "SELECT h.PlanId,h.Purpose,h.AcceptedAtUtc,a.FinishUtc,a.FinishState "
                f"FROM {self._target('PlanHeadHistory')} h JOIN {self._target('PlanAircraftOutcome')} a "
                "ON h.PlanId=a.PlanId WHERE h.ScopeKey=%s AND CONVERT(varbinary(256),h.ScopeKey)=%s "
                "AND a.LineNumber=%s ORDER BY h.AcceptedAtUtc DESC,h.PlanId DESC",
                (self.scope, bytearray(self.scope.encode("utf-16-le")), line),
            )
        )

    def candidate_totals(self):
        if not self.economics:
            raise SqlError("ROLE_MISMATCH")
        keys = ["ControllableCostCentsDisplay", "UnavoidableCostCentsDisplay"]
        if self.fixture:
            candidate = next(
                self.store.display_rows(self.scope, self.binding.candidate_id, "CandidatePlan")
            )
            return {k: candidate.get(k) for k in keys}
        return next(
            self._select(
                keys,
                "SELECT ControllableCostCentsDisplay,UnavoidableCostCentsDisplay "
                f"FROM {self._target('CandidatePlan')} WHERE CandidateId=%s AND SnapshotId=%s",
                (self.binding.candidate_id, self.snapshot_id),
            )
        )

    def job_edges(self, job_id):
        """One-hop detail. Never disclose another team's job identifier."""
        fields = (
            "EdgeId FromNodeId ToNodeId FromJobId ToJobId LineNumber EdgeType LagMinutes IsHard Basis"
        )
        incoming = self.rows("SnapshotEdge", fields, ToJobId=job_id)
        outgoing = self.rows("SnapshotEdge", fields, FromJobId=job_id)
        adjacent = {r["FromJobId"] for r in incoming} | {r["ToJobId"] for r in outgoing}
        visible = self.job_details(adjacent - {None, job_id})
        groups = {"predecessors": [], "successors": [], "internal_edges": []}
        hidden = Counter()
        for group, edges, link in (
            ("predecessors", incoming, "FromJobId"),
            ("successors", outgoing, "ToJobId"),
        ):
            for edge in sorted(edges, key=lambda r: r["EdgeId"]):
                other = edge[link]
                if other == job_id:
                    if group == "successors":
                        continue
                    bucket = "internal_edges"
                elif other is not None and other not in visible:
                    hidden[group] += 1
                    continue
                else:
                    bucket = group
                groups[bucket].append(
                    {
                        "job_id": other,
                        "edge_id": edge["EdgeId"],
                        "kind": edge["EdgeType"],
                        "line": edge["LineNumber"],
                        "lag_minutes": edge["LagMinutes"],
                        "hard": bool(edge["IsHard"]),
                        "basis": edge["Basis"],
                        "from": edge["FromNodeId"],
                        "to": edge["ToNodeId"],
                    }
                )
        return {**groups, "restricted_links": dict(hidden)}
