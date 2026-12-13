"""The fixture and the read-only worker expose the same minimal weekly facts."""

import gzip
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from shutil import copytree

import pytest

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.contracts.evaluation import Components
from focus.data.gridiron_inputs import FixtureInputs, InputError, SqlInputs
from focus.data.sql import SqlError
from focus.performance import score as canonical

DIRECTORY = Path(__file__).resolve().parents[2] / "fixtures/gridiron/demo_history"
SCOPE = "SITE=DEMO;PROGRAM=787"
MONDAY = datetime(2026, 8, 10, 4, tzinfo=UTC)
NEXT = MONDAY + timedelta(weeks=1)


@pytest.fixture(scope="module")
def demo():
    return FixtureInputs.from_directory(SCOPE, DIRECTORY)


def _first(table):
    with gzip.open(DIRECTORY / f"{table}.jsonl.gz", "rb") as stream:
        return strict_loads(next(stream))


def _records():
    # One team-shift. The view fields come from the generator records, not SQL projection helpers.
    records = {p.name.split(".")[0]: _first(p.name.split(".")[0]) for p in DIRECTORY.glob("*.jsonl.gz")}
    g = records["FrozenGoal"]
    unit = g["units"][0]
    unit["standard_person_minutes"] = {"num": 7, "den": 3}
    unit["behind_factor"] = {"num": 1, "den": 7}
    g["units"] = [unit]
    g["b0"] = unit["standard_person_minutes"]
    g["membership_sha"] = content_sha256([unit["id"]])
    return records


def test_week_boundaries_and_scoped_minimal_rows(demo):
    rows = demo.team_shifts(SCOPE, ["DEMO-RIV"], "2026-W33")
    assert len(rows) == 15 and all(
        date(2026, 8, 10) <= r.production_day < date(2026, 8, 17) for r in rows
    )
    assert all(type(r.components) is Components and r.team == "DEMO-RIV" for r in rows)
    assert not canonical.period_reasons(rows)
    assert canonical.ratios(canonical.pooled(r.components for r in rows))
    assert all(
        not {"grade", "score", "label", "superintendent", "person_id", "evidence_sha"}.intersection(r)
        for r in rows
    )
    assert not demo.team_shifts(SCOPE, ["demo-riv", "DEMO-RIV "], "2026-W33")
    for scope in (SCOPE.lower(), SCOPE + " ", "another"):
        with pytest.raises(InputError, match="SCOPE_MISMATCH"):
            demo.evaluate_watermark(scope)
    with pytest.raises(InputError, match="CANONICAL_VIEW_DRIFT"):
        demo.team_shifts(SCOPE, [], "2026-W54")
    coverage = demo.defect_feed_coverage(SCOPE)
    assert coverage.covered_through_utc == demo.evaluate_watermark(SCOPE)
    assert coverage.status == "ROWS" and coverage.complete and coverage.is_head
    rows = demo.defect_origins(SCOPE, MONDAY, NEXT)
    cut = rows[0].ingested_at_utc
    before = demo.defect_origins(SCOPE, MONDAY, cut)
    after = demo.defect_origins(SCOPE, cut, NEXT)
    assert all(d.ingested_at_utc < cut for d in before)
    assert rows[0] in after and len(rows) == len(before) + len(after)
    assert not any("source_key" in d or "evidence_sha" in d for d in rows)


def test_fixture_only_steel_control_and_correction_heads(demo):
    sql_seed = FixtureInputs.from_directory(SCOPE, DIRECTORY, corrected=True, inject_mismatch=False)
    for week in ("2026-W33", "2026-W38", "2026-W39", "2026-W40"):
        teams = ("DEMO-STL", "DEMO-WNG")
        rows = demo.team_shifts(SCOPE, teams, week)
        assert rows == sql_seed.team_shifts(SCOPE, teams, week)
        evals = {r.evaluation_id for r in rows}
        a, b = demo.job_outcomes(SCOPE, evals), sql_seed.job_outcomes(SCOPE, evals)
        diffs = [(x, y) for x, y in zip(a, b, strict=True) if x != y]
        if week == "2026-W39":
            ((x, y),) = diffs
            assert x.team == "DEMO-STL" and x.minutes == y.minutes + 1
        else:
            assert not diffs
    old, new = (f.team_shifts(SCOPE, ["DEMO-RIV"], "2026-W40")[0] for f in (demo, sql_seed))
    assert old.revision == 1 and new.revision == 2 and old.goal_id == new.goal_id
    both = {old.evaluation_id, new.evaluation_id}
    for source, current in ((demo, old), (sql_seed, new)):
        jobs = source.job_outcomes(SCOPE, both)
        assert {j.evaluation_id for j in jobs} == {current.evaluation_id}
        (goal,) = source.goals_of_record(SCOPE, both)
        assert goal.evaluation_id == current.evaluation_id
        assert {r.evaluation_id for r in source.goal_units(SCOPE, [goal.goal_id])} == {
            current.evaluation_id
        }


def test_fixture_checks_manifest_before_reading_even_unused_tables(tmp_path):
    folder = tmp_path / "demo_history"
    copytree(DIRECTORY, folder)
    path = folder / "manifest.json"
    digests = strict_loads(path.read_bytes())
    digests["PlanCrewMember.jsonl.gz"] = "0" * 64
    path.write_bytes(canonical_bytes(digests))
    with pytest.raises(InputError, match="CANONICAL_VIEW_DRIFT"):
        FixtureInputs.from_directory(SCOPE, folder, inject_mismatch=False)


def test_person_rows_read_only_on_demand_and_membership_transfer(demo):
    class NoPeople(dict):
        def __getitem__(self, key):
            assert key not in {"SnapshotTeamAuthority", "PlanCrewMember"}
            return super().__getitem__(key)

    src = FixtureInputs(SCOPE, NoPeople(_records()))
    (s,) = src.team_shifts(SCOPE, ["DEMO-RIV"], "2026-W33")
    assert src.job_outcomes(SCOPE, [s.evaluation_id])
    assert src.goal_units(SCOPE, [s.goal_id])
    assert not tuple(src.crew_rows(SCOPE, []))
    members = lambda week: {r.person_id: r.effective_team for r in demo.team_authority(SCOPE, week)}
    before = members(4)
    after = members(5)
    assert before.keys() == after.keys()
    assert [(v, after[k]) for k, v in before.items() if after[k] != v] == [("DEMO-FLT", "DEMO-WNG")]
    assert members(None) == members(12)


class _Store:
    """DB-Lib cursor double. Every query must be scoped before it returns even one row."""

    def __init__(self, values):
        self.values = values
        self.log = []
        self.fetched = 0

    def resolve(self, view):
        assert view.startswith("gridiron.vCanonical") or view == "gridiron.vEvaluateWatermark"
        return view

    @contextmanager
    def transaction(self):
        yield self

    def execute(self, sql, args):
        assert sql.startswith("SELECT ") and "focus." not in sql and "SELECT *" not in sql
        assert "v.ScopeKey=%s AND CONVERT(varbinary(256),v.ScopeKey)=%s" in sql
        assert args[:2] == (SCOPE, SCOPE.encode("utf-16le"))
        self.log.append((sql, args))
        view = sql.split(" FROM ", 1)[1].split(" ", 1)[0].split(".")[-1]
        columns, rows = self.values[view]
        self.description = [(c,) for c in columns.split()]
        self.rows = rows

    def __iter__(self):
        for rec in self.rows:
            self.fetched += 1
            yield rec


def test_canonical_views_match_current_fixture_and_exact_goal_payload():
    records = _records()
    demo = FixtureInputs(SCOPE, records)
    (s,) = demo.team_shifts(SCOPE, ["DEMO-RIV"], "2026-W33")
    evals = {s.evaluation_id}
    (j,) = demo.job_outcomes(SCOPE, evals)
    (g,) = demo.goals_of_record(SCOPE, evals)
    (u,) = demo.goal_units(SCOPE, [g.goal_id])
    (d,) = demo.defect_origins(SCOPE, MONDAY, NEXT)
    r = demo.defect_feed_coverage(SCOPE)
    day = s.production_day.isoformat()
    at = s.window_start_utc.replace(tzinfo=None).isoformat()
    end = s.window_end_utc.replace(tzinfo=None).isoformat()
    head = (SCOPE, s.team, s.shift_id, day, s.evaluation_id)
    store = _Store(
        {
            "vCanonicalTeamShift": (
                (
                    "ScopeKey Team ShiftId ProductionDay ShiftNumber WindowStartUtc WindowEndUtc Status "
                    "EvaluationId Revision GoalId PlanOfRecordId PolicySha ComponentsPayload EvaluatedAtUtc Version"
                ),
                [
                    (
                        *head[:4],
                        1,
                        at,
                        end,
                        s.status,
                        s.evaluation_id,
                        1,
                        s.goal_id,
                        s.plan_of_record_id,
                        s.policy_sha,
                        canonical_bytes(s.components),
                        end,
                        1,
                    )
                ],
            ),
            "vCanonicalJobOutcome": (
                (
                    "ScopeKey Team ShiftId ProductionDay EvaluationId Seq UnitId JobId Soi LineNumber "
                    "PhaseKind PhaseOrdinal Minutes Outcome Origin OutOfSequence"
                ),
                [
                    (
                        *head,
                        0,
                        j.unit_id,
                        j.job_id,
                        j.soi,
                        j.line_number,
                        j.phase_kind,
                        j.phase_ordinal,
                        Decimal(j.minutes.numerator),
                        j.outcome,
                        j.origin,
                        int(j.out_of_sequence),
                    )
                ],
            ),
            "vCanonicalGoalOfRecord": (
                (
                    "ScopeKey Team ShiftId ProductionDay EvaluationId GoalId PlanId WindowEndUtc "
                    "OvertimeEndUtc UnitCount MembershipSha Payload"
                ),
                [
                    (
                        *head,
                        g.goal_id,
                        g.plan_id,
                        end,
                        None,
                        1,
                        g.membership_sha,
                        canonical_bytes(g.payload),
                    )
                ],
            ),
            "vCanonicalGoalUnit": (
                (
                    "ScopeKey Team ShiftId ProductionDay EvaluationId GoalId UnitSeq UnitId JobId PhaseKind "
                    "SegmentOrdinal LineNumber GateBasis"
                ),
                [
                    (
                        *head,
                        g.goal_id,
                        1,
                        u.unit_id,
                        u.job_id,
                        u.phase_kind,
                        u.segment_ordinal,
                        u.line_number,
                        u.gate_basis,
                    )
                ],
            ),
            "vCanonicalDefectOrigin": (
                "ScopeKey EvidenceId JobId RootJobId ReworkClass OriginTeam IngestedAtUtc ContentSha",
                [
                    (
                        SCOPE,
                        d.evidence_id,
                        d.job_id,
                        d.root_job_id,
                        d.rework_class,
                        d.origin_team,
                        d.ingested_at_utc,
                        d.content_sha,
                    )
                ],
            ),
            "vCanonicalDefectFeedCoverage": (
                (
                    "ScopeKey ObservationRunId AsOfUtc Mode Status Complete CoveredThroughUtc RowsSeen "
                    "Admitted ContentSha IsHead"
                ),
                [
                    (
                        SCOPE,
                        r.observation_run_id,
                        r.as_of_utc,
                        r.mode,
                        r.status,
                        1,
                        r.covered_through_utc,
                        r.rows_seen,
                        r.admitted,
                        r.content_sha,
                        1,
                    )
                ],
            ),
            "vEvaluateWatermark": (
                "ScopeKey EvaluatedThroughUtc",
                [(SCOPE, demo.evaluate_watermark(SCOPE))],
            ),
        }
    )
    sql = SqlInputs(SCOPE, store)
    assert sql.team_shifts(SCOPE, [s.team], "2026-W33") == (s,)
    assert "v.ProductionDay<%s" in store.log[-1][0]
    assert store.log[-1][1][-2:] == ("2026-08-10", "2026-08-17")
    assert sql.job_outcomes(SCOPE, evals) == (j,)
    assert sql.goals_of_record(SCOPE, evals) == (g,)
    assert sql.goal_units(SCOPE, [g.goal_id]) == (u,)
    assert u.spm == u.standard_person_minutes == Fraction(7, 3) and u.behind_factor == Fraction(1, 7)
    assert not any("Display" in query for query, _ in store.log)
    assert sql.defect_origins(SCOPE, MONDAY, NEXT) == (d,)
    assert "IngestedAtUtc<%s" in store.log[-1][0]
    assert sql.defect_feed_coverage(SCOPE) == r
    assert sql.evaluate_watermark(SCOPE) == demo.evaluate_watermark(SCOPE)
    assert not any("Membership" in query.split(" FROM ")[1] for query, _ in store.log)
    assert all("OPENJSON" in q for q, _ in store.log[:5])
    # A changed unit binding cannot borrow the exact factor from a different member.
    store.values["vCanonicalGoalUnit"][1].clear()
    with pytest.raises(InputError, match="CANONICAL_VIEW_DRIFT"):
        sql.goal_units(SCOPE, [g.goal_id])


def test_sql_rejects_scope_drift_before_read_and_streams_only_gated_views():
    records = _records()
    demo = FixtureInputs(SCOPE, records)
    (s,) = demo.team_shifts(SCOPE, ["DEMO-RIV"], "2026-W33")
    (c,) = demo.crew_rows(SCOPE, [s.evaluation_id])
    (m,) = demo.team_authority(SCOPE)
    store = _Store(
        {
            "vCanonicalTeamAuthority": (
                "ScopeKey PlanId SnapshotId AcceptedAtUtc PersonId EffectiveTeam EffectiveBasis",
                [
                    (
                        SCOPE,
                        m.plan_id,
                        m.snapshot_id,
                        m.accepted_at_utc,
                        m.person_id,
                        m.effective_team,
                        m.effective_basis,
                    )
                ],
            ),
            "vCanonicalCrewMembership": (
                (
                    "ScopeKey Team ShiftId ProductionDay EvaluationId PlanId AssignmentId JobId PhaseKind "
                    "SegmentOrdinal ElapsedMinutes CrewSize PersonId RoleCode IsSynthetic"
                ),
                [
                    (
                        SCOPE,
                        c.team,
                        c.shift_id,
                        c.production_day,
                        c.evaluation_id,
                        c.plan_id,
                        c.assignment_id,
                        c.job_id,
                        c.phase_kind,
                        c.segment_ordinal,
                        c.elapsed_minutes,
                        c.crew_size,
                        c.person_id,
                        c.role_code,
                        0,
                    )
                ]
                * 2,
            ),
            "vEvaluateWatermark": ("ScopeKey WrongName", []),
        }
    )
    sql = SqlInputs(SCOPE, store)
    with pytest.raises(InputError, match="SCOPE_MISMATCH"):
        sql.evaluate_watermark(SCOPE.lower())
    assert not store.log
    stream = sql.crew_rows(SCOPE, [s.evaluation_id])
    assert not store.log
    assert next(stream) == c and store.fetched == 1
    stream.close()
    assert tuple(sql.team_authority(SCOPE)) == (m,)
    with pytest.raises(InputError, match="CANONICAL_VIEW_DRIFT"):
        sql.evaluate_watermark(SCOPE)
    store.values["vEvaluateWatermark"] = ("ScopeKey EvaluatedThroughUtc", [(SCOPE + " ", MONDAY)])
    with pytest.raises(InputError, match="CANONICAL_VIEW_DRIFT"):
        sql.evaluate_watermark(SCOPE)

    def unavailable(*_):
        raise SqlError("SQL_UNAVAILABLE", 123)

    store.execute = unavailable
    with pytest.raises(InputError, match="FEED_UNREADABLE"):
        sql.evaluate_watermark(SCOPE)
