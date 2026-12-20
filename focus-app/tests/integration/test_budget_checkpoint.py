"""Interrupt real demo solves and verify the journal never upgrades an incomplete study."""

import sqlite3
from contextlib import closing
from copy import deepcopy
from unittest.mock import Mock

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.simulation import budget_study as study
from focus.simulation.budget_checkpoint import check_row, checkpoint
from tools.search_budget_study import main


@pytest.fixture
def args(tmp_path, monkeypatch):
    # The product CLI requires a clean checkout. Run this test even in an edit tree.
    source = study.provenance()
    source.update(dirty=False, commit="a" * 40)
    monkeypatch.setattr(study, "provenance", lambda: source)
    monkeypatch.setenv("PYTHONHASHSEED", "42")
    return {
        "fleets": [study.Fleet("demo")],
        "purposes": study.PURPOSES,
        "budgets": (30,),
        "moves": (0, 1),
        "repairs": (0,),
        "rates": "owner",
        "checkpoint_path": tmp_path / "journal.sqlite",
    }


def test_failed_second_solve_rebinds_same_cut_and_skips_only_finished_cells(args, monkeypatch):
    measured = []
    solve = study.measure
    proposal = Mock(wraps=study.doubling_rule)
    monkeypatch.setattr(study, "doubling_rule", proposal)

    def measure(snap, fleet, *trial):
        measured.append(trial)
        if len(measured) == 2:
            raise RuntimeError("private detail")
        return solve(snap, fleet, *trial)

    monkeypatch.setattr(study, "measure", measure)
    with pytest.raises(RuntimeError):
        study.study(**args)
    proposal.assert_not_called()
    raw = args["checkpoint_path"].read_bytes()
    assert b"private detail" not in raw
    with closing(sqlite3.connect(args["checkpoint_path"])) as db:
        events = [strict_loads(row[0]) for row in db.execute("select data from events order by seq")]
    assert [e["kind"] for e in events] == ["start", "cut", "result", "failure"]
    report = study.study(**args)
    assert report["runs"][0] == events[2]["row"]
    assert len(report["fleets"][0]["acquisition_replay_ms"]) == 2
    assert len(measured) == 5 and measured[1] == measured[2] and len(set(measured)) == 4
    assert [s["state"] for s in report["checkpoint"]["sessions"]] == ["FAILED", "COMPLETE"]
    assert report["checkpoint"]["completed_cells"] == report["checkpoint"]["required_cells"] == 4
    assert report["elapsed_ms"] == sum(s["observed_ms"] for s in report["checkpoint"]["sessions"])
    assert report["decision"]["authority"] == "open_decision"
    proposal.assert_called_once()
    monkeypatch.setattr(study, "study_cut", lambda *a, **kw: pytest.fail("completed fleet read again"))
    repeated = study.study(**args)
    assert repeated["runs"] == report["runs"]
    assert len(measured) == 5


def test_different_cut_cannot_replace_history_after_interruption(args, monkeypatch):
    measure = study.measure
    monkeypatch.setattr(study, "measure", Mock(side_effect=KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        study.study(**args)
    real_cut = study.study_cut

    def changed(fleet, rates, **kw):
        return real_cut(fleet, "flat", **kw)

    monkeypatch.setattr(study, "study_cut", changed)
    with pytest.raises(ValueError, match="STUDY_CHECKPOINT_MISMATCH"):
        study.study(**args)
    assert study.measure.call_count == 1
    monkeypatch.setattr(study, "study_cut", real_cut)
    monkeypatch.setattr(study, "measure", measure)
    report = study.study(**args)
    assert [e["state"] for e in report["checkpoint"]["sessions"]] == ["FAILED", "FAILED", "COMPLETE"]
    assert report["rates"].startswith("airline")


def test_different_profile_seed_or_configuration_never_reuses_results(args, monkeypatch):
    monkeypatch.setattr(study, "study_cut", Mock(side_effect=InterruptedError))
    with pytest.raises(InterruptedError):
        study.study(**args)
    for key, value in (
        ("moves", (0,)),
        ("repairs", (1,)),
        ("rates", "flat"),
        ("budgets", (60,)),
        ("purposes", ("EXECUTABLE",)),
        ("fleets", [study.Fleet("demo", 88)]),
    ):
        with pytest.raises(ValueError, match="STUDY_CHECKPOINT_MISMATCH"):
            study.study(**{**args, key: value})
    monkeypatch.setenv("PYTHONHASHSEED", "43")
    with pytest.raises(ValueError, match="STUDY_CHECKPOINT_MISMATCH"):
        study.study(**args)
    monkeypatch.setenv("PYTHONHASHSEED", "42")
    study.provenance()["commit"] = "b" * 40
    with pytest.raises(ValueError, match="STUDY_CHECKPOINT_MISMATCH"):
        study.study(**args)
    study.provenance()["dirty"] = True
    with pytest.raises(ValueError, match="STUDY_CLEAN_REFERENCE_REQUIRED"):
        study.study(**args)
    assert study.study_cut.call_count == 1


@pytest.mark.parametrize(
    "damage",
    [
        "DELETE FROM events WHERE seq=2",
        "DELETE FROM events WHERE seq=(SELECT max(seq) FROM events)",
        "UPDATE events SET data=x'7b7d' WHERE seq=1",
        "UPDATE binding SET head='other'",
        "UPDATE events SET sha='other' WHERE seq=2",
    ],
)
def test_missing_interior_tail_or_changed_receipt_is_fatal(args, monkeypatch, damage):
    monkeypatch.setattr(study, "study_cut", Mock(side_effect=InterruptedError))
    with pytest.raises(InterruptedError):
        study.study(**args)
    with closing(sqlite3.connect(args["checkpoint_path"])) as db, db:
        db.execute(damage)
    with pytest.raises(ValueError, match="STUDY_CHECKPOINT_MISMATCH"):
        study.study(**args)
    assert study.study_cut.call_count == 1


def test_exclusive_writer_stays_locked_until_close_and_cannot_finish_early(tmp_path):
    path = tmp_path / "local.sqlite"
    params = (path, {"dirty": False, "commit": "c" * 40}, {}, [("demo", 1, "EXECUTABLE", 30, 1, 0)])
    with checkpoint(*params) as first:
        with pytest.raises(ValueError, match="STUDY_CHECKPOINT_UNAVAILABLE"), checkpoint(*params):
            pytest.fail("Concurrent writer")
        with pytest.raises(ValueError, match="STUDY_CHECKPOINT_MISMATCH"):
            first.finish()
    with checkpoint(*params) as recovered:
        assert recovered.sessions[0]["state"] == "INTERRUPTED"


def test_saved_result_cannot_claim_coverage_or_repeatability_by_changing_a_field(args):
    command = dict(args, purposes=("EXECUTABLE",), moves=(0,))
    report = study.study(**command)
    row = report["runs"][0]
    key = ("demo", study.SEED, "EXECUTABLE", 30, 0, 0)
    for name, value in (
        ("violations", 1),
        ("required_skips", 1),
        ("valid", False),
        ("inventory_complete", False),
        ("snapshot_id", "other"),
        ("global_optimality_proven", True),
        ("load_ms", -1),
        ("step_ms", 0),
        ("max_moves", 1),
        ("jobs", 0),
        ("stop_reason", "DEADLINE"),
        ("validated_candidates", 1),
        ("validation_id", "VAL-" + "f" * 64),
        ("candidate_id", "CND-" + "a" * 64),
        ("check_counts", {**row["check_counts"], "V1": 0}),
    ):
        bad = deepcopy(row)
        bad[name] = value
        with pytest.raises(ValueError, match="STUDY_CHECKPOINT_MISMATCH"):
            check_row(bad, report["fleets"][0], key)


def test_private_report_and_journal_are_distinct_and_cli_never_overwrites(args, tmp_path):
    path = args["checkpoint_path"]
    out = tmp_path / "report.json"
    cmd = ["--fleets", "demo", "--moves", "0", "--budgets", "30", "--checkpoint", str(path)]
    for other in (["--out", str(path)], ["--workers", "2", "--out", str(out)]):
        with pytest.raises(SystemExit) as exc:
            main(cmd + other)
        assert exc.value.code == 2 and not out.exists() and not path.exists()
    assert main(cmd + ["--out", str(out)]) == 0
    original = out.read_bytes()
    report = strict_loads(original)
    assert original == canonical_bytes(report) and len(report["runs"]) == 2
    with pytest.raises(SystemExit):
        main(cmd + ["--out", str(out)])
    assert original == out.read_bytes()


@pytest.mark.parametrize(
    "value", ["unrelated-text", "4294967296", "-1", pytest.param("9" * 5000, id="overlong")]
)
def test_malformed_runtime_seed_cannot_enter_a_journal(args, monkeypatch, value):
    monkeypatch.setenv("PYTHONHASHSEED", value)
    with pytest.raises(ValueError, match="^INVALID_BENCHMARK_HASH_SEED$"):
        study.study(**args)
    assert not args["checkpoint_path"].exists()


@pytest.mark.parametrize("seed", [None, "random", "0", "42", "4294967295"])
def test_declared_seed_is_provenance_only(seed, monkeypatch):
    from focus.config import benchmark_hash_seed, load_settings

    before = load_settings({})
    if seed is None:
        monkeypatch.delenv("PYTHONHASHSEED", raising=False)
    else:
        monkeypatch.setenv("PYTHONHASHSEED", seed)
    assert benchmark_hash_seed() == seed
    assert load_settings({}) == before
