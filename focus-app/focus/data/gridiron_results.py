"""Atomic weekly ratings on the existing worker grants.

Promotion to head is a separate lifecycle procedure. A committed pending run
can be recovered by exact week/revision without ever promoting a partial set.
Own-player data lives only in the four player-retention projections.
"""

import re
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from fractions import Fraction
from hashlib import sha256

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.gridiron_fixture import _Scoped, pack, season_from_state, unpack, week_from_state
from focus.data.gridiron_setup import GridironIdempotencyConflict, GridironVersionConflict, map_error
from focus.data.sql import SqlError, bulk_insert
from focus.data.sql_store import SqlStore
from focus.performance import score as canonical
from focus.timebase import as_utc

_TABLES = (
    "RatingRun",
    "FeedReceipt",
    "FranchiseRating",
    "FranchiseAttribute",
    "PlayerRating",
    "PlayerAttribute",
    "PlayerPositionFit",
    "MeasureReceipt",
)
_TEAM_SOURCES = {
    "PLAN_ADHERENCE": "gridiron.vCanonicalTeamShift",
    "OUTPUT_ATTAINMENT": "gridiron.vCanonicalTeamShift",
    "SEQUENCE_DISCIPLINE": "gridiron.vCanonicalTeamShift",
    "FIRST_PASS_QUALITY": "gridiron.vCanonicalDefectOrigin+vCanonicalJobOutcome",
    "GATE_RECOVERY": "gridiron.vCanonicalGoalUnit+vCanonicalJobOutcome",
}
_PLAYER_SOURCES = {
    code: "gridiron.vCanonicalCrewMembership+vCanonicalJobOutcome"
    for code in ("PLAN_ADHERENCE", "SEQUENCE_DISCIPLINE", "GATE_RECOVERY")
}
_REF = re.compile(r"(?:(?:EVL|DEF|UNIT)-[0-9a-f]{64}|EVL-[0-9a-f]{64}#[0-9]+)")


def _require(ok, code="GRIDIRON_RATING_RUN_INVALID"):
    if not ok:
        raise SqlError(code)


def _display(value, places=6):
    return None if value is None else canonical.round_half_up(value, places)


@dataclass(frozen=True, slots=True)
class FranchiseResult:
    """Retained evidence for team cards and prior ratings, never a complete rating run."""

    id: str
    week_id: str
    revision: int
    outcome: str
    franchises: tuple
    proofs: tuple
    measures: tuple
    inputs_sha: str


@dataclass(frozen=True, slots=True)
class _Week:
    scope: str
    id: str
    season_id: str
    number: int
    league_id: str
    mode: str
    policy_id: str
    policy_status: str
    cutoff: datetime
    state: str
    version: int
    current: str | None
    closed: bool

    def payload(self, **fields):
        return canonical_bytes(
            dict(
                authority="GAME_ONLY",
                official_employment_grade=False,
                league_mode=self.mode,
                policy_status=self.policy_status,
                **fields,
            )
        )


def _project(result, week, algorithm, now, meta, digest):
    """Build every projection once from exact typed values. Displays are write-only."""
    run = result.id
    revision = result.revision
    _require(type(revision) is int and revision > 0 and week.id == result.week_id)
    _require(run == "GRR-" + sha256(f"{week.id}|{revision}|{result.inputs_sha}".encode()).hexdigest())
    _require(result.inputs_sha == content_sha256(sorted(f.source_digest_sha for f in result.feeds)))
    _require((revision == 1) == (result.supersedes is None))
    rows = {name: [] for name in _TABLES}
    rows["RatingRun"].append(
        {
            "RatingRunId": run,
            "WeekId": week.id,
            "Revision": revision,
            "SupersedesRatingRunId": result.supersedes,
            "GridironPolicyId": week.policy_id,
            "Outcome": result.outcome,
            "AlgorithmVersion": algorithm,
            "EvidenceCutoffUtc": week.cutoff,
            "InputsSha": result.inputs_sha,
            "OutputsSha": digest,
            "ReasonCode": result.reason,
            "CreatedAtUtc": now,
        }
    )
    codes = {f.code for f in result.feeds}
    _require(len(codes) == len(result.feeds))
    if week.mode != "FIXTURE":
        _require(
            not ({"CREW_MEMBERSHIP", "TEAM_MEMBERSHIP"} & codes) and not result.players,
            "PLAYER_CARDS_DISABLED",
        )
    for f in result.feeds:
        _require(f.week_id == week.id and f.revision == revision)
        rows["FeedReceipt"].append(
            {
                "FeedReceiptId": f.id,
                "WeekId": week.id,
                "RatingRevision": revision,
                "FeedCode": str(f.code),
                "CoverageStatus": str(f.status),
                "CoveredThroughUtc": f.covered_through_utc,
                "RowsRead": f.rows_read,
                "SourceDigestSha": f.source_digest_sha,
                "FocusRefsSha": f.focus_refs_sha,
                "IssueCode": f.issue,
                "CapturedAtUtc": now,
            }
        )
    if result.outcome == "REJECTED":
        _require(
            result.reason
            and not any(
                (result.franchises, result.players, result.proofs, result.fits, result.measures)
            )
        )
        return rows
    _require(result.outcome == "FROZEN" and result.franchises)
    _require({"TEAM_SHIFT_PERFORMANCE", "GOAL_UNITS", "DEFECT_EVIDENCE", "JOB_OUTCOME"} <= codes)
    if result.players:
        _require({"TEAM_MEMBERSHIP", "CREW_MEMBERSHIP"} <= codes)

    proofs = {p.franchise_id: p for p in result.proofs}
    teams = {t.franchise_id for t in result.franchises}
    _require(
        teams == proofs.keys() == meta.keys()
        and len(teams) == len(result.proofs) == len(result.franchises)
    )
    people = {p.player_id: p for p in result.players}
    _require(len(people) == len(result.players) and teams.isdisjoint(people))
    # The full result digest remains immutable after a lawful erase. Bind the
    # permanent projections separately, with no private rows or player ids.
    retained = replace(
        result, players=(), fits=(), measures=tuple(m for m in result.measures if m.subject_id in teams)
    )
    retained_sha = content_sha256((week.policy_id, algorithm, retained, meta, digest))
    attrs = {}
    fits = defaultdict(list)
    measures = defaultdict(dict)
    for m in result.measures:
        _require(m.subject_id in teams or m.subject_id in people)
        _require(m.code not in measures[m.subject_id])
        # These are the only permanent references produced by this engine.
        # A pseudonymous player id is still disallowed in an evidence list.
        _require(all(_REF.fullmatch(ref) for ref in m.refs), "GRIDIRON_MEASURE_REF_INVALID")
        measures[m.subject_id][m.code] = m
    for t in result.franchises:
        fid = t.franchise_id
        policy_sha, evaluation_sha, expected = meta[fid]
        proof = proofs[fid]
        _require(proof.sha == t.reconciliation_sha)
        _require(
            {c["id"] for c in proof.checks} == {"R1", "R2", "R3", "R4", "R5", "R6"}
            and len(proof.checks) == 6
            and (not proof.failures or t.status == "UNKNOWN")
        )
        _require(len(t.attributes) == 8 and measures[fid].keys() == _TEAM_SOURCES.keys())
        planned = measures[fid]["PLAN_ADHERENCE"]
        _require(
            evaluation_sha == content_sha256(sorted(planned.refs))
            and (expected is None or expected == planned.denominator),
            "GRIDIRON_RATING_BINDING_MISMATCH",
        )
        rows["FranchiseRating"].append(
            {
                "RatingRunId": run,
                "FranchiseId": fid,
                "Status": str(t.status),
                "OverallRating": t.overall,
                "OffenseRating": t.offense,
                "DefenseRating": t.defense,
                "CanonicalStatus": t.canonical_status,
                "CanonicalPolicySha": policy_sha,
                "EvaluationSetSha": evaluation_sha,
                "ExpectedMinutesDisplay": _display(expected),
                "ReasonCodes": ",".join(t.reasons) or None,
                "ReconciliationSha": proof.sha,
                "Payload": week.payload(
                    rating=t, proof=proof, meta=meta[fid], retained_sha=retained_sha
                ),
            }
        )
        for a in t.attributes:
            attrs[fid, a.measure] = a
            rows["FranchiseAttribute"].append(
                {
                    "RatingRunId": run,
                    "FranchiseId": fid,
                    "AttributeCode": str(a.code),
                    "MeasureCode": str(a.measure),
                    "Status": str(a.status),
                    "Weight": _display(a.weight, 5),
                    "RawValueDisplay": _display(a.raw),
                    "SampleDisplay": _display(a.sample),
                    "SampleUnit": measures[fid][a.measure].unit if a.measure in measures[fid] else None,
                    "PriorRating": a.prior,
                    "Rating": a.rating,
                    "ReasonCode": a.reason,
                }
            )
    for fit in result.fits:
        _require(fit.player_id in people and people[fit.player_id].status == "READY")
        fits[fit.player_id].append(fit)
        rows["PlayerPositionFit"].append(
            {
                "RatingRunId": run,
                "PlayerId": fit.player_id,
                "PositionCode": fit.position,
                "FitRating": fit.fit,
            }
        )
    for pid, p in people.items():
        _require(p.franchise_id in teams)
        if p.status == "EXCLUDED":
            _require(
                not measures[pid] and not p.attributes and p.reasons == ("TEAM_MEMBERSHIP_UNVERIFIED",)
            )
        else:
            _require(len(p.attributes) == 8 and measures[pid].keys() == _PLAYER_SOURCES.keys())
        rows["PlayerRating"].append(
            {
                "RatingRunId": run,
                "PlayerId": pid,
                "FranchiseId": p.franchise_id,
                "Status": str(p.status),
                "OverallRating": p.overall,
                "EligibleShifts": p.eligible_shifts,
                "SampleMinutesDisplay": _display(p.sample),
                "ReasonCode": p.reasons[0] if p.reasons else None,
                "EvidenceSha": content_sha256(tuple(measures[pid].values())) if measures[pid] else None,
            }
        )
        for a in p.attributes:
            attrs[pid, a.measure] = a
            rows["PlayerAttribute"].append(
                {
                    "RatingRunId": run,
                    "PlayerId": pid,
                    "AttributeCode": str(a.code),
                    "Status": str(a.status),
                    "RawValueDisplay": _display(a.raw),
                    "SampleDisplay": _display(a.sample),
                    "Rating": a.rating,
                    "ReasonCode": a.reason,
                }
            )
    for m in result.measures:
        key = m.subject_id
        personal = key in people
        sources = _PLAYER_SOURCES if personal else _TEAM_SOURCES
        _require((key, m.code) in attrs)
        attr = attrs[key, m.code]
        # Keep a single copy of exact player attributes and fits, erased with
        # this person's measures. Never copy them into a permanent team payload.
        extra = (
            {"player": people[key], "fits": fits[key]}
            if personal and m.code == "PLAN_ADHERENCE"
            else {}
        )
        rows["MeasureReceipt"].append(
            {
                "RatingRunId": run,
                "SubjectKind": "PLAYER" if personal else "FRANCHISE",
                "SubjectId": key,
                "MeasureCode": str(m.code),
                "AttributeCode": str(attr.code),
                "Status": str(attr.status),
                "NumeratorDisplay": _display(m.numerator),
                "DenominatorDisplay": _display(m.denominator),
                "NumeratorLabel": m.numerator_label,
                "DenominatorLabel": m.denominator_label,
                "Unit": m.unit,
                "SourceObject": sources[m.code],
                "SourceRows": len(m.refs),
                "SourceDigestSha": m.source_digest_sha,
                "ExactPayload": week.payload(measure=m, **extra),
            }
        )
    return rows


def _recover(rows, decode, *, franchises_only=False):
    """Only use canonical payloads and lossless SQL fields as inputs, never displays."""
    (h,) = rows["RatingRun"]
    feeds = [
        {
            "id": f["FeedReceiptId"],
            "week_id": f["WeekId"],
            "revision": f["RatingRevision"],
            "code": f["FeedCode"],
            "status": f["CoverageStatus"],
            "covered_through_utc": f["CoveredThroughUtc"],
            "rows_read": f["RowsRead"],
            "source_digest_sha": f["SourceDigestSha"],
            "focus_refs_sha": f["FocusRefsSha"],
            "issue": f["IssueCode"],
        }
        for f in sorted(rows["FeedReceipt"], key=lambda r: r["FeedCode"])
    ]
    franchises, proofs, meta = [], [], {}
    for row in sorted(rows["FranchiseRating"], key=lambda r: r["FranchiseId"]):
        body = strict_loads(row["Payload"])
        franchises.append(body["rating"])
        proofs.append(body["proof"])
        policy, evaluations, expected = body["meta"]
        if expected is not None:
            expected = Fraction(expected["num"], expected["den"])
        meta[row["FranchiseId"]] = (policy, evaluations, expected)
    measures, people, fits = [], {}, {}
    for row in sorted(rows["MeasureReceipt"], key=lambda r: (r["SubjectId"], r["MeasureCode"])):
        body = strict_loads(row["ExactPayload"])
        measures.append(body["measure"])
        if "player" in body:
            people[row["SubjectId"]] = body["player"]
            fits[row["SubjectId"]] = body["fits"]
    players, positions = [], []
    for row in sorted(rows["PlayerRating"], key=lambda r: (r["FranchiseId"], r["PlayerId"])):
        pid = row["PlayerId"]
        if row["Status"] == "EXCLUDED":
            players.append(
                {
                    "player_id": pid,
                    "franchise_id": row["FranchiseId"],
                    "status": row["Status"],
                    "overall": None,
                    "attributes": (),
                    "reasons": (row["ReasonCode"],),
                    "eligible_shifts": None,
                    "sample": None,
                }
            )
        else:
            players.append(people[pid])
            positions.extend(fits[pid])
    raw = canonical_bytes(
        {
            "id": h["RatingRunId"],
            "week_id": h["WeekId"],
            "revision": h["Revision"],
            "inputs_sha": h["InputsSha"],
            "outcome": h["Outcome"],
            "franchises": franchises,
            "players": players,
            "fits": positions,
            "feeds": feeds,
            "measures": measures,
            "proofs": proofs,
            "reason": h["ReasonCode"],
            "supersedes": h["SupersedesRatingRunId"],
        }
    )
    if not franchises_only:
        _require(sha256(raw).hexdigest() == h["OutputsSha"], "GRIDIRON_RATING_READBACK_FAILED")
    return decode(raw), meta


def _compare(actual, expected):
    for table in _TABLES:
        # Check multiplicity and every physical value, including display-only columns.
        def counts(batch):
            return Counter(tuple(sorted(row.items())) for row in batch)

        _require(counts(actual[table]) == counts(expected[table]), "GRIDIRON_RATING_READBACK_FAILED")


def _new_revision(week, result, expected_version, prior):
    if expected_version is not None and (
        type(expected_version) is not int or expected_version != week.version
    ):
        raise GridironVersionConflict("GRIDIRON_VERSION_CONFLICT", 52020)
    if week.closed:
        raise SqlError("GRIDIRON_SEASON_CLOSED")
    if week.current is None:
        _require(
            week.state == "OPEN" and result.revision == 1 and result.supersedes is None,
            "GRIDIRON_ILLEGAL_TRANSITION",
        )
    else:
        _require(
            week.state in ("RATING_FROZEN", "SIMULATED", "CLOSED")
            and week.current == result.supersedes
            and prior is not None
            and prior["RatingRunId"] == week.current
            and prior["WeekId"] == week.id
            and prior["Outcome"] == "FROZEN"
            and prior["Revision"] + 1 == result.revision,
            "GRIDIRON_REVISION_INVALID",
        )
        _require(result.reason, "GRIDIRON_REVISION_REASON_REQUIRED")


class _Results:
    def rating_run(self, scope, week_id, revision):
        with self._transaction(scope) as cur:
            stored = self._read(cur, self._week(cur, week_id), revision)
            return stored[0] if stored else None

    def franchise_result(self, scope, week_id, revision):
        """Verify only the retained set. Never query a player table or personal receipt."""
        with self._transaction(scope) as cur:
            week = self._week(cur, week_id)
            stored = self._read(cur, week, revision, franchises_only=True)
            if not stored:
                return None
            result = stored[0]
            return FranchiseResult(
                result.id,
                week.id,
                revision,
                result.outcome,
                result.franchises,
                result.proofs,
                result.measures,
                result.inputs_sha,
            )

    def write_rating_run(
        self,
        scope,
        result,
        *,
        policy_id,
        algorithm_version,
        cutoff_utc,
        now,
        franchise_meta,
        expected_version=None,
    ):
        """Insert and read back one immutable set, or verify an identical prior commit."""
        with self._transaction(scope, write=True) as cur:
            week = self._week(cur, result.week_id, lock=True)
            _require(
                policy_id == week.policy_id and as_utc(cutoff_utc) == week.cutoff,
                "GRIDIRON_RATING_BINDING_MISMATCH",
            )
            _require(as_utc(now) >= week.cutoff, "GRIDIRON_EVIDENCE_CUTOFF_NOT_REACHED")
            meta = franchise_meta if result.outcome == "FROZEN" else {}
            raw = self.encode(result)
            prior = self._read(cur, week, result.revision)
            if prior is not None:
                saved, stored_meta, header = prior
                if (
                    self.encode(saved) != raw
                    or stored_meta != meta
                    or header["AlgorithmVersion"] != algorithm_version
                ):
                    raise GridironIdempotencyConflict("GRIDIRON_IDEMPOTENCY_CONFLICT", 52010)
                return False
            previous = self._prior(cur, week) if week.current else None
            _new_revision(week, result, expected_version, previous)
            self._subjects(cur, week, result)
            rows = _project(result, week, algorithm_version, as_utc(now), meta, sha256(raw).hexdigest())
            self._insert(cur, rows)
            readback = self._read(cur, week, result.revision)
            _require(
                readback is not None
                and self.encode(readback[0]) == raw
                and readback[1] == meta
                and readback[2]["AlgorithmVersion"] == algorithm_version
                and readback[2]["CreatedAtUtc"] == now,
                "GRIDIRON_RATING_READBACK_FAILED",
            )
            return True


class SqlResults(_Results):
    """Verified worker read/write repository. Inject the domain codec at the host boundary."""

    def __init__(self, scope: str, store: SqlStore, *, encode, decode):
        self.scope = scope
        self.store = store
        self.encode = encode
        self.decode = decode

    @contextmanager
    def _transaction(self, scope, *, write=False):
        _require(scope and scope == self.scope, "SCOPE_MISMATCH")
        try:
            with self.store.transaction() as cur:
                yield cur
        except SqlError as exc:
            typed = map_error(exc)
            if typed is exc:
                raise
            raise typed from None

    def _week(self, cur, week_id, *, lock=False):
        # Use the procedure's lock order. No UPDATE permission on Week is needed.
        if lock:
            cur.execute(
                """
                DECLARE @rc int;
                EXEC @rc=sp_getapplock @Resource=%s,@LockMode='Exclusive',
                    @LockOwner='Transaction',@LockTimeout=10000;
                IF @rc < 0 THROW 52006, 'GRIDIRON_LOCK_UNAVAILABLE', 1;
            """,
                ("GRIDIRON_WEEK:" + week_id,),
            )
        resolve = self.store.resolve
        cur.execute(
            f"""
            SELECT l.ScopeKey,w.WeekId,w.SeasonId,w.WeekNumber,l.LeagueId,l.Mode,
                   s.GridironPolicyId,p.Status,w.EvidenceCutoffUtc,w.State,w.Version,
                   w.CurrentRatingRunId, s.ClosedAtUtc
            FROM {resolve("gridiron.Week")} w WITH (HOLDLOCK)
            JOIN {resolve("gridiron.Season")} s ON s.SeasonId=w.SeasonId
            JOIN {resolve("gridiron.League")} l ON l.LeagueId=s.LeagueId
            JOIN {resolve("gridiron.Policy")} p ON p.GridironPolicyId=s.GridironPolicyId
            WHERE w.WeekId=%s AND l.ScopeKey=%s AND CONVERT(varbinary(256),l.ScopeKey)=%s
        """,
            (week_id, self.scope, bytearray(self.scope.encode("utf-16le"))),
        )
        row = cur.fetchone()
        if not row or row[:2] != (self.scope, week_id):
            raise SqlError("GRIDIRON_WEEK_UNKNOWN", 52019)
        return _Week(*row[:8], row[8].replace(tzinfo=UTC), *row[9:12], row[12] is not None)

    def open_week(self, scope, week_id, *, now, actor_subject_hash, request_id, expected_version=1):
        """Advance only a started week through the audited lifecycle procedure."""
        with self._transaction(scope) as cur:
            week = self._week(cur, week_id, lock=True)
            if week.state == "OPEN":
                return week.version
            procedure = self.store.resolve("gridiron.usp_AdvanceWeek")
            cur.execute(
                f"""
                DECLARE @v bigint;
                EXEC {procedure} @WeekId=%s,@ExpectedVersion=%s,@ToState='OPEN',
                    @ActorSubjectHash=%s,@RequestId=%s,@NowUtc=%s,@NewVersion=@v OUTPUT;
                SELECT @v;
            """,
                (
                    week_id,
                    expected_version,
                    actor_subject_hash,
                    request_id,
                    as_utc(now).replace(tzinfo=None).isoformat(),
                ),
            )
            (version,) = cur.fetchone()
            updated = self._week(cur, week_id)
            _require(
                updated.version == version == week.version + 1 and updated.state == "OPEN",
                "GRIDIRON_WEEK_READBACK_FAILED",
            )
            return version

    def _subjects(self, cur, week, result):
        if result.outcome == "REJECTED":
            return
        resolve = self.store.resolve
        cur.execute(
            f"""
            SELECT sf.FranchiseId
            FROM {resolve("gridiron.SeasonFranchise")} sf
            JOIN {resolve("gridiron.Franchise")} f ON f.FranchiseId=sf.FranchiseId
            WHERE sf.SeasonId=%s AND f.LeagueId=%s
        """,
            (week.season_id, week.league_id),
        )
        _require(
            {row[0] for row in cur.fetchall()} == {f.franchise_id for f in result.franchises},
            "GRIDIRON_FRANCHISE_MISMATCH",
        )
        if not result.players:
            return
        _require(week.mode == "FIXTURE", "PLAYER_CARDS_DISABLED")
        cur.execute(
            f"""
            SELECT r.PlayerId,r.FranchiseId
            FROM {resolve("gridiron.RosterEntry")} r WITH (HOLDLOCK)
            JOIN {resolve("gridiron.Player")} p ON p.PlayerId=r.PlayerId
            CROSS APPLY (
                SELECT TOP (1) e.Decision
                FROM {resolve("gridiron.Enrollment")} e WITH (HOLDLOCK)
                WHERE e.SeasonId=r.SeasonId AND e.PlayerId=r.PlayerId AND e.EffectiveAtUtc<=%s
                ORDER BY e.EffectiveAtUtc DESC,e.DecisionAtUtc DESC,e.EnrollmentId DESC
            ) opt
            WHERE r.SeasonId=%s AND r.EffectiveFromWeek<=%s
              AND (r.EffectiveThroughWeek IS NULL OR r.EffectiveThroughWeek>=%s)
              AND p.LeagueId=%s AND p.PlayerKind='SYNTHETIC_PERSON' AND opt.Decision='OPT_IN'
        """,
            (
                week.cutoff.replace(tzinfo=None).isoformat(),
                week.season_id,
                week.number,
                week.number,
                week.league_id,
            ),
        )
        roster = set(cur.fetchall())
        _require(
            all((p.player_id, p.franchise_id) in roster for p in result.players),
            "GRIDIRON_NOT_OPTED_IN",
        )

    def _select(self, cur, name, where, params):
        target = "gridiron." + name
        columns = self.store.catalog.bulk_columns(target)
        projection = ",".join(c.quoted for c in columns)
        cur.execute(
            f"SELECT {projection} FROM {self.store.resolve(target)} WITH (HOLDLOCK) WHERE {where}",
            params,
        )
        return [
            {
                col.name: value.replace(tzinfo=UTC) if isinstance(value, datetime) else value
                for col, value in zip(columns, row, strict=True)
            }
            for row in cur.fetchall()
        ]

    def _read(self, cur, week, revision, *, franchises_only=False):
        header = self._select(cur, "RatingRun", "WeekId=%s AND Revision=%s", (week.id, revision))
        if not header:
            return None
        (h,) = header
        _require(
            h["WeekId"] == week.id
            and h["GridironPolicyId"] == week.policy_id
            and h["EvidenceCutoffUtc"] == week.cutoff
            and h["Revision"] == revision,
            "GRIDIRON_RATING_READBACK_FAILED",
        )
        rows = {
            "RatingRun": header,
            "FeedReceipt": self._select(
                cur, "FeedReceipt", "WeekId=%s AND RatingRevision=%s", (week.id, revision)
            ),
        }
        for name in _TABLES[2:]:
            if franchises_only and name.startswith("Player"):
                rows[name] = []
                continue
            where = "RatingRunId=%s"
            if franchises_only and name == "MeasureReceipt":
                where += " AND SubjectKind='FRANCHISE'"
            rows[name] = self._select(cur, name, where, (h["RatingRunId"],))
        try:
            result, meta = _recover(rows, self.decode, franchises_only=franchises_only)
            expected = _project(
                result,
                week,
                h["AlgorithmVersion"],
                h["CreatedAtUtc"],
                meta,
                h["OutputsSha"]
                if franchises_only and result.outcome == "FROZEN"
                else sha256(self.encode(result)).hexdigest(),
            )
            _compare(rows, expected)
        except (ValueError, ArithmeticError, KeyError, TypeError, IndexError, AttributeError):
            raise SqlError("GRIDIRON_RATING_READBACK_FAILED") from None
        return result, meta, h

    def _prior(self, cur, week):
        head = self._select(cur, "RatingRun", "WeekId=%s AND RatingRunId=%s", (week.id, week.current))
        return head[0] if head else None

    def _insert(self, cur, rows):
        for name, records in rows.items():
            if records:
                bulk_insert(cur, self.store.catalog, "gridiron." + name, records)


_HEADER = {
    "id": "RatingRunId",
    "week_id": "WeekId",
    "revision": "Revision",
    "supersedes": "SupersedesRatingRunId",
    "policy_id": "GridironPolicyId",
    "outcome": "Outcome",
    "algorithm_version": "AlgorithmVersion",
    "cutoff_utc": "EvidenceCutoffUtc",
    "inputs_sha": "InputsSha",
    "outputs_sha": "OutputsSha",
    "reason": "ReasonCode",
    "created_at_utc": "CreatedAtUtc",
}
_BAD_RATING = "GRIDIRON_RATING_READBACK_FAILED"


def _header(row):
    header = {column: row[name] for name, column in _HEADER.items()}
    for column in ("EvidenceCutoffUtc", "CreatedAtUtc"):
        header[column] = as_utc(datetime.fromisoformat(header[column]))
    return header


def _fixture_groups(rows):
    """Preserve all SQL fields but group by subject, so no private rows share a purge boundary."""
    (h,) = rows["RatingRun"]
    run = h["RatingRunId"]
    yield (
        "RatingRun",
        run,
        strict_loads(canonical_bytes({name: h[col] for name, col in _HEADER.items()})),
    )
    for name in _TABLES[1:]:
        groups = defaultdict(list)
        subject = (
            "PlayerId"
            if name.startswith("Player")
            else "FranchiseId"
            if name.startswith("Franchise")
            else "SubjectId"
            if name == "MeasureReceipt"
            else "FeedReceiptId"
        )
        for row in rows[name]:
            groups[row[subject]].append(
                {k: v.decode() if isinstance(v, bytes) else v for k, v in row.items()}
            )
        for key, batch in groups.items():
            record = batch[0]
            group = {"rating_run_id": run, "count": len(batch), "payload": canonical_bytes(batch)}
            if subject == "PlayerId":
                group["player_id"] = key
            elif subject == "FranchiseId":
                group["franchise_id"] = key
            elif subject == "SubjectId":
                group.update(subject_kind=record["SubjectKind"], subject_id=key)
            if name in ("FranchiseRating", "PlayerRating"):
                _require(len(batch) == 1)
                group.update(franchise_id=record["FranchiseId"], status=record["Status"])
                for field in (
                    ("Overall", "Offense", "Defense") if name == "FranchiseRating" else ("Overall",)
                ):
                    value = record[field + "Rating"]
                    group[field.lower()] = str(value) if value is not None else None
            if name == "PlayerPositionFit":
                positions = {str(r["PositionCode"]): str(r["FitRating"]) for r in batch}
                _require(len(positions) == len(batch))
                group["positions"] = positions
            yield name, run + ":" + key, group


class FixtureResults(_Results, _Scoped):
    """Same typed projections, revision gates and partial reads as the SQL worker."""

    def __init__(self, scope, store, *, encode, decode):
        super().__init__(scope, store)
        self.encode = encode
        self.decode = decode

    def _week(self, state, week_id, *, lock=False):
        head = week_from_state(state, week_id, self.scope)
        season = season_from_state(state, head.season_id, self.scope)
        return _Week(
            self.scope,
            week_id,
            season.id,
            head.number,
            season.league_id,
            season.mode,
            state["Season"][season.id]["policy_id"],
            "DEMONSTRATION",
            head.cutoff_utc,
            head.state,
            head.version,
            head.current_rating_run_id,
            season.closed is not None,
        )

    def _prior(self, state, week):
        return _header(state["RatingRun"][week.current])

    def _subjects(self, state, week, result):
        if result.outcome == "REJECTED":
            return
        teams = {
            r["franchise_id"]
            for r in state["SeasonFranchise"].values()
            if r["season_id"] == week.season_id
            and state["Franchise"][r["franchise_id"]]["league_id"] == week.league_id
        }
        _require(teams == {f.franchise_id for f in result.franchises}, "GRIDIRON_FRANCHISE_MISMATCH")
        if not result.players:
            return
        _require(week.mode == "FIXTURE", "PLAYER_CARDS_DISABLED")
        latest = {}
        for e in state["Enrollment"].values():
            effective = as_utc(datetime.fromisoformat(e["effective_at"]))
            if e["season_id"] == week.season_id and effective <= week.cutoff:
                pid = e["player_id"]
                order = (effective, as_utc(datetime.fromisoformat(e["decided_at"])), e["id"])
                if pid not in latest or order > latest[pid][0]:
                    latest[pid] = order, e["decision"]
        roster = set()
        for r in state["RosterEntry"].values():
            pid = r["player_id"]
            player = state["Player"][pid]
            if (
                r["season_id"] == week.season_id
                and r["from_week"] <= week.number
                and (r["through_week"] is None or r["through_week"] >= week.number)
                and player["id"] == pid
                and player["kind"] == "SYNTHETIC_PERSON"
                and player["league_id"] == week.league_id
                and pid in latest
                and latest[pid][1] == "OPT_IN"
            ):
                roster.add((pid, r["franchise_id"]))
        _require(
            all((p.player_id, p.franchise_id) in roster for p in result.players),
            "GRIDIRON_NOT_OPTED_IN",
        )

    def _insert(self, state, rows):
        for table, key, group in _fixture_groups(rows):
            target = state.setdefault(table, {})
            _require(key not in target, _BAD_RATING)
            if "payload" in group:
                group["payload"] = pack(group["payload"])
            target[key] = group

    def _read(self, state, week, revision, *, franchises_only=False):
        try:
            headers = [
                (k, r)
                for k, r in state.get("RatingRun", {}).items()
                if r["week_id"] == week.id and r["revision"] == revision
            ]
            if not headers:
                return None
            ((run, header),) = headers
            h = _header(header)
            _require(
                h["RatingRunId"] == run
                and h["GridironPolicyId"] == week.policy_id
                and h["EvidenceCutoffUtc"] == week.cutoff,
                _BAD_RATING,
            )
            rows = {table: [] for table in _TABLES}
            rows["RatingRun"] = [h]
            actual = {("RatingRun", run): header}
            for name in _TABLES[1:]:
                if franchises_only and name.startswith("Player"):
                    continue
                for key, group in state.get(name, {}).items():
                    if group["rating_run_id"] != run:
                        continue
                    if (
                        franchises_only
                        and name == "MeasureReceipt"
                        and group["subject_kind"] != "FRANCHISE"
                    ):
                        continue
                    payload = unpack(group["payload"])
                    batch = strict_loads(payload)
                    _require(type(group["count"]) is int and len(batch) == group["count"], _BAD_RATING)
                    actual[name, key] = group | {"payload": payload}
                    rows[name].extend(batch)
            result, meta = _recover(rows, self.decode, franchises_only=franchises_only)
            digest = (
                h["OutputsSha"]
                if franchises_only and result.outcome == "FROZEN"
                else sha256(self.encode(result)).hexdigest()
            )
            expected = _project(result, week, h["AlgorithmVersion"], h["CreatedAtUtc"], meta, digest)
            for name, key, record in _fixture_groups(expected):
                _require(actual.pop((name, key)) == record, _BAD_RATING)
            _require(not actual, _BAD_RATING)
            return result, meta, h
        except (ValueError, ArithmeticError, KeyError, TypeError, IndexError, AttributeError):
            raise SqlError(_BAD_RATING) from None
