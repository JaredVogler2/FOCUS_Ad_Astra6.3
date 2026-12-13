"""Bounded header, readiness and history reads shared by the operational panels."""

from __future__ import annotations

from collections import Counter
from heapq import nsmallest

from focus.codec import canonical_bytes
from focus.data.fixture_store import FixtureStore
from focus.data.plan_reads import PlanReads, _value
from focus.data.sql import SqlError


def _exact(text):
    return bytearray(text.encode("utf-16-le"))


def _page(rows, limit, field):
    rows = list(rows)
    return rows[:limit], [rows[limit - 1][field]] if len(rows) > limit else None


class DashboardReads:
    """All identifiers come from the catalog, bound plans or the server's scope."""

    def __init__(self, store, scope, teams):
        self.store = store
        self.scope = scope
        self.teams = teams
        self.fixture = isinstance(store, FixtureStore)

    def _table(self, table):
        return self.store.resolve("focus." + table)

    def _query(self, columns, sql, args):
        with self.store.transaction() as cur:
            cur.execute(sql, args)
            return [dict(zip(columns.split(), map(_value, row), strict=True)) for row in cur]

    def _team_filter(self, column):
        if self.teams is None:
            return "", ()
        return (
            (
                f" AND CONVERT(varbinary(256),{column}) IN (SELECT CONVERT(varbinary(256),v) "
                "FROM OPENJSON(%s) WITH (v nvarchar(128) '$'))"
            ),
            (canonical_bytes(sorted(self.teams)).decode(),),
        )

    def pipeline_runs(self, site, after, limit):
        if self.teams is not None:
            raise SqlError("ROLE_MISMATCH")
        if self.fixture:
            runs = self.store.get("pipelines:" + self.scope).get("runs", {})
            pairs = nsmallest(limit + 1, (pid for pid in runs if after is None or pid > after[0]))
            rows = [
                {
                    "pipeline_id": pid,
                    "date": r["shift_date"],
                    "number": r["shift_number"],
                    "status": r["status"],
                    "mode": r["mode"],
                    "cutoff_utc": r["cutoff"].rstrip("Z") + "Z",
                    "window_minutes_used": r.get("window_minutes_used"),
                    "within_budget": r.get("within_budget"),
                    "accepted_after_shift_start": r.get("late"),
                    "executable": r.get("steering_executable"),
                    "forecast": r.get("steering_forecast"),
                }
                for pid in pairs
                for r in (runs[pid],)
            ]
        else:
            rows = self._query(
                "pipeline_id date number status mode cutoff_utc window_minutes_used within_budget "
                "accepted_after_shift_start executable forecast",
                "SELECT TOP (%s) PipelineId, TargetShiftDate, TargetShiftNumber, Status, Mode, CutoffUtc, "
                "WindowMinutesUsed, WithinBudget, AcceptedAfterShiftStart, CostSteeringExecutable, "
                f"CostSteeringForecast FROM {self._table('PipelineRun')} WHERE ScopeKey=%s "
                "AND CONVERT(varbinary(256),ScopeKey)=%s AND PipelineId>%s ORDER BY PipelineId",
                (limit + 1, self.scope, _exact(self.scope), after[0] if after else ""),
            )
        for row in rows:
            row["target_shift"] = f"{site}:{row.pop('date')}:S{row.pop('number')}"
            row["cost_steering"] = {k: row.pop(k) for k in ("executable", "forecast")}
        return _page(rows, limit, "pipeline_id")

    def source_runs(self, after, limit):
        if self.teams is not None:
            raise SqlError("ROLE_MISMATCH")
        if self.fixture:
            rows = []
            for run_id in nsmallest(
                limit + 1,
                (v for v in self.store.display_source_ids(self.scope) if after is None or v > after[0]),
            ):
                run = next(self.store.display_rows(self.scope, run_id, "SourceRun"))
                header = self.store.source_headers(self.scope, run_id)
                receipts = Counter(d["receipt_status"] for d in header["datasets"])
                rows.append(
                    {
                        "source_run_id": run_id,
                        "mode": run["mode"],
                        "status": run["status"],
                        "cutoff_utc": run["cutoff"],
                        "capture_skew_minutes": run.get("skew_minutes"),
                        "reject_reason": run.get("reject_code"),
                        "datasets": dict(receipts),
                    }
                )
        else:
            rows = self._query(
                "source_run_id mode status cutoff_utc capture_skew_minutes reject_reason",
                "SELECT TOP (%s) SourceRunId,Mode,Status,CutoffUtc,MaxCaptureSkewMinutes,RejectReasonCode "
                f"FROM {self._table('SourceRun')} WHERE ScopeKey=%s AND CONVERT(varbinary(256),ScopeKey)=%s "
                "AND SourceRunId>%s ORDER BY SourceRunId",
                (limit + 1, self.scope, _exact(self.scope), after[0] if after else ""),
            )
            if rows:
                by_run = {r["source_run_id"]: {} for r in rows}
                items = self._query(
                    "id status n",
                    "SELECT SourceRunId,ReceiptStatus,COUNT_BIG(*) "
                    f"FROM {self._table('SourceDataset')} WHERE SourceRunId IN ("
                    + ",".join(["%s"] * len(rows))
                    + ") GROUP BY SourceRunId,ReceiptStatus",
                    tuple(by_run),
                )
                for r in items:
                    by_run[r["id"]][r["status"]] = r["n"]
                for row in rows:
                    row["datasets"] = by_run[row["source_run_id"]]
        return _page(rows, limit, "source_run_id")

    def gaps(self, run_id, filters, after, limit, *, details):
        seq = after[0] if after else 0
        if self.fixture:
            if self.store.source_headers(self.scope, run_id) is None:
                return None
            totals = Counter()
            rows = []
            for i, r in enumerate(self.store.display_rows(self.scope, run_id, "ReadinessGap"), 1):
                if any(r[k] != v for k, v in filters.items()):
                    continue
                totals[r["code"], r["effect"], r["decision_ref"]] += 1
                if i > seq and len(rows) <= limit:
                    rows.append(
                        {
                            k: r[k]
                            for k in ("code", "scope", "effect", "dataset", "decision_ref", "line")
                        }
                        | {
                            "entity_key": r["entity_key"] if details else None,
                            "detail": r["detail"] if details else None,
                            "seq": i,
                        }
                    )
            groups = [
                {"code": k[0], "effect": k[1], "decision_ref": k[2], "count": n}
                for k, n in totals.items()
            ]
        else:
            if not self._query(
                "id",
                f"SELECT SourceRunId FROM {self._table('SourceRun')} "
                "WHERE SourceRunId=%s AND ScopeKey=%s AND CONVERT(varbinary(256),ScopeKey)=%s",
                (run_id, self.scope, _exact(self.scope)),
            ):
                return None
            query = f" FROM {self._table('ReadinessGap')} WHERE SourceRunId=%s"
            args = [run_id]
            for key, column in (("scope", "Scope"), ("code", "GapCode")):
                if key in filters:
                    query += f" AND [{column}]=%s"
                    args.append(filters[key])
            groups = self._query(
                "code effect decision_ref count",
                "SELECT GapCode,Effect,DecisionRef,COUNT_BIG(*)"
                + query
                + " GROUP BY GapCode,Effect,DecisionRef",
                tuple(args),
            )
            sensitive = "EntityKey,Detail" if details else "NULL,NULL"
            rows = self._query(
                "seq code scope effect dataset decision_ref line entity_key detail",
                "SELECT TOP (%s) GapSeq,GapCode,[Scope],Effect,DatasetName,DecisionRef,LineNumber,"
                + sensitive
                + query
                + " AND GapSeq>%s ORDER BY GapSeq",
                (limit + 1, *args, seq),
            )
        groups.sort(key=lambda r: (-r["count"], r["code"], r["effect"], r["decision_ref"] or ""))
        page, marker = _page(rows, limit, "seq")
        return {
            "data": {"gaps": page, "totals_by_code": groups},
            "next_key": marker,
            "source_run_id": run_id,
        }

    def plan_header(self, binding):
        pid = binding.plan_id
        keys = {
            "algorithm_version": "AlgorithmVersion",
            "stop_reason": "StopReason",
            "solver_status": "SolverStatus",
            "global_optimality_proven": "GlobalOptimalityProven",
            "cost_steering": "CostSteering",
            "aircraft": "AircraftTotal",
            "cost_known": "CostKnownAircraft",
            "cost_unknown": "CostUnknownAircraft",
        }
        if self.fixture:
            meta = self.store.display_publication(self.scope)
            plan = meta["plans"][pid]
            head = meta["heads"].get(plan["purpose"])
            item = next((h for h in meta["history"][plan["purpose"]] if h["plan_id"] == pid), None)
            row = {
                "purpose": plan["purpose"],
                "key_id": plan["key_id"],
                "signature_domain": "FOCUS_PLAN_V1",
                "current": bool(head and head["plan_id"] == pid),
                "head_version": item["version"] if item else None,
            }
            record = next(self.store.display_rows(self.scope, binding.candidate_id, "CandidatePlan"))
            candidate = {k: record[v] for k, v in keys.items()}
            proofs = self.store.display_rows(self.scope, pid, "ValidationReceipt")
            goals = [
                g["id"]
                for g in self.store.display_rows(self.scope, pid, "FrozenGoal")
                if self.teams is None or g["team"] in self.teams
            ]
        else:
            plans = self._table("PublishedPlan")
            (row,) = self._query(
                "purpose key_id signature_domain current head_version",
                "SELECT p.Purpose,p.KeyId,p.SignatureDomain,CAST(CASE WHEN h.PlanId=p.PlanId "
                "THEN 1 ELSE 0 END AS bit),v.Version "
                f"FROM {plans} p LEFT JOIN {self._table('PlanHead')} h "
                "ON h.ScopeKey=p.ScopeKey AND h.Purpose=p.Purpose "
                f"LEFT JOIN {self._table('PlanHeadHistory')} v ON v.PlanId=p.PlanId "
                "WHERE p.PlanId=%s AND CONVERT(varbinary(256),p.ScopeKey)=%s",
                (pid, _exact(self.scope)),
            )
            (candidate,) = self._query(
                " ".join(keys),
                "SELECT "
                + ",".join(keys.values())
                + f" FROM {self._table('CandidatePlan')} WHERE CandidateId=%s",
                (binding.candidate_id,),
            )
            proofs = self._query(
                "kind policy_sha valid checks_run required_skips violations",
                "SELECT Kind,PolicySha,Valid,ChecksRun,RequiredSkips,Violations "
                f"FROM {self._table('ValidationReceipt')} WHERE CandidateId=%s "
                "AND (Kind<>'READBACK' OR ValidationId=(SELECT ReadbackValidationId "
                f"FROM {plans} WHERE PlanId=%s))",
                (binding.candidate_id, pid),
            )
            clause, args = self._team_filter("Team")
            goals = [
                r["id"]
                for r in self._query(
                    "id",
                    f"SELECT GoalId FROM {self._table('FrozenGoal')} WHERE PlanId=%s" + clause,
                    (pid, *args),
                )
            ]
        validations = dict.fromkeys(("final", "detached", "readback"))
        policy_sha = None
        for proof in proofs:
            key = proof["kind"].lower()
            if key in validations:
                validations[key] = {
                    k: proof[k] for k in ("valid", "checks_run", "required_skips", "violations")
                }
                if key == "readback":
                    policy_sha = proof["policy_sha"]
        candidate["objective_summary"] = {
            k: candidate.pop(k) for k in ("aircraft", "cost_known", "cost_unknown")
        }
        return dict(
            **row,
            plan_id=pid,
            accepted=True,
            verified=True,
            source_run_id=binding.source_run_id,
            policy_id=binding.policy_id,
            policy_sha=policy_sha,
            accepted_at=binding.accepted_at,
            snapshot_id=binding.snapshot_id,
            capability=row["purpose"],
            frozen_goal_ids=sorted(goals),
            validations=validations,
            candidate=candidate,
            manifest={"sha": binding.manifest_sha, "verified": True, "row_counts": binding.row_counts},
        )

    def plan_history(self, after, limit):
        if self.fixture:
            data = self.store.display_publication(self.scope)
            plans = (
                {
                    "plan_id": h["plan_id"],
                    "purpose": p,
                    "accepted_at": h["accepted_at"],
                    "head_version": h["version"],
                }
                for p, items in data.get("history", {}).items()
                for h in items
                if after is None or h["plan_id"] > after[0]
            )
            rows = nsmallest(limit + 1, plans, key=lambda r: r["plan_id"])
        else:
            rows = self._query(
                "plan_id purpose accepted_at head_version",
                "SELECT TOP (%s) PlanId,"
                f"Purpose,AcceptedAtUtc,Version FROM {self._table('PlanHeadHistory')} "
                "WHERE ScopeKey=%s AND CONVERT(varbinary(256),ScopeKey)=%s AND PlanId>%s "
                "ORDER BY PlanId",
                (limit + 1, self.scope, _exact(self.scope), after[0] if after else ""),
            )
        return _page(rows, limit, "plan_id")

    def delivery(self):
        # Limit initial ledger size even for long-running lines. Complete
        # confirmed changes are also available through the paged history read.
        limit = 100
        if self.fixture:
            from collections import defaultdict
            from heapq import heappush, heappushpop

            recent = defaultdict(list)
            for plan_id, observations in self.store.display_history(self.scope, "observations"):
                for obs in observations.values():
                    row = {
                        k: obs[k]
                        for k in (
                            "line",
                            "plan_id",
                            "decision",
                            "observed_at",
                            "raw_projection",
                            "delta_days",
                        )
                    }
                    row["from_version"] = obs["expected_version"]
                    heap = recent[row["line"]]
                    entry = row["observed_at"], plan_id, row
                    (heappushpop if len(heap) > limit else heappush)(heap, entry)
            changes = {
                line: [entry[-1] for entry in sorted(heap, reverse=True)]
                for line, heap in recent.items()
            }
        else:
            changes = {}
            for row in self._query(
                "line plan_id decision observed_at raw_projection delta_days from_version",
                "SELECT LineNumber,AcceptedPlanId,Decision,ObservedAtUtc,RawProjectionDate,"
                "DeltaDays,FromVersion FROM (SELECT LineNumber,AcceptedPlanId,Decision,"
                "ObservedAtUtc,RawProjectionDate,DeltaDays,FromVersion,ROW_NUMBER() OVER "
                "(PARTITION BY LineNumber ORDER BY ObservedAtUtc DESC, AcceptedPlanId DESC) rn "
                f"FROM {self._table('DeliveryCommitmentObservation')} WHERE ScopeKey=%s "
                "AND CONVERT(varbinary(256),ScopeKey)=%s) o WHERE rn<=%s ORDER BY LineNumber,rn",
                (self.scope, _exact(self.scope), limit + 1),
            ):
                changes.setdefault(row["line"], []).append(row)
        result = self._delivery_states()
        for state in result:
            ledger = changes.get(state["line"], [])
            state.update(changes=ledger[:limit], changes_truncated=len(ledger) > limit)
        return result

    def _delivery_states(self):
        if self.fixture:
            deliveries = dict(self.store.display_history(self.scope, "deliveries"))
            current = {r["plan_id"] for r in deliveries.values()}
            observations = {
                k: v for k, v in self.store.display_history(self.scope, "observations") if k in current
            }
            result = []
            for line, r in deliveries.items():
                item = observations[r["plan_id"]][line]
                result.append(
                    {
                        "line": int(line),
                        "original_date": r["original"],
                        "current_date": item["current"],
                        "pending_date": item["pending"],
                        "confirmation_count": item["confirmations"],
                        "last_decision": item["decision"],
                        "raw_projection": item["raw_projection"],
                        "risk": item["risk"],
                        "safety_alert": item["alert"],
                    }
                )
            return sorted(result, key=lambda r: r["line"])
        return self._query(
            "line original_date current_date pending_date confirmation_count last_decision "
            "raw_projection risk safety_alert",
            "SELECT LineNumber,OriginalDate,CurrentDate,PendingDate,ConfirmationCount,"
            "LastDecision,LastRawProjectionDate,LastRisk,LastSafetyAlert "
            f"FROM {self._table('vDeliveryCommitmentState')} WHERE ScopeKey=%s "
            "AND CONVERT(varbinary(256),ScopeKey)=%s ORDER BY LineNumber",
            (self.scope, _exact(self.scope)),
        )

    def reviews(self, binding):
        if self.fixture:
            scope_reviews = self.store.get("ie-reviews:" + self.scope).get("reviews", {})
            rows = list(scope_reviews.values())
            if self.teams is not None:
                if not binding or not rows:
                    return []
                with SupportReads(self.store, self.scope, binding, self.teams) as scoped:
                    allowed = {
                        r["JobId"]
                        for r in scoped.stream(
                            "SnapshotJob", "JobId", JobId=[r["job_id"] for r in rows]
                        )
                    }
                rows = [r for r in rows if r["job_id"] in allowed]
            return sorted(
                sorted(rows, key=lambda r: r["review_id"]),
                key=lambda r: r["requested_at"],
                reverse=True,
            )
        clause, args = "", ()
        if self.teams is not None:
            if not binding:
                return []
            teams, params = self._team_filter("j.Team")
            clause = (
                f" AND EXISTS (SELECT 1 FROM {self._table('SnapshotJob')} j "
                "WHERE j.JobId=r.JobId AND j.SnapshotId=%s" + teams + ")"
            )
            args = (binding.snapshot_id, *params)
        return self._query(
            "review_id job_id standard_revision kind requested_at affects_issued_goals",
            "SELECT r.IEReviewId,r.JobId,r.StandardRevision,r.ProposalKind,r.RequestedAtUtc,r.AffectsIssuedGoals "
            f"FROM {self._table('IEReview')} r WHERE r.ScopeKey=%s "
            "AND CONVERT(varbinary(256),r.ScopeKey)=%s"
            + clause
            + " ORDER BY r.RequestedAtUtc DESC,r.IEReviewId",
            (self.scope, _exact(self.scope), *args),
        )

    def scenarios(self, requester, identifier, *, allow_all):
        if self.fixture:
            return []
        query = (
            "SELECT s.ScenarioId,s.Status,s.CreatedAtUtc,s.BaselineCandidateId,s.ScenarioCandidateId "
            f"FROM {self._table('Scenario')} s JOIN {self._table('Snapshot')} b ON b.SnapshotId=s.BaseSnapshotId "
            f"JOIN {self._table('SourceRun')} r ON b.SourceRunId=r.SourceRunId "
            "WHERE r.ScopeKey=%s AND CONVERT(varbinary(256),r.ScopeKey)=%s"
        )
        args = [self.scope, _exact(self.scope)]
        if not allow_all:
            query += " AND CONVERT(varbinary(256),s.RequestedBy)=%s"
            args.append(_exact(requester))
        if identifier:
            query += " AND s.ScenarioId=%s"
            args.append(identifier)
        return self._query(
            "scenario_id status created_at baseline_candidate_id scenario_candidate_id",
            query + " ORDER BY s.CreatedAtUtc DESC,s.ScenarioId",
            tuple(args),
        )

    def explanation(self, identifier):
        if self.fixture or self.teams is not None:
            return None
        rows = self._query(
            "plan_id provider request_sha prompt_sha response_sha validated fallback_used",
            "SELECT e.PlanId,e.Provider,e.RequestSha,e.PromptSha,e.ResponseSha,e.Validated,e.FallbackUsed "
            f"FROM {self._table('Explanation')} e JOIN {self._table('PublishedPlan')} p ON p.PlanId=e.PlanId "
            "WHERE e.ExplanationId=%s AND CONVERT(varbinary(256),p.ScopeKey)=%s",
            (identifier, _exact(self.scope)),
        )
        return rows[0] if rows else None

    def twin(self, binding, params):
        if self.fixture:
            return None
        target = self._table("TwinBuild")
        builds = self._query(
            "twin_key ok built_at",
            f"SELECT TOP (1) TwinKey,Ok,BuiltAtUtc FROM {target} WHERE SourceRunId=%s "
            "AND ExecutablePlanId=%s ORDER BY BuiltAtUtc DESC,TwinKey",
            (binding.source_run_id, binding.plan_id),
        )
        if not builds:
            return None
        build = builds[0]
        if not build["ok"]:
            return {
                "twin_key": build["twin_key"],
                "built_at": build["built_at"],
                "reconciliation": {"ok": False, "checks": None},
            }
        clause, arr = self._team_filter("Team")
        args = [build["twin_key"], *arr]
        for name, col in (
            ("line", "LineNumber"),
            ("shift", "ShiftNumber"),
            ("date", "ShiftDate"),
            ("team", "Team"),
        ):
            if name in params:
                clause += f" AND {col}=%s"
                args.append(params[name])
        cells = self._query(
            "team shift_id line layer person_minutes duty_minutes jobs",
            "SELECT Team,ShiftId,LineNumber,Layer,PersonMinutesDisplay,DutyMinutes,Jobs "
            f"FROM {self._table('TwinCell')} WHERE TwinKey=%s"
            + clause
            + " ORDER BY ShiftDate,ShiftNumber,LineNumber,Team,Layer",
            tuple(args),
        )
        return {
            "twin_key": build["twin_key"],
            "built_at": build["built_at"],
            "reconciliation": {"ok": True, "checks": None},
            "cells": cells,
        }

    def _revision_page(self, key, limit):
        if key is False:
            return []
        series, revision = key or ("", 0)
        if self.fixture:

            def rows():
                for _, record in self.store.display_history(self.scope, "evaluations"):
                    r = record["value"]
                    if (
                        r["kind"] != "GOAL"
                        or self.teams is not None
                        and r["team"] not in self.teams
                        or (r["series_key"], r["revision"]) <= (series, revision)
                    ):
                        continue
                    yield {
                        k: r.get(k)
                        for k in (
                            "series_key",
                            "revision",
                            "team",
                            "shift_id",
                            "status",
                            "score",
                            "grade",
                            "knowledge_time_utc",
                            "evaluation_id",
                            "supersedes",
                            "status_reasons",
                        )
                    } | {"current": record["current"]}

            return nsmallest(limit + 1, rows(), key=lambda r: (r["series_key"], r["revision"]))
        clause, teams = self._team_filter("Team")
        rows = self._query(
            "series_key revision team shift_id status score grade knowledge_time_utc "
            "evaluation_id supersedes status_reasons current",
            "SELECT TOP (%s) SeriesKey,Revision,Team,ShiftId,Status,Score,Grade,KnowledgeTimeUtc,"
            "EvaluationId,SupersedesEvaluationId,StatusReasons,CAST(CASE WHEN Revision="
            "MAX(Revision) OVER (PARTITION BY SeriesKey) THEN 1 ELSE 0 END AS bit) "
            f"FROM {self._table('Evaluation')} WHERE ScopeKey=%s "
            "AND CONVERT(varbinary(256),ScopeKey)=%s AND Kind='GOAL'"
            + clause
            + " AND (SeriesKey>%s OR (SeriesKey=%s AND Revision>%s)) ORDER BY SeriesKey,Revision",
            (limit + 1, self.scope, _exact(self.scope), *teams, series, series, revision),
        )
        for row in rows:
            row["status_reasons"] = (
                (row["status_reasons"] or "").split(",") if row["status_reasons"] else []
            )
        return rows

    def history_summary(self, after, limit):
        # Page four independent keysets together. A completed stream sits out the
        # remaining pages. Correction totals refer to the whole authorized scope.
        p_key, series_key, change_key, rev_key = after if after else (None, None, None, None)
        plans, next_plan = (
            ([], None) if p_key is False else self.plan_history([p_key] if p_key else None, limit)
        )
        if self.fixture:

            def current():
                for _, record in self.store.display_history(self.scope, "evaluations"):
                    r = record["value"]
                    if (
                        record["current"]
                        and r["kind"] == "GOAL"
                        and (self.teams is None or r["team"] in self.teams)
                    ):
                        yield {"series": r["series_key"], "revisions": r["revision"]}

            corrections = sum(row["revisions"] - 1 for row in current())
            rows = (
                []
                if series_key is False
                else nsmallest(
                    limit + 1,
                    (r for r in current() if not series_key or r["series"] > series_key),
                    key=lambda r: r["series"],
                )
            )

            def confirmed():
                for pid, group in self.store.display_history(self.scope, "observations"):
                    for r in group.values():
                        if r["decision"] == "CONFIRMED" and (
                            not change_key or (pid, int(r["line"])) > tuple(change_key)
                        ):
                            yield {k: r[k] for k in ("line", "plan_id", "decision", "observed_at")}

            changes = (
                []
                if change_key is False
                else nsmallest(limit + 1, confirmed(), key=lambda r: (r["plan_id"], r["line"]))
            )
        else:
            clause, args = self._team_filter("Team")
            where = (
                f" FROM {self._table('Evaluation')} WHERE ScopeKey=%s "
                "AND CONVERT(varbinary(256),ScopeKey)=%s AND Kind='GOAL'" + clause
            )
            base = (self.scope, _exact(self.scope))
            corrections = self._query(
                "count", "SELECT COUNT_BIG(*)" + where + " AND Revision>1", (*base, *args)
            )[0]["count"]
            rows = (
                []
                if series_key is False
                else self._query(
                    "series revisions",
                    "SELECT TOP (%s) SeriesKey,COUNT_BIG(*)"
                    + where
                    + " AND SeriesKey>%s GROUP BY SeriesKey ORDER BY SeriesKey",
                    (limit + 1, *base, *args, series_key or ""),
                )
            )
            plan, line = change_key or ("", 0)
            changes = (
                []
                if change_key is False
                else self._query(
                    "line plan_id decision observed_at",
                    "SELECT TOP (%s) LineNumber,AcceptedPlanId,Decision,ObservedAtUtc "
                    f"FROM {self._table('DeliveryCommitmentObservation')} WHERE ScopeKey=%s "
                    "AND CONVERT(varbinary(256),ScopeKey)=%s AND Decision='CONFIRMED' "
                    "AND (AcceptedPlanId>%s OR (AcceptedPlanId=%s AND LineNumber>%s)) "
                    "ORDER BY AcceptedPlanId,LineNumber",
                    (limit + 1, *base, plan, plan, line),
                )
            )
        series, next_series = _page(rows, limit, "series")
        revisions = self._revision_page(rev_key, limit)
        marker = [
            next_plan[0] if next_plan else False,
            next_series[0] if next_series else False,
            [changes[limit - 1]["plan_id"], changes[limit - 1]["line"]]
            if len(changes) > limit
            else False,
            [revisions[limit - 1]["series_key"], revisions[limit - 1]["revision"]]
            if len(revisions) > limit
            else False,
        ]
        return {
            "data": {
                "plans": plans,
                "evaluation_series": series,
                "revisions": revisions[:limit],
                "corrections": corrections,
                "delivery_changes": changes[:limit],
            },
            "next_key": marker if any(marker) else None,
            "status": "ready" if plans or series or changes or revisions else "empty",
        }


class SupportReads(PlanReads):
    def stream(self, table, fields, **filters):
        yield from self._iter(table, fields, **filters)

    def page(self, table, fields, key, after, limit, **filters):
        conditions = self._conditions(table, filters)
        if any(isinstance(v, frozenset) and not v for v in conditions.values()):
            return [], None
        if self.fixture:
            rows = nsmallest(
                limit + 1,
                (r for r in self.stream(table, fields, **filters) if not after or r[key] > after[0]),
                key=lambda r: r[key],
            )
        else:
            columns = fields.split()
            if key not in columns:
                raise ValueError("MISSING_ORDER_COLUMN")
            selection, where, args = self._query(table, columns, conditions)
            if after:
                where += f" AND [{key}]>%s"
                args += tuple(after)
            rows = list(
                self._select(
                    columns, f"SELECT TOP (%s) {selection} {where} ORDER BY [{key}]", (limit + 1, *args)
                )
            )
        return _page(rows, limit, key)

    def line_numbers(self):
        if self.fixture:
            return sorted({r["LineNumber"] for r in self.stream("SnapshotJob", "LineNumber")})
        conditions = self._conditions("SnapshotJob", {})
        if any(isinstance(v, frozenset) and not v for v in conditions.values()):
            return []
        selection, where, args = self._query("SnapshotJob", ["LineNumber"], conditions)
        self.cursor.execute(f"SELECT DISTINCT {selection} {where} ORDER BY [LineNumber]", args)
        return [r[0] for r in self.cursor]

    def shortage_counts(self, line):
        if self.fixture:
            return Counter(
                r["ShortageStatus"]
                for r in self.stream("SnapshotPartShortage", "ShortageStatus", LineNumber=line)
            )
        selection, where, args = self._query(
            "SnapshotPartShortage",
            ["ShortageStatus"],
            self._conditions("SnapshotPartShortage", {"LineNumber": line}),
        )
        self.cursor.execute(f"SELECT {selection},COUNT_BIG(*) {where} GROUP BY ShortageStatus", args)
        return dict(self.cursor)

    def unscheduled_counts(self):
        if self.fixture:
            return Counter(
                r["ReasonCode"] or r["Disposition"]
                for r in self.stream("PlanJobDisposition", "Disposition ReasonCode")
                if r["Disposition"] in ("BLOCKED", "DEFERRED")
            )
        conditions = self._conditions("PlanJobDisposition", {"Disposition": ["BLOCKED", "DEFERRED"]})
        if any(isinstance(v, frozenset) and not v for v in conditions.values()):
            return {}
        _, where, args = self._query("PlanJobDisposition", ["ReasonCode"], conditions)
        self.cursor.execute(
            "SELECT COALESCE(ReasonCode,Disposition),COUNT_BIG(*) "
            + where
            + " GROUP BY COALESCE(ReasonCode,Disposition)",
            args,
        )
        return dict(self.cursor)
