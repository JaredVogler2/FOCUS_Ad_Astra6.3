"""Scope-first reads of canonical evaluations and permanent projections.

Only the detail path requests a compressed evidence body. Jobs are delivered
in grouping order so the caller can fold one SOI at a time.
"""

from base64 import b64decode
from dataclasses import dataclass
from datetime import UTC, date, datetime
from fractions import Fraction
from typing import NamedTuple

from focus.codec import canonical_bytes, strict_loads
from focus.contracts.evaluation import Evaluation, decode_loss
from focus.data.history_store import JobOutcome, TeamShift, _stamp, _text
from focus.data.payloads import decode_base64, decode_gzip, decode_payload
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore


class StoredEvaluation(NamedTuple):
    evaluation: Evaluation
    is_current: bool
    details_expired: bool


class StoredShift(NamedTuple):
    evaluation: Evaluation
    shift: TeamShift
    details_expired: bool

    @property
    def revision(self):
        return self.evaluation.revision

    @property
    def team(self):
        return self.evaluation.team

    @property
    def shift_id(self):
        return self.evaluation.shift_id


class StoredJob(NamedTuple):
    evaluation_id: str
    team: str
    shift_id: str
    production_day: date
    superintendent: str | None
    job: JobOutcome
    name: str | None


def _exact(column, value, *, ascii_only=False):
    encoding = "ascii" if ascii_only else "utf-16le"
    return f"{column}=%s AND CONVERT(varbinary(256),{column})=%s", (
        value,
        bytearray(value.encode(encoding)),
    )


def job_names(store, scope, names, now):
    if not names:
        return
    context = (
        store.transaction() if isinstance(store, SqlStore) else store.transaction("history:" + scope)
    )
    with context as tx:
        write_names(store, tx, scope, names, now)


def write_names(store, tx, scope, names, now):
    """Upsert descriptions without replaying older knowledge over current names.

    SQL may consider distinct ASCII SOIs equal under its collation. Keep the first
    exact key. A colliding key gets no label rather than another job's label.
    """
    if not names:
        return
    pairs = {}
    stamp = _stamp(now)
    for soi, name in sorted(names.items()):
        _text(soi, 40, ascii_only=True)
        _text(name, 500)
        if soi and name:
            pairs.setdefault(soi.rstrip(" ").upper(), {"soi": soi, "description": name})
    if not isinstance(store, SqlStore):
        saved = tx.setdefault("job_names", {})
        clocks = tx.setdefault("job_name_times", {})
        keys = {k.rstrip(" ").upper(): k for k in saved}
        for alias, pair in pairs.items():
            soi = pair["soi"]
            if keys.get(alias, soi) != soi:
                continue
            old = clocks.get(soi, "")
            if stamp > old or (
                stamp == old and pair["description"].encode("utf-16le") > saved[soi].encode("utf-16le")
            ):
                saved[soi] = pair["description"]
                clocks[soi] = stamp
        return
    records = list(pairs.values())
    table = store.resolve("focus.JobName")
    for offset in range(0, len(records), 1000):
        tx.execute(
            f"""DECLARE @scope nvarchar(128)=%s,@now datetime2(6)=%s;
            DECLARE @input TABLE(Soi varchar(40) PRIMARY KEY,Description nvarchar(500));
            INSERT @input SELECT soi,description FROM OPENJSON(%s)
              WITH (soi varchar(40),description nvarchar(500));
            UPDATE n SET Description=i.Description,UpdatedAtUtc=@now
            FROM {table} n WITH (UPDLOCK,HOLDLOCK) JOIN @input i ON n.Soi=i.Soi
            WHERE n.ScopeKey=@scope AND CONVERT(varbinary(256),n.ScopeKey)=CONVERT(varbinary(256),@scope)
              AND CONVERT(varbinary(40),n.Soi)=CONVERT(varbinary(40),i.Soi)
              AND (n.UpdatedAtUtc<@now OR
                   (n.UpdatedAtUtc=@now AND CONVERT(varbinary(1000),n.Description)<CONVERT(varbinary(1000),i.Description)));
            INSERT {table} (ScopeKey,Soi,Description,UpdatedAtUtc)
            SELECT @scope,i.Soi,i.Description,@now FROM @input i
            WHERE NOT EXISTS (SELECT 1 FROM {table} n WITH (UPDLOCK,HOLDLOCK)
                               WHERE n.ScopeKey=@scope AND n.Soi=i.Soi)""",
            (scope, stamp, canonical_bytes(records[offset : offset + 1000]).decode()),
        )


def _checked(scope, ident, raw, sha):
    e = decode_payload(raw, sha, Evaluation)
    if e.scope_key != scope or e.evaluation_id != ident:
        raise SqlError("ROW_EVALUATION_MISMATCH", 51810)
    return e


def _fixture_evaluation(doc, scope, ident):
    record = doc["evaluations"][ident]
    return _checked(scope, ident, canonical_bytes(record["value"]), record["sha"])


def evidence(store, scope, evaluation, limit):
    key = evaluation.evaluation_id
    sha = evaluation.evidence_sha
    if isinstance(store, SqlStore):
        src = store.resolve("focus.Evaluation")
        table = store.resolve("focus.EvaluationEvidence")
        where, args = _exact("e.ScopeKey", scope)
        with store.transaction() as cur:
            cur.execute(
                f"SELECT d.PayloadGzip FROM {src} e JOIN {table} d ON d.EvidenceSha=e.EvidenceSha "
                f"WHERE {where} AND e.EvaluationId=%s AND e.EvidenceSha=%s "
                "AND e.ContentSha=LOWER(CONVERT(char(64),HASHBYTES('SHA2_256',%s),2))",
                (*args, key, sha, bytearray(canonical_bytes(evaluation))),
            )
            row = cur.fetchone()
        if row is None:
            return None
        raw = decode_gzip(row[0], sha, max_bytes=limit)
    else:
        doc = store.get("history:" + scope)
        body = doc.get("evidence", {}).get(sha)
        if (
            not body
            or key not in doc.get("evaluations", {})
            or _fixture_evaluation(doc, scope, key) != evaluation
        ):
            return None
        raw = decode_base64(body["payload"], sha, max_bytes=limit)
    data = strict_loads(raw)
    if type(data) is not dict or canonical_bytes(data) != raw:
        raise SqlError("INVALID_EVIDENCE")
    return data


def revisions(store, scope, team, shift_id, limit, *, ascending=False):
    """History reads never join a detailed payload. Ledger rebuild streams all revisions."""
    if isinstance(store, SqlStore):
        table = store.resolve("focus.vEvaluationHistory")
        evaluations = store.resolve("focus.Evaluation")
        details = store.resolve("focus.EvaluationEvidence")
        where, args = _exact("h.ScopeKey", scope)
        for column, value in (("Team", team), ("ShiftId", shift_id)):
            if value is not None:
                condition, params = _exact("h." + column, value, ascii_only=column == "ShiftId")
                where += " AND " + condition
                args += params
        top = "" if limit is None else "TOP (%s)"
        if limit is not None:
            args = (limit, *args)
        order = "ASC" if ascending else "DESC"
        with store.transaction() as cur:
            cur.execute(
                f"""SELECT {top} h.EvaluationId,e.Payload,e.ContentSha,h.IsCurrent,
                CASE WHEN d.EvidenceSha IS NULL THEN 1 ELSE 0 END
                FROM {table} h JOIN {evaluations} e ON e.EvaluationId=h.EvaluationId
                LEFT JOIN {details} d ON d.EvidenceSha=e.EvidenceSha
                WHERE {where} AND h.Kind='GOAL'
                ORDER BY h.KnowledgeTimeUtc {order},h.Revision {order},h.EvaluationId {order}""",
                args,
            )
            for ident, raw, sha, current, expired in cur:
                yield StoredEvaluation(_checked(scope, ident, raw, sha), bool(current), bool(expired))
        return
    doc = store.get("history:" + scope)
    selected = []
    for ident, record in doc.get("evaluations", {}).items():
        e = record["value"]
        if (
            e["kind"] != "GOAL"
            or (team is not None and e["team"] != team)
            or (shift_id is not None and e["shift_id"] != shift_id)
        ):
            continue
        selected.append((e["knowledge_time_utc"], e["revision"], ident))
    for _, _, ident in sorted(selected, reverse=not ascending)[:limit]:
        e = _fixture_evaluation(doc, scope, ident)
        current = doc["evaluation_heads"][e.series_key][1] == ident
        yield StoredEvaluation(e, current, e.evidence_sha not in doc.get("evidence", {}))


@dataclass(frozen=True, slots=True)
class _Filter:
    scope: str
    start: date | None
    end: date | None
    teams: tuple[str, ...] | None = None
    superintendent: str | None = None
    business_unit: str | None = None
    shift_number: int | None = None
    shift_id: str | None = None

    def __post_init__(self):
        if self.start and self.end and self.start > self.end:
            raise SqlError("INVALID_PERIOD")
        if self.teams is not None:
            object.__setattr__(self, "teams", tuple(sorted(set(self.teams))))

    def accepts(self, row):
        day = date.fromisoformat(row["production_day"])
        return (
            row["scope_key"] == self.scope
            and (self.start is None or day >= self.start)
            and (self.end is None or day <= self.end)
            and (self.teams is None or row["team"] in self.teams)
            and (self.shift_number is None or self.shift_number == row["shift_number"])
            and (self.shift_id is None or self.shift_id == row["shift_id"])
            and (
                self.superintendent is None
                or self.superintendent == (row["superintendent"] or "UNASSIGNED")
            )
            and (self.business_unit is None or self.business_unit == row["business_unit"])
        )

    def sql(self):
        where, args = _exact("s.ScopeKey", self.scope)
        for clause, value in (
            ("s.ProductionDay>=%s", self.start),
            ("s.ProductionDay<=%s", self.end),
            ("s.ShiftNumber=%s", self.shift_number),
        ):
            if value is not None:
                where += " AND " + clause
                args += (value,)
        for col, value in (
            ("BusinessUnit", self.business_unit),
            ("ShiftId", self.shift_id),
            ("Superintendent", self.superintendent),
        ):
            if value is None:
                continue
            column = "s." + col
            if col == "Superintendent":
                column = "COALESCE(s.Superintendent,N'UNASSIGNED')"
            cond, values = _exact(column, value, ascii_only=col == "ShiftId")
            where += " AND " + cond
            args += values
        if self.teams is not None:
            where += " AND EXISTS(SELECT 1 FROM OPENJSON(%s) t WHERE t.value=s.Team AND CONVERT(varbinary(256),t.value)=CONVERT(varbinary(256),s.Team))"
            args += (canonical_bytes(self.teams).decode(),)
        return where, args


def membership(store, scope, start, end, **filters):
    f = _Filter(scope, start, end, **filters)
    if isinstance(store, SqlStore):
        table = store.resolve("focus.TeamShiftPerformance")
        where, args = f.sql()
        with store.transaction() as cur:
            cur.execute(
                f"""SELECT s.Team,s.Superintendent,s.BusinessUnit FROM {table} s WHERE {where}
                GROUP BY s.Team,s.Superintendent,s.BusinessUnit,
                  CONVERT(varbinary(256),s.Team),CONVERT(varbinary(256),s.Superintendent),
                  CONVERT(varbinary(256),s.BusinessUnit)""",
                args,
            )
            return tuple(cur)
    return tuple(
        {
            (r["team"], r["superintendent"], r["business_unit"])
            for r in store.get("history:" + scope).get("shifts", {}).values()
            if f.accepts(r)
        }
    )


def _minutes(value):
    return Fraction(value) if value is not None else None


def _instant(stamp):
    return datetime.fromisoformat(stamp).replace(tzinfo=UTC)


def _fixture_rows(doc, f):
    selected = (r for r in doc.get("shifts", {}).values() if f.accepts(r))
    for r in sorted(selected, key=lambda r: (r["production_day"], r["shift_number"], r["team"])):
        e = _fixture_evaluation(doc, f.scope, r["evaluation_id"])
        loss = r["loss_by_cause_b64"]
        shift = TeamShift(
            date.fromisoformat(r["production_day"]),
            r["shift_number"],
            _instant(r["window_start_utc"]),
            _instant(r["window_end_utc"]),
            r["business_unit"],
            r["superintendent"],
            r["superintendent_note"],
            r["plan_of_record_id"],
            r["plan_finalized_after_shift_start"],
            (),
            _minutes(r["hours_worked"]),
            _minutes(r["hours_available"]),
            decode_loss(b64decode(loss, validate=True)) if loss else None,
        )
        if (e.team, e.shift_id, e.revision, canonical_bytes(e.components)) != (
            r["team"],
            r["shift_id"],
            r["revision"],
            b64decode(r["components_b64"], validate=True),
        ):
            raise SqlError("ROW_EVALUATION_MISMATCH", 51810)
        yield StoredShift(e, shift, e.evidence_sha not in doc.get("evidence", {}))


def iter_rows(store, scope, start, end, **filters):
    """Stream in production order. Do not retain earlier decoded diagnostics."""
    f = _Filter(scope, start, end, **filters)
    if isinstance(store, SqlStore):
        yield from _sql_rows(store, f)
    else:
        yield from _fixture_rows(store.get("history:" + scope), f)


def rows(store, scope, start, end, **filters):
    return tuple(iter_rows(store, scope, start, end, **filters))


def _fixture_jobs(doc, f, outcome):
    entries = []
    for row in doc.get("shifts", {}).values():
        if f.accepts(row):
            for j in doc.get("jobs", {}).get(row["evaluation_id"], {}).values():
                if outcome is None or j["outcome"] == outcome:
                    key = (
                        j["soi"] or j["job_id"],
                        j["line_number"] if j["line_number"] is not None else -1,
                        row["team"],
                        row["shift_id"],
                        j["seq"],
                    )
                    entries.append((key, row, j))
    for _, row, j in sorted(entries, key=lambda x: x[0]):
        job = JobOutcome(
            **{k: v if k != "minutes" else _minutes(v) for k, v in j.items() if k != "seq"}
        )
        yield StoredJob(
            row["evaluation_id"],
            row["team"],
            row["shift_id"],
            date.fromisoformat(row["production_day"]),
            row["superintendent"],
            job,
            doc.get("job_names", {}).get(job.soi),
        )


def jobs(store, scope, start, end, *, outcome=None, **filters):
    f = _Filter(scope, start, end, **filters)
    if isinstance(store, SqlStore):
        yield from _sql_jobs(store, f, outcome)
    else:
        yield from _fixture_jobs(store.get("history:" + scope), f, outcome)


def _sql_rows(store, f):
    where, args = f.sql()
    table = store.resolve("focus.TeamShiftPerformance")
    evals = store.resolve("focus.Evaluation")
    head = store.resolve("focus.vCurrentEvaluation")
    with store.transaction() as cur:
        cur.execute(
            f"""SELECT s.EvaluationId,e.Payload,e.ContentSha,h.DetailsExpired,
            s.Team,s.ShiftId,s.Revision,CONVERT(char(10),s.ProductionDay,23),s.ShiftNumber,
            CONVERT(varchar(27),s.WindowStartUtc,126),CONVERT(varchar(27),s.WindowEndUtc,126),
            s.BusinessUnit,s.Superintendent,s.SuperintendentNote,s.PlanOfRecordId,
            s.PlanFinalizedAfterShiftStart,s.HoursWorkedDisplay,s.HoursAvailableDisplay,
            s.LossByCausePayload,s.ComponentsPayload
            FROM {table} s JOIN {head} h ON h.EvaluationId=s.EvaluationId AND h.ScopeKey=s.ScopeKey
            JOIN {evals} e ON e.EvaluationId=s.EvaluationId
            WHERE {where} ORDER BY s.ProductionDay,s.ShiftNumber,s.Team""",
            args,
        )
        for row in cur:
            (
                ident,
                raw,
                sha,
                expired,
                team,
                shift_id,
                revision,
                day,
                number,
                start,
                end,
                bu,
                owner,
                note,
                plan,
                late,
                worked,
                available,
                loss,
                components,
            ) = row
            e = _checked(f.scope, ident, raw, sha)
            if (e.team, e.shift_id, e.revision, canonical_bytes(e.components)) != (
                team,
                shift_id,
                revision,
                components,
            ):
                raise SqlError("ROW_EVALUATION_MISMATCH", 51810)
            shift = TeamShift(
                date.fromisoformat(day),
                number,
                _instant(start),
                _instant(end),
                bu,
                owner,
                note,
                plan,
                None if late is None else bool(late),
                (),
                _minutes(worked),
                _minutes(available),
                decode_loss(loss) if loss else None,
            )
            yield StoredShift(e, shift, bool(expired))


def _sql_jobs(store, f, outcome):
    where, args = f.sql()
    table = store.resolve("focus.TeamShiftPerformance")
    outcomes = store.resolve("focus.JobOutcome")
    names = store.resolve("focus.JobName")
    if outcome is not None:
        where += " AND j.Outcome=%s"
        args += (outcome,)
    with store.transaction() as cur:
        cur.execute(
            f"""SELECT s.EvaluationId,s.Team,s.ShiftId,CONVERT(char(10),s.ProductionDay,23),
            s.Superintendent,j.Soi,j.JobId,j.Outcome,j.Minutes,j.OutOfSequence,j.LineNumber,j.UnitId,
            j.PhaseKind,j.PhaseOrdinal,j.Origin,j.Causes,j.PriorityTier,n.Description
            FROM {table} s JOIN {outcomes} j ON j.ScopeKey=s.ScopeKey AND j.EvaluationId=s.EvaluationId
            LEFT JOIN {names} n ON n.ScopeKey=s.ScopeKey AND n.Soi=j.Soi
             AND CONVERT(varbinary(256),n.ScopeKey)=CONVERT(varbinary(256),s.ScopeKey)
             AND CONVERT(varbinary(40),n.Soi)=CONVERT(varbinary(40),j.Soi)
            WHERE {where}
            -- Even a binary text collation pads trailing spaces. Sort by the full
            -- native key bytes, including the longer fallback transport ID.
            ORDER BY CONVERT(varbinary(80),CASE WHEN DATALENGTH(j.Soi)>0 THEN j.Soi ELSE j.JobId END),
              j.LineNumber,CONVERT(varbinary(160),s.Team),s.ShiftId,j.Seq""",
            args,
        )
        for row in cur:
            ident, team, shift_id, day, owner, soi, job_id, result, minutes, oos, *rest = row
            job = JobOutcome(soi, job_id, result, _minutes(minutes), bool(oos), *rest[:-1])
            yield StoredJob(ident, team, shift_id, date.fromisoformat(day), owner, job, rest[-1])


def shift_count(store, scope, start, end, **filters):
    f = _Filter(scope, start, end, **filters)
    if isinstance(store, SqlStore):
        table = store.resolve("focus.TeamShiftPerformance")
        where, args = f.sql()
        with store.transaction() as cur:
            cur.execute(f"SELECT COUNT_BIG(*) FROM {table} s WHERE {where}", args)
            return cur.fetchone()[0]
    return sum(f.accepts(row) for row in store.get("history:" + scope).get("shifts", {}).values())


def current_keys(store, scope, as_of):
    """Current GOAL identities, including off-plan-only shifts later voided."""
    if isinstance(store, SqlStore):
        table = store.resolve("focus.vCurrentEvaluation")
        where, args = _exact("ScopeKey", scope)
        if as_of is not None:
            where += " AND CutoffUtc<=%s"
            args += (_stamp(as_of),)
        with store.transaction() as cur:
            cur.execute(f"SELECT Team,ShiftId FROM {table} WHERE {where} AND Kind='GOAL'", args)
            return tuple(sorted(cur))
    doc = store.get("history:" + scope)
    keys = []
    for _, eid in doc.get("evaluation_heads", {}).values():
        row = doc["evaluations"][eid]["value"]
        if row["kind"] == "GOAL" and (
            as_of is None or datetime.fromisoformat(row["cutoff_utc"]) <= as_of
        ):
            keys.append((row["team"], row["shift_id"]))
    return tuple(sorted(keys))
