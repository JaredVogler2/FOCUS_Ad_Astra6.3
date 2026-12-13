"""A16, A17, A221. Verify the same source, projection and CLI contracts in both stores."""

from dataclasses import replace
from decimal import Decimal
from uuid import uuid4

import pytest

from focus.cli import main
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data import acquire_cli, datasets
from focus.data.acquisition import readback
from focus.data.duration_projection import EPISODES, STATISTICS
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sql_store import SqlStore
from focus.ids import digest_id

pytestmark = pytest.mark.sqlserver
DRIFT = "DURATION_SQL_PARITY_DRIFT"
SUMMARY = {
    "mean": "44.500000",
    "p50": "44.500000",
    "p55": "45.950000",
    "p75": "51.750000",
    "p90": "56.100000",
    "p75_lower": "48.000000",
    "p75_upper": "56.000000",
    "scheduled_ticks": 52,
    "selected_statistic": "P75",
    "admitted_count": 30,
    "usable": True,
}


def _command(capsys, args, expected=0):
    exit_code = main(args)
    result = strict_loads(capsys.readouterr().out)
    assert exit_code == expected, (args[0], result.get("status"), result.get("code"))
    return result


def _replace_elapsed(store, sid, elapsed):
    # Disposable test fault only. The immutable source rows and snapshot are untouched.
    if isinstance(store, FixtureStore):
        with store.transaction("artifact:" + sid) as state:
            rows = state["rows"][EPISODES]
            (row,) = [r for r in rows if r["EpisodeKey"] == "DEMO-NC-01"]
            row["ActiveElapsedMinutesDisplay"] = format(elapsed, ".6f")
    else:
        with store.transaction() as cur:
            cur.execute(
                f"UPDATE {store.resolve(EPISODES)} SET ActiveElapsedMinutesDisplay=%s "
                "WHERE SnapshotId=%s AND EpisodeKey='DEMO-NC-01'; SELECT @@ROWCOUNT",
                (elapsed, sid),
            )
            assert cur.fetchone() == (1,)


def _sql_check(store, sid):
    with store.transaction() as cur:
        cur.execute(f"EXEC {store.resolve('focus.usp_CheckDurationParity')} @SnapshotId=%s", (sid,))
        return [(row[0], row[3], row[4]) for row in cur.fetchall()]


def _observe(store, sid, run_id):
    counts = Snapshots(store).projection_counts(sid)
    assert counts[EPISODES] == 90 and counts[STATISTICS] == 9
    dsid = digest_id("DS", (run_id, "duration_episodes"))
    if isinstance(store, FixtureStore):
        rows = store.get("artifact:" + sid)["rows"]
        entries = [(r["EpisodeSeq"], r["EpisodeKey"], r["SourceEvidenceRef"]) for r in rows[EPISODES]]
    else:
        assert _sql_check(store, sid) == []
        with store.transaction() as cur:
            cur.execute(
                f"SELECT EpisodeSeq,EpisodeKey,SourceEvidenceRef FROM {store.resolve(EPISODES)} "
                "WHERE SnapshotId=%s",
                (sid,),
            )
            entries = cur.fetchall()
            cur.execute(
                "SELECT AdmittedCount, MeanMinutes, P50Minutes, P55Minutes, P75Minutes, "
                "P90Minutes, P75LowerMinutes, P75UpperMinutes, ScheduledTicks "
                f"FROM {store.resolve(STATISTICS)} WHERE SnapshotId=%s",
                (sid,),
            )
            expected = (
                30,
                Decimal("44.5"),
                Decimal("44.5"),
                Decimal("45.95"),
                Decimal("51.75"),
                Decimal("56.1"),
                48,
                56,
                52,
            )
            assert cur.fetchall() == [expected] * 9
    repo = Sources(store)
    source = readback(repo.read_run(run_id), repo)["duration_episodes"]
    assert len(source.rows) == 90
    assert sorted(entries) == [
        (i, row["EPISODE_KEY"], f"{dsid}#{i}") for i, row in enumerate(source.rows)
    ]


def _configure(store, monkeypatch):
    from focus.data import duration_cli

    sql = isinstance(store, SqlStore)
    if sql:
        cfg = store.factory.settings
    else:
        cfg = load_settings({"FOCUS_RUNTIME_DIR": str(store.path.parent)})
        store = FixtureStore(cfg.runtime_dir / cfg.scenario_id)
    cfg = replace(cfg, role="source", scope_key="SITE=DEMO;PROGRAM=" + uuid4().hex)
    monkeypatch.setattr(acquire_cli, "load_settings", lambda **kwargs: cfg)
    monkeypatch.setattr(duration_cli, "load_settings", lambda: cfg)
    return store, cfg


def test_sql_parity_view_matches_exact_statistics(store, monkeypatch, capsys):
    from focus.data import duration_cli

    store, cfg = _configure(store, monkeypatch)
    sql = isinstance(store, SqlStore)
    repo = Sources(store)
    acquire = ["acquire", "--mode", "fixture", "--idempotency-key"]
    first = _command(capsys, [*acquire, "before"])
    head = repo.head(cfg.scope_key)
    assert first["outcome"] == "PROMOTED" and head.run_id == first["run_id"]
    _observe(store, first["snapshot_id"], head.run_id)
    cli = ["duration-stats", "--source-run", head.run_id, "--json"]
    stats = _command(capsys, cli)
    assert stats["parity"] == "ok" and len(stats["groups"]) == 9
    assert {
        (g["cls"], g["group_level"], g["team"], g["model"], g["crew"]) for g in stats["groups"]
    } == {
        (cls, level, team, model, crew)
        for cls in ("NC", "PU", "CI")
        for level, team, model, crew in (
            ("EXACT", "PROD-B", "9", 2),
            ("CLASS_TEAM", "PROD-B", None, None),
            ("CLASS", None, None, None),
        )
    }
    for group in stats["groups"]:
        assert {key: group[key] for key in SUMMARY} == SUMMARY
    metrics = _command(capsys, [*cli, "--episode", "UNION-DEMO"])["metrics"]
    assert [metrics[k] for k in ("active", "effort", "cycle")] == [
        "100.000000",
        "110.000000",
        "110.000000",
    ]
    assert metrics["voided"] == 1 and metrics["invalid"] == 0 and metrics["peak"] == 2
    assert len(metrics["islands"]) == 2
    ((start, end),) = metrics["gaps"]
    assert end - start == 10 * 60_000_000
    assert _command(capsys, [*cli, "--policy", stats["policy_id"]]) == stats
    mismatch = _command(capsys, [*cli, "--policy", "POL-" + "0" * 64], 2)
    assert mismatch["code"] == "POLICY_MISMATCH" and "groups" not in mismatch
    missing = _command(capsys, [*cli, "--episode", "DEMO-ABSENT"], 2)
    assert missing["code"] == "EPISODE_NOT_FOUND" and "metrics" not in missing
    with monkeypatch.context() as patch:
        patch.setattr(
            duration_cli, "load_settings", lambda: replace(cfg, scope_key=cfg.scope_key + " ")
        )
        outside = _command(capsys, cli, 3)
    assert outside["code"] == "SOURCE_RUN_UNAVAILABLE" and "groups" not in outside

    # Inject a real change after the write transaction and before the readback gate.
    save = Snapshots.insert_with_projections
    run_id = digest_id("RUN", (cfg.scope_key, "changed"))

    def corrupt(self, snapshot, rows, manifest):
        sid = save(self, snapshot, rows, manifest)
        assert snapshot.source_run_id == run_id
        _replace_elapsed(store, sid, 31)
        return sid

    with monkeypatch.context() as patch:
        patch.setattr(Snapshots, "insert_with_projections", corrupt)
        failed = _command(capsys, [*acquire, "changed"], 1)
    assert failed["code"] == DRIFT and repo.head(cfg.scope_key) == head
    assert failed["alert"] is True and failed["head_moved"] is False
    assert repo.read_run(run_id).status == "COMPLETE"
    assert all(g.code != DRIFT for g in repo.read_gaps(run_id))
    sid = Snapshots(store).for_run(run_id).id
    if sql:
        drifts = _sql_check(store, sid)
        assert sorted(drifts) == [
            ("STATISTIC_DIFFERS", level, "NC") for level in ("CLASS", "CLASS_TEAM", "EXACT")
        ]
    invalid = _command(capsys, ["duration-stats", "--source-run", run_id, "--json"], 2)
    assert invalid["code"] == DRIFT and invalid["parity"] == "drift"
    assert _command(capsys, [*acquire, "changed"], 1)["code"] == DRIFT
    assert repo.head(cfg.scope_key) == head
    assert _command(capsys, cli) == stats
    _replace_elapsed(store, sid, 30)
    recovered = _command(capsys, [*acquire, "changed"])
    assert recovered["replayed"] and recovered["outcome"] == "PROMOTED"
    assert recovered["snapshot_id"] == sid and repo.head(cfg.scope_key).run_id == run_id
    if sql:
        assert _sql_check(store, sid) == []
        report = {
            "groups": len(stats["groups"]),
            "parity": stats["parity"],
            "sample": {k: stats["groups"][0][k] for k in SUMMARY},
            "union_demo": {k: metrics[k] for k in ("active", "effort", "cycle", "voided", "invalid")},
            "drift": drifts,
            "acquire": failed["code"],
            "duration_stats": invalid["code"],
            "alert": failed["alert"],
            "head_unchanged": not failed["head_moved"],
            "replay": recovered["outcome"],
        }
        with capsys.disabled():
            print("A221 " + canonical_bytes(report).decode(), flush=True)


def test_voided_latest_episode_leaves_needed_group_unusable(store, monkeypatch, capsys):
    """A18, A224. Revisions replace older samples even when the replacement is excluded."""
    store, _ = _configure(store, monkeypatch)
    key = "DEMO-NC-30"
    if isinstance(store, FixtureStore):
        read = datasets.read_fixture

        def void_last(directory, spec):
            receipt, rows = read(directory, spec)
            if spec.name == "duration_episodes":
                (old,) = [row for row in rows if row["EPISODE_KEY"] == key]
                rows.append(dict(old, SOURCE_REVISION="2", STATUS="voided"))
            return receipt, rows

        monkeypatch.setattr(datasets, "read_fixture", void_last)
    else:
        table = store.resolve("focus_stage.DurationEpisode")
        with store.transaction() as cur:
            cur.execute(
                f"INSERT INTO {table} (EpisodeKey,SourceRevision,ReworkClass,Team,Model,ElapsedMinutes,"
                "PersonEffortMinutes,CycleMinutes,Status,Crew,CompletedAtUtc,SourceLabel,ObservedAtUtc) "
                "SELECT EpisodeKey,'2',ReworkClass,Team,Model,ElapsedMinutes,PersonEffortMinutes,"
                f"CycleMinutes,'voided',Crew,CompletedAtUtc,SourceLabel,ObservedAtUtc FROM {table} "
                "WHERE EpisodeKey=%s AND SourceRevision='1'",
                (key,),
            )
    try:
        cut = _command(capsys, ["acquire", "--idempotency-key", "voided"])
    finally:
        if isinstance(store, SqlStore):
            with store.transaction() as cur:
                cur.execute(f"DELETE FROM {table} WHERE EpisodeKey=%s AND SourceRevision='2'", (key,))
    stats = _command(capsys, ["duration-stats", "--source-run", cut["run_id"], "--json"], 2)
    assert stats["code"] == "DURATION_UNAVAILABLE" and stats["parity"] == "ok"
    assert len(stats["unusable_jobs"]) == 1
    nc = [g for g in stats["groups"] if g["cls"] == "NC"]
    assert len(nc) == 3
    for group in nc:
        assert group["raw_count"] == 30 and group["admitted_count"] == 29
        assert group["exclusions"] == {"STATUS_VOIDED": 1}
        assert not group["usable"] and group["scheduled_ticks"] is None
    assert Snapshots(store).projection_counts(cut["snapshot_id"])[EPISODES] == 90
