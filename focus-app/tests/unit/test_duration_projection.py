"""A221. Check projected duration precision and post-seal drift handling."""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.codec import strict_loads
from focus.config import load_settings
from focus.contracts.runs import DurationEstimate, Unavailable
from focus.data import projections
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.duration_gauge import admit_episodes, compute_statistics
from focus.data.duration_projection import (
    EPISODES,
    STATISTICS,
    duration_job_columns,
    register_duration_projections,
    verify_duration_parity,
)
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.ids import digest_id
from focus.policy import load_policy_set

RUN = "RUN-" + "a" * 64
DATASET = digest_id("DS", (RUN, "duration_episodes"))
SID = "SNP-" + "e" * 64
CUT = FIXTURE_CLOCK.now()


def _episode(key, elapsed, *, team="T", model="M", status="verified_complete", revision="1"):
    return {
        "EPISODE_KEY": key,
        "REWORK_CLASS": "NC",
        "TEAM": team,
        "MODEL": model,
        "ELAPSED_MINUTES": str(elapsed),
        "PERSON_EFFORT_MINUTES": "99.125",
        "CYCLE_MINUTES": "90",
        "CREW": 3,
        "COMPLETED_AT_UTC": "2026-10-01T04:30:00Z",
        "STATUS": status,
        "SOURCE_REVISION": revision,
    }


@pytest.fixture(scope="module")
def snapshot():
    policy = load_policy_set(load_settings({})).planning
    rows = [
        _episode("Z", 10),
        _episode("Z", 0, revision="2", status="voided"),
        _episode("D", "1.000001", team="T "),
        _episode("C", 27, team="t"),
        _episode("B", "1.000000", team="T "),
        _episode("A", 81, model="m"),
        *[_episode(f"F{i}", i) for i in range(30, 60)],
        _episode("X", 0, team="empty"),
    ]
    admitted, excluded = admit_episodes(rows, policy, CUT, dataset_id=DATASET)
    stats = compute_statistics(admitted, excluded, policy, CUT, policy.policy_id)
    facts = SimpleNamespace(episodes=(*admitted, *excluded), statistics=stats)
    return SimpleNamespace(
        namespace="FIXTURE",
        policy_id=policy.policy_id,
        id=SID,
        source_run_id=RUN,
        sections={"durations": facts},
    )


def _one(rows, **criteria):
    (result,) = (r for r in rows if criteria.items() <= r.items())
    return result


def test_episode_sequence_preserves_captured_ordinal_and_latest_void(snapshot):
    rows = projections.projection_rows(snapshot)
    assert set(rows) == {EPISODES, STATISTICS}
    assert {r["EpisodeSeq"] for r in rows[EPISODES]} == set(range(1, 37))
    void = _one(rows[EPISODES], EpisodeKey="Z")
    assert void["EpisodeSeq"] == 1 and void["SourceEvidenceRef"] == DATASET + "#1"
    assert void["SourceStatus"] == "voided" and void["ExclusionReason"] == "STATUS_VOIDED"
    assert not void["Admitted"]
    for r in rows[EPISODES]:
        assert r["SourceEvidenceRef"] == f"{DATASET}#{r['EpisodeSeq']}"
        assert r["PersonEffortMinutesDisplay"] == Decimal("99.125000")
        assert r["CycleMinutesDisplay"] == Decimal("90.000000")
    assert "focus.SnapshotJob" in projections.projection_manifest(rows).deferred_tables
    with projections.workforce_writers():
        register_duration_projections()
        register_duration_projections()
        assert projections.provider_registered(STATISTICS)
    assert not projections.provider_registered(STATISTICS)


def test_projection_precision_exclusion_counts_and_confidence_target(snapshot):
    stats = projections.projection_rows(snapshot)[STATISTICS]
    main = _one(stats, GroupLevel="EXACT", Team="T", MinorModel="M")
    assert (main["RawCount"], main["AdmittedCount"], main["ExcludedCount"]) == (31, 30, 1)
    assert strict_loads(main["ExclusionsJson"]) == {"STATUS_VOIDED": 1}
    assert main["P75Minutes"] == main["SelectedMinutes"] == Decimal("51.750000")
    assert main["ScheduledTicks"] == 52
    assert main["MeanMinutes"] == main["P50Minutes"] == Decimal("44.500000")
    assert main["P55Minutes"] == Decimal("45.950000")
    assert main["P90Minutes"] == Decimal("56.100000")
    assert main["P75LowerMinutes"] <= main["P75Minutes"] <= main["P75UpperMinutes"]
    assert main["Usable"] and main["Sufficient"] and not main["Stale"]
    alternate = _one(stats, GroupLevel="EXACT", Team="T ", MinorModel="M")
    assert alternate["P50Minutes"] == Decimal("1.000000")
    assert alternate["P75Minutes"] == Decimal("1.000001")
    assert not alternate["Usable"] and alternate["ScheduledTicks"] is None
    assert all(str(s["ConfidenceLevel"]) == "0.900" for s in stats)
    empty = _one(stats, GroupLevel="EXACT", Team="empty")
    assert empty["AdmittedCount"] == 0 and empty["RawCount"] == 1
    assert empty["MeanMinutes"] is None and empty["P75LowerMinutes"] is None


@pytest.mark.parametrize(
    "column", ["MeanMinutes", "P50Minutes", "P55Minutes", "P75Minutes", "P90Minutes"]
)
def test_a221_parity_is_exact_to_one_millionth_and_hash_remains_strict(snapshot, column):
    rows = projections.projection_rows(snapshot)
    manifest = projections.projection_manifest(rows)
    stored = projections.projection_fixture_rows(rows)
    projections.verify_projections(stored, SID, manifest)
    stat = _one(stored[STATISTICS], GroupLevel="EXACT", Team="T", MinorModel="M")
    stat[column] = Decimal(stat[column]) + Decimal("0.000001")
    assert verify_duration_parity(stored, SID) == "ok"
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        projections.verify_projections(stored, SID, manifest)
    stat[column] += Decimal("0.000001")
    with pytest.raises(SqlError, match="DURATION_SQL_PARITY_DRIFT"):
        projections.verify_projections(stored, SID, manifest)


@pytest.mark.parametrize("damage", ["missing", "count", "team", "case", "duplicate"])
def test_parity_uses_binary_groups_with_exact_coverage(snapshot, damage):
    rows = projections.projection_rows(snapshot)
    groups = rows[STATISTICS]
    stat = _one(groups, GroupLevel="EXACT", Team="T", MinorModel="M")
    if damage == "missing":
        groups.remove(stat)
    elif damage == "count":
        stat["AdmittedCount"] += 1
    elif damage == "team":
        stat["Team"] += " "
    elif damage == "case":
        stat["MinorModel"] = "m"
    else:
        groups.append(dict(stat))
    with pytest.raises(SqlError, match="DURATION_SQL_PARITY_DRIFT"):
        verify_duration_parity(rows, SID)


def test_sql_call_uses_catalog_and_any_drift_row_fails_closed():
    cursor = Mock()
    catalog = Mock()
    catalog.resolve.return_value = "[focus].[usp_CheckDurationParity]"
    cursor.fetchone.side_effect = [None, ("STATISTIC_MISSING",)]
    assert verify_duration_parity(cursor, SID, catalog) == "ok"
    catalog.resolve.assert_called_once_with("focus.usp_CheckDurationParity")
    cursor.execute.assert_called_once_with(
        "EXEC [focus].[usp_CheckDurationParity] @SnapshotId=%s", (SID,)
    )
    with pytest.raises(SqlError, match="DURATION_SQL_PARITY_DRIFT"):
        verify_duration_parity(cursor, SID, catalog)


def test_duration_columns_preserve_invalid_sourced_crew_valid_blocked_and_anchors(snapshot):
    ids = [digest_id("JOB", i) for i in range(4)]
    a, b, c, d = ids
    jobs = {
        job: SimpleNamespace(key=SimpleNamespace(line=line, native_id="A"))
        for line, job in enumerate(ids, 1)
    }
    census = SimpleNamespace(by_id=jobs, verified_complete={d})
    estimates = {
        a: DurationEstimate(
            a,
            60,
            Fraction(60),
            3,
            180,
            "REMAINING_ELAPSED",
            None,
            None,
            None,
            snapshot.policy_id,
            "1" * 64,
            (),
        ),
        b: Unavailable(b, ("FLOW_CREW_INVALID",), None),
        c: Unavailable(c, ("DURATION_UNAVAILABLE",), 2),
    }
    flow = {
        (line, "A"): SimpleNamespace(
            total_mechanics=n,
            critical_flow_minutes=90,
            primary_mechanic_count=2,
            assist_count=1,
            total_labor_minutes=270,
        )
        for line, n in enumerate([3, 0, 2], 1)
    }
    progress = {(1, "A"): SimpleNamespace(performed_elapsed_minutes=40, remaining_elapsed_minutes=60)}
    facts = SimpleNamespace(estimates=estimates, flow=flow, progress=progress)
    job_snapshot = SimpleNamespace(
        id=SID, census=census, policy_id=snapshot.policy_id, sections={"durations": facts}
    )
    projected = duration_job_columns(job_snapshot)
    assert all(set(r) == set(duration_job_columns.columns) for r in projected.values())
    assert projected[SID, a]["CrewDemand"] == 3 and projected[SID, a]["PrimaryMechanicCount"] == 2
    assert projected[SID, a]["StandardPersonMinutes"] == 180
    assert (
        projected[SID, a]["ScheduledElapsedMinutes"]
        == projected[SID, a]["RemainingElapsedMinutes"]
        == 60
    )
    assert projected[SID, a]["PerformedElapsedMinutes"] == 40
    assert projected[SID, b]["CrewDemand"] is None and projected[SID, b]["TotalMechanics"] == 0
    assert projected[SID, c]["CrewDemand"] == 2 and projected[SID, c]["ScheduledElapsedMinutes"] is None
    assert all(value is None for value in projected[SID, d].values())
    progress[3, "A"] = SimpleNamespace(performed_elapsed_minutes=-1, remaining_elapsed_minutes=0)
    invalid = duration_job_columns(job_snapshot)[SID, c]
    assert invalid["PerformedElapsedMinutes"] is None and invalid["RemainingElapsedMinutes"] is None
    assert progress[3, "A"].remaining_elapsed_minutes == 0
    job_snapshot.sections["phases"] = [
        SimpleNamespace(kind=kind, job=a, standard_person_minutes=minutes)
        for kind, minutes in (("WORK", 90), ("IP_QA", 10), ("WORK", 60))
    ]
    assert duration_job_columns(job_snapshot)[SID, a]["StandardPersonMinutes"] == 150
    del estimates[b]
    with pytest.raises(SqlError, match="PROJECTION_KEY_MISMATCH"):
        duration_job_columns(job_snapshot)


def test_pipeline_parity_blocks_head_after_seal_and_can_resume(tmp_path, monkeypatch):
    cfg = load_settings({})
    store = FixtureStore(tmp_path / "test")
    repo = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, load_policy_set(cfg), repo, Snapshots(store))
    request = AcquireRequest("fixture", cfg.scope_key, CUT, "duration-test")
    prior = acquire_admit(request, deps)
    assert prior.head_moved
    second = replace(request, idempotency_key="mutated")
    run_id = digest_id("RUN", (request.scope, second.idempotency_key))
    verify = deps.snapshots.verify

    def mutate(sid, manifest):
        with store.transaction("artifact:" + sid) as state:
            assert len(state["rows"][EPISODES]) == 90
            row = state["rows"][EPISODES][0]
            original = row["ActiveElapsedMinutesDisplay"]
            row["ActiveElapsedMinutesDisplay"] = "99.125000"
        try:
            verify(sid, manifest)
        finally:
            with store.transaction("artifact:" + sid) as state:
                state["rows"][EPISODES][0]["ActiveElapsedMinutesDisplay"] = original

    with monkeypatch.context() as m:
        m.setattr(deps.snapshots, "verify", mutate)
        with pytest.raises(SqlError, match="DURATION_SQL_PARITY_DRIFT"):
            acquire_admit(second, deps)
    assert repo.read_run(run_id).status == "COMPLETE"
    assert not any(g.code == "DURATION_SQL_PARITY_DRIFT" for g in repo.read_gaps(run_id))
    assert repo.head(request.scope).run_id == prior.run_id
    resumed = acquire_admit(second, deps)
    assert resumed.replayed and resumed.head_moved and resumed.run_id == run_id

    rebuilt = rebuild_from_run(
        run_id, repo, deps.policy, second.code_ref, settings=cfg, policy_set=deps.policy_set
    )
    assert rebuilt.id == resumed.snapshot_id
    stored = store.get("artifact:" + rebuilt.id)["rows"]
    assert len(stored[EPISODES]) == 90 and len(stored[STATISTICS]) == 9
    assert verify_duration_parity(stored, rebuilt.id) == "ok"
    columns = duration_job_columns(rebuilt)
    assert len(columns) == 19
    nc = columns[rebuilt.id, rebuilt.census.job_index[1303, "DEMO-1303-NC3"]]
    stat = _one(stored[STATISTICS], StatisticId=nc["DurationStatisticId"])
    assert stat["GroupLevel"] == nc["DurationGroupLevel"] == "EXACT"
    assert stat["ScheduledTicks"] == nc["ScheduledElapsedMinutes"] == 52
    assert nc["StandardPersonMinutes"] == 104 and nc["CrewDemand"] == 2
    assert (
        columns[rebuilt.id, rebuilt.census.job_index[1301, "DEMO-1301-FGI"]]["CriticalFlowMinutes"]
        == 30
    )
    assert (
        columns[rebuilt.id, rebuilt.census.job_index[1302, "DEMO-1302-FGI"]]["CriticalFlowMinutes"]
        == 40
    )
