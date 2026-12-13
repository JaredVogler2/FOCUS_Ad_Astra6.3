"""Scoped display-only reads. No scheduling artifact is retrievable from these queries."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import cache

from focus.calendar import ShiftPolicy, local_date_of, parse_shift_id, shift_containing, shifts_between
from focus.codec import require_hashes, strict_loads
from focus.data.gridiron_reads import GridironReadModels
from focus.data.plan_store import _PROJECTION_KEYS
from focus.data.runtime_store import _web_errors
from focus.data.sql import SqlError
from focus.ids import require_id
from focus.runtime import Heads, PlanHead, SourceHead
from focus.timebase import as_utc, from_minute, to_minute

__all__ = ("FixtureReadModels", "GridironReadModels", "PlanBindingRow", "SqlReadModels")


def _instant(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return as_utc(value) if value.tzinfo else value.replace(tzinfo=UTC)


def _stamp(value):
    return _instant(value).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class PlanBindingRow:
    plan_id: str
    purpose: str
    candidate_id: str
    snapshot_id: str
    source_run_id: str
    policy_id: str
    accepted_at: datetime
    cutoff_utc: datetime
    target_shift: tuple[date, int] | None
    manifest_sha: str | None
    published_projection_manifest_sha: str
    manifest_row_counts: dict | None
    counted_rows: dict
    manifest_purged_at: datetime | None
    readback_valid: bool
    readback_content_sha: str | None
    content_sha: str
    project_verified: bool | None

    @property
    def verified(self):
        try:
            require_hashes(self.manifest_sha, self.content_sha)
        except (ValueError, TypeError):
            return False
        counts = self.manifest_row_counts
        return (
            self.manifest_sha == self.published_projection_manifest_sha
            and type(counts) is dict
            and counts.keys() == _PROJECTION_KEYS.keys()
            and all(type(x) is int and x >= 0 for x in counts.values())
            and counts == self.counted_rows
            and self.readback_valid
            and self.readback_content_sha == self.content_sha
            and self.manifest_purged_at is None
            and self.project_verified is not False
        )


class _Reader:
    def __init__(self, services):
        self.services = services
        self.scope = services.settings.scope_key
        self.policy = services.policies.planning
        self.store = services.repositories.plans.store

    def _check(self, scope):
        if scope != self.scope:
            raise SqlError("SCOPE_MISMATCH")

    def heads(self, scope_key):
        with _web_errors():
            self._check(scope_key)
            source, plans, metadata = self._heads()

            def checked(purpose):
                if purpose not in plans:
                    return None
                pid, version, accepted = plans[purpose]
                row = self.plan_binding(pid)
                ok = bool(
                    row and row.verified and row.purpose == purpose and row.accepted_at == accepted
                )
                return PlanHead(pid, version, accepted, ok)

            return Heads(source, checked("EXECUTABLE"), checked("FORECAST"), **metadata)

    def context(self, scope_key, heads, scope, now):
        with _web_errors():
            self._check(scope_key)
            evidence = self._evidence()
            if evidence["as_of"] is not None:
                now = max(now, _instant(evidence["as_of"]))
            clock = ShiftPolicy.from_policy(self.policy)
            site = self.services.settings.site
            minute = to_minute(now)
            current = shift_containing(minute, clock, site)
            day = local_date_of(minute, clock)
            following = next(
                s for s in shifts_between(day, day + timedelta(days=1), clock, site) if s.start > minute
            )
            shift = {
                "now": _stamp(now),
                "current_shift_id": current.id if current else None,
                "next_shift_start_utc": _stamp(from_minute(following.start)),
            }
            teams = None if scope.all_teams else scope.teams
            plan = heads.executable
            pid = plan.plan_id if plan and plan.manifest_ok else None
            source = heads.source.run_id if heads.source else None
            jobs, assigned, goals = self._choices(pid, source, teams)
            labels = {t for t, _ in jobs if t}
            labels.update(t for t, _, _ in (*assigned, *goals))
            dates = sorted({d for _, d, _ in goals or assigned})
            primary = min(assigned or goals, key=lambda x: (x[1], x[2], x[0]), default=None)
            team_order = sorted(
                {t for t, _, _ in assigned}, key=lambda t: (not primary or t != primary[0], t)
            )
            team_order += sorted(labels.difference(team_order))
            choices = {
                "teams": team_order,
                "lines": sorted({line for _, line in jobs}),
                "obligation_dates": dates,
                "default_team": team_order[0] if team_order else None,
                "default_date": primary[1] if primary else None,
                "default_shift": primary[2] if primary else None,
            }
            return {"choices": choices, "evidence": evidence, "shift": shift}


class FixtureReadModels(_Reader):
    def _plans(self):
        latest = self.store.display_publication(self.scope).get("heads")
        if latest is None:
            latest = self.store.publication_headers(self.scope)
        return {k: (v["plan_id"], v["version"], _instant(v["accepted_at"])) for k, v in latest.items()}

    def current_head(self, purpose):
        with _web_errors():
            return self._plans().get(purpose)

    def _heads(self):
        head = self.store.get("source-head:" + self.scope).get("head")
        source = None
        if head:
            run = head["run_id"]
            report = self.store.source_headers(self.scope, run) or {}
            freshness = max(
                (
                    Decimal(r["freshness_hours"])
                    for r in report.get("datasets", ())
                    if r["freshness_hours"] is not None
                ),
                default=None,
            )
            source = SourceHead(
                run,
                head["version"],
                _instant(head["cutoff_utc"]),
                _instant(head["updated_at"]),
                str(freshness) if freshness is not None else None,
            )
        return source, self._plans(), {}

    def revision_stamp(self, scope_key):
        with _web_errors():
            self._check(scope_key)
            plans = self.store.display_publication(self.scope).get("heads", {})
            return (
                self.store.get("source-head:" + self.scope).get("head", {}).get("version"),
                plans.get("EXECUTABLE", {}).get("version"),
                plans.get("FORECAST", {}).get("version"),
                self.store.display_hint("observations:" + self.scope).get("version"),
                self.store.display_hint("history:" + self.scope).get("evaluations"),
                self.policy.policy_id,
            )

    def _evidence(self):
        record = self.store.display_hint("observations:" + self.scope)
        return {
            "observation_run_id": record.get("observation_run_id"),
            "as_of": record.get("as_of"),
            "feeds": sorted(record.get("feeds", []), key=lambda r: r["feed"]),
        }

    def _choices(self, pid, source, teams):
        def records(key, name):
            return self.store.display_rows(self.scope, key, name) if key else ()

        def visible(team):
            return teams is None or team in teams

        run = next(iter(records(source, "SourceRun")), {})
        jobs = {
            (r["Team"], r["LineNumber"])
            for r in records(run.get("snapshot_id"), "LineChoice")
            if visible(r.get("Team"))
        }
        assigned = {
            (r["Team"], r["ShiftDate"], r["ShiftNumber"])
            for r in records(pid, "AssignmentChoice")
            if visible(r["Team"])
        }
        goals = set()
        for row in records(pid, "GoalChoice"):
            if visible(row["team"]):
                _, day, number = parse_shift_id(row["shift_id"])
                goals.add((row["team"], day.isoformat(), number))
        return jobs, assigned, goals

    def plan_binding(self, plan_id):
        require_id(plan_id, "PLN")
        with _web_errors():
            doc = self.store.display_publication(self.scope)
            plan = doc.get("plans", {}).get(plan_id)
            if not plan or (plan.get("id"), plan.get("scope")) != (plan_id, self.scope):
                return None
            # Acceptance and projection precede finalization. A URL alone must
            # never expose a plan that was never released to the floor.
            if not any(
                e.get("plan_id") == plan_id and e.get("accepted_at") == plan.get("accepted_at")
                for e in doc.get("history", {}).get(plan.get("purpose"), ())
            ):
                return None
            try:
                manifest = doc["manifests"][plan_id]
                tables = doc["tables"][plan_id]
                counts = {
                    k: sum(ref["count"] for ref in tables[k]) for k in _PROJECTION_KEYS if k in tables
                }
                for table in _PROJECTION_KEYS:
                    for ref in tables.get(table, ()):
                        require_hashes(ref["sha"])
                        page = self.store._folder("publication:" + self.scope) / (ref["sha"] + ".rows")
                        if page.is_symlink() or page.stat().st_size != ref["bytes"]:
                            return None
                candidate_id = plan["candidate_id"]
                candidate = next(self.store.display_rows(self.scope, candidate_id, "CandidatePlan"))
                sid = candidate["SnapshotId"]
                snapshot = next(self.store.display_rows(self.scope, sid, "Snapshot"))
                source = snapshot["SourceRunId"]
                run = next(self.store.display_rows(self.scope, source, "SourceRun"))
                proof = next(
                    (
                        r
                        for r in self.store.display_rows(self.scope, plan_id, "ValidationReceipt")
                        if r["id"] == plan["readback_validation_id"]
                    ),
                    {},
                )
                verified = (
                    self.store.display_index("pipelines:" + self.scope, self.scope)
                    .get("verified", {})
                    .get(plan_id)
                )
                clean = (
                    proof.get("valid") is True
                    and proof["kind"] == "READBACK"
                    and proof["stage_id"] == plan["stage_id"]
                    and proof["candidate_id"] == candidate_id
                    and proof["required_skips"] == proof["violations"] == 0
                    and proof["snapshot_sha"] == sid[4:]
                    and plan["source_run_id"] == source
                    and plan["key_id"] == manifest.get("key_id")
                    and plan["purpose"] == candidate["Purpose"]
                    and snapshot["PolicyId"] == candidate["PolicyId"] == run["policy_id"]
                    and run["status"] == "COMPLETE"
                )
                target = doc["target_shifts"].get(plan_id)
                purge = manifest["purged_at"]
                return PlanBindingRow(
                    plan_id,
                    plan["purpose"],
                    candidate_id,
                    sid,
                    source,
                    snapshot["PolicyId"],
                    _instant(plan["accepted_at"]),
                    _instant(run["cutoff"]),
                    (date.fromisoformat(target[0]), target[1]) if target else None,
                    manifest["sha"],
                    plan["projection_manifest_sha"],
                    manifest["counts"],
                    counts,
                    _instant(purge) if purge else None,
                    clean,
                    proof.get("content_sha"),
                    plan["content_sha"],
                    verified,
                )
            except (KeyError, TypeError, ValueError, StopIteration, OSError):
                return None


@cache
def _ledger(root):
    # Use the installer's existing checksums. The web role can only read the ledger.
    from focus.duration_migration import update_chain
    from focus.migrations import _UPGRADES, build_baseline

    chain = update_chain(root, build_baseline(root), int(_UPGRADES[-1]))
    return [(m.number, m.sha, m.manifest_sha) for m, _ in chain]


def _exact(scope):
    return (scope, bytearray(scope.encode("utf-16le")))


def _team_filter(teams):
    if teams is None:
        return "", ()
    if not teams:
        return " AND 1=0", ()
    args = tuple(bytearray(t.encode("utf-16le")) for t in sorted(teams))
    return " AND CONVERT(varbinary(160),Team) IN (" + ",".join(["%s"] * len(args)) + ")", args


class SqlReadModels(_Reader):
    """The app reader has no grants on PlanStage or planning input payload columns."""

    def _table(self, name):
        return self.store.resolve("focus." + name)

    def revision_stamp(self, scope_key):
        with _web_errors(), self.store.transaction() as cur:
            self._check(scope_key)
            name = self._table
            predicate = "ScopeKey=%s AND CONVERT(varbinary(256),ScopeKey)=%s"
            # SUM, not MAX, also changes on revisions at identical knowledge times (P26-03).
            cur.execute(
                f"""SELECT
                    (SELECT Version FROM {name("SourceHead")} WHERE {predicate}),
                    (SELECT Version FROM {name("PlanHead")} WHERE {predicate} AND Purpose='EXECUTABLE'),
                    (SELECT Version FROM {name("PlanHead")} WHERE {predicate} AND Purpose='FORECAST'),
                    (SELECT Version FROM {name("ObservationHead")} WHERE {predicate}),
                    (SELECT SUM(Version) FROM {name("EvaluationHead")} WHERE {predicate})""",
                _exact(scope_key) * 5,
            )
            return (*cur.fetchone(), self.policy.policy_id)

    def current_head(self, purpose):
        with _web_errors(), self.store.transaction() as cur:
            cur.execute(
                f"SELECT PlanId,Version,AcceptedAtUtc FROM {self._table('PlanHead')} "
                "WHERE ScopeKey=%s AND CONVERT(varbinary(256),ScopeKey)=%s AND Purpose=%s",
                (*_exact(self.scope), purpose),
            )
            row = cur.fetchone()
            return (row[0], row[1], _instant(row[2])) if row else None

    def _heads(self):
        name = self._table
        with self.store.transaction() as cur:
            cur.execute(
                f"""SELECT h.SourceRunId,h.Version,r.CutoffUtc,h.UpdatedAtUtc,
                    (SELECT MAX(FreshnessHours) FROM {name("SourceDataset")} WHERE SourceRunId=h.SourceRunId)
                    FROM {name("SourceHead")} h
                    JOIN {name("SourceRun")} r ON h.SourceRunId=r.SourceRunId AND r.Status='COMPLETE'
                      AND CONVERT(varbinary(256),r.ScopeKey)=CONVERT(varbinary(256),h.ScopeKey)
                    WHERE h.ScopeKey=%s AND CONVERT(varbinary(256),h.ScopeKey)=%s""",
                _exact(self.scope),
            )
            row = cur.fetchone()
            source = (
                SourceHead(
                    row[0],
                    row[1],
                    _instant(row[2]),
                    _instant(row[3]),
                    str(row[4]) if row[4] is not None else None,
                )
                if row
                else None
            )
            cur.execute(
                f"SELECT Purpose,PlanId,Version,AcceptedAtUtc FROM {name('PlanHead')} "
                "WHERE ScopeKey=%s AND CONVERT(varbinary(256),ScopeKey)=%s",
                _exact(self.scope),
            )
            plans = {p: (pid, version, _instant(accepted)) for p, pid, version, accepted in cur}
            cur.execute(
                f"SELECT Status FROM {name('Policy')} WHERE PolicyId=%s", (self.policy.policy_id,)
            )
            status = (cur.fetchone() or (None,))[0]
            cur.execute(
                f"SELECT Version,ScriptSha,ManifestSha FROM {name('SchemaVersion')} ORDER BY Version"
            )
            ledger = list(cur.fetchall())
        metadata = {"policy_status": status}
        # The disposable schema harness installs the current DDL directly. An empty
        # ledger there is not evidence of a migration. Live readiness requires it.
        if ledger:
            metadata.update(
                schema_version=str(ledger[-1][0]),
                schema_matches=ledger == _ledger(self.services.settings.app_root),
            )
        return source, plans, metadata

    def _evidence(self):
        name = self._table
        with self.store.transaction() as cur:
            cur.execute(
                f"""SELECT h.ObservationRunId,r.AsOfUtc,f.Feed,f.Status,f.Complete,f.CoveredThroughUtc
                    FROM {name("ObservationHead")} h
                    JOIN {name("ObservationRun")} r ON r.ObservationRunId=h.ObservationRunId
                      AND CONVERT(varbinary(256),r.ScopeKey)=CONVERT(varbinary(256),h.ScopeKey)
                    LEFT JOIN {name("ObservationFeedReceipt")} f ON f.ObservationRunId=h.ObservationRunId
                    WHERE h.ScopeKey=%s AND CONVERT(varbinary(256),h.ScopeKey)=%s ORDER BY f.Feed""",
                _exact(self.scope),
            )
            rows = cur.fetchall()
        return {
            "observation_run_id": rows[0][0] if rows else None,
            "as_of": _stamp(rows[0][1]) if rows else None,
            "feeds": [
                {
                    "feed": r[2],
                    "status": r[3],
                    "complete": bool(r[4]),
                    "covered_through_utc": _stamp(r[5]) if r[5] else None,
                }
                for r in rows
                if r[2] is not None
            ],
        }

    def _choices(self, pid, source, teams):
        auth, values = _team_filter(teams)
        name = self._table
        records = []
        with self.store.transaction() as cur:
            cur.execute(
                f"""SELECT DISTINCT j.Team,j.LineNumber FROM {name("SnapshotJob")} j
                    JOIN {name("Snapshot")} s ON s.SnapshotId=j.SnapshotId AND s.BaseSnapshotId IS NULL
                    JOIN {name("SourceRun")} r ON r.SourceRunId=s.SourceRunId AND r.Mode=s.Namespace
                    WHERE r.SourceRunId=%s AND r.ScopeKey=%s AND CONVERT(varbinary(256),r.ScopeKey)=%s
                      AND j.Disposition NOT IN ('VERIFIED_COMPLETE','EXCLUDED'){auth}""",
                (source, *_exact(self.scope), *values),
            )
            jobs = set(cur.fetchall())
            for table in ("PlanAssignment", "FrozenGoal"):
                cur.execute(
                    f"""SELECT DISTINCT a.Team,a.ShiftDate,a.ShiftNumber FROM {name(table)} a
                        JOIN {name("PublishedPlan")} p ON p.PlanId=a.PlanId
                        WHERE p.PlanId=%s AND p.ScopeKey=%s AND CONVERT(varbinary(256),p.ScopeKey)=%s{auth}""",
                    (pid, *_exact(self.scope), *values),
                )
                records.append({(t, d.isoformat(), n) for t, d, n in cur})
        return jobs, *records

    def plan_binding(self, plan_id):
        require_id(plan_id, "PLN")
        name = self._table
        counts = ", ".join(
            f"(SELECT COUNT_BIG(*) FROM {name(t)} WHERE PlanId=p.PlanId)" for t in _PROJECTION_KEYS
        )
        with _web_errors(), self.store.transaction() as cur:
            cur.execute(
                f"""SELECT p.PlanId,p.Purpose,p.CandidateId,p.SnapshotId,p.SourceRunId,p.PolicyId,
                    p.AcceptedAtUtc,r.CutoffUtc,p.PlannedForShiftDate,p.PlannedForShiftNumber,
                    m.ManifestSha,p.ProjectionManifestSha,m.RowCountsJson,m.PurgedAtUtc,
                    v.Valid,v.ContentSha,p.ContentSha,q.Status,q.ReceiptPayload,{counts}
                    FROM {name("PublishedPlan")} p
                    JOIN {name("PlanHeadHistory")} h ON h.PlanId=p.PlanId AND h.Purpose=p.Purpose
                      AND h.AcceptedAtUtc=p.AcceptedAtUtc AND h.ScopeKey=p.ScopeKey
                      AND CONVERT(varbinary(256),h.ScopeKey)=CONVERT(varbinary(256),p.ScopeKey)
                    JOIN {name("SourceRun")} r ON r.SourceRunId=p.SourceRunId AND r.PolicyId=p.PolicyId
                      AND CONVERT(varbinary(256),r.ScopeKey)=CONVERT(varbinary(256),p.ScopeKey)
                      AND r.Status='COMPLETE'
                    LEFT JOIN {name("PlanProjectionManifest")} m ON m.PlanId=p.PlanId
                      AND m.ProjectionVersion=1 AND m.SignatureDomain='FOCUS_DISPLAY_V1'
                      AND m.KeyId=p.KeyId
                    LEFT JOIN {name("ValidationReceipt")} v ON v.ValidationId=p.ReadbackValidationId
                      AND v.Kind='READBACK' AND v.CandidateId=p.CandidateId AND v.StageId=p.StageId
                      AND v.RequiredSkips=0 AND v.Violations=0 AND 'SNP-'+v.SnapshotSha=p.SnapshotId
                    OUTER APPLY (
                      SELECT TOP (1) s.Status,s.ReceiptPayload FROM {name("PipelineRun")} w
                      JOIN {name("PipelineStep")} s ON s.PipelineId=w.PipelineId
                      WHERE w.ScopeKey=p.ScopeKey
                        AND CONVERT(varbinary(256),w.ScopeKey)=CONVERT(varbinary(256),p.ScopeKey)
                        AND ((w.ExecutablePlanId=p.PlanId AND s.Step='project_executable') OR
                             (w.ForecastPlanId=p.PlanId AND s.Step='project_forecast'))
                        AND s.Status IN ('completed','failed','blocked')
                      ORDER BY s.FinishedAtUtc DESC,w.CreatedAtUtc DESC,w.PipelineId DESC
                    ) q
                    WHERE p.PlanId=%s AND p.ScopeKey=%s AND CONVERT(varbinary(256),p.ScopeKey)=%s""",
                (plan_id, *_exact(self.scope)),
            )
            row = cur.fetchone()
        if not row or row[0] != plan_id:
            return None
        try:
            expected = strict_loads(row[12]) if row[12] else None
        except ValueError:
            expected = None
        verified = None
        if row[17]:
            try:
                receipt = strict_loads(row[18]) if row[18] else {}
                verified = (
                    row[17] == "completed"
                    and receipt.get("plan_id") == plan_id
                    and receipt.get("verified") is True
                )
            except (TypeError, AttributeError, ValueError):
                verified = False
        return PlanBindingRow(
            *row[:6],
            _instant(row[6]),
            _instant(row[7]),
            (row[8], row[9]) if row[8] else None,
            row[10],
            row[11],
            expected,
            dict(zip(_PROJECTION_KEYS, row[19:], strict=True)),
            _instant(row[13]) if row[13] else None,
            bool(row[14]),
            row[15],
            row[16],
            verified,
        )
