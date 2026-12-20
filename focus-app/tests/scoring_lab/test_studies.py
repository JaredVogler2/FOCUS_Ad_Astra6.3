"""Hand-computed controls and immutable simulator evidence."""

import json
from contextlib import closing
from pathlib import Path

import pytest

from focus.sim.db import SCHEMA_VERSION, open_db
from focus.sim.traits import FloorSpec, mixed_assignment, stream, trait_by_name
from tests.simulation_fixtures import simulate_pair, simulation_pair  # noqa: F401
from tools import calibrate_scores
from tools.scoring_lab.__main__ import main
from tools.scoring_lab.archetypes import CAUSES, assignments
from tools.scoring_lab.best_response import equilibrium_specs, idle_threshold
from tools.scoring_lab.decision import DEFAULTS, select
from tools.scoring_lab.experiments import facts_sha, load_spec
from tools.scoring_lab.facts import grading, read_sim
from tools.scoring_lab.harm import blocked_minutes, rework_imposed
from tools.scoring_lab.metrics import _diff, harm_metrics, independence
from tools.scoring_lab.report import private_path
from tools.scoring_lab.stats import bootstrap, holm, paired, sample_size


def _synthetic_db(path):
    with closing(open_db(path)) as con:
        con.execute(
            "insert into sim_run(run_id,schema_version,status,synthetic,scope,policy_sha) "
            "values('run',?,'COMPLETE',1,'scope',?)",
            (SCHEMA_VERSION, grading().semantic_sha),
        )
        con.execute("""insert into sim_shift(shift_id,production_day,shift_number,cutoff,start) values(
            'shift','2026-10-26',1,'2026-10-26T09:40:00Z','2026-10-26T10:00:00Z')""")
        con.execute("""insert into plan_run(plan_id,shift_id,valid,violations,required_skips,finalized_at) values(
            'p','shift',1,0,0,'2026-10-26T09:58:00Z')""")
        stored = {
            "B0": "400/1",
            "B": "400/1",
            "D": "400/1",
            "E": "0/1",
            "Cp": "300/1",
            "U": "0/1",
            "Uc": "0/1",
            "O": "0/1",
        }
        con.execute(
            """insert into perf_team_shift values(
            'team','shift','2026-10-26',1,8,'800',?,'demonstration','75.0',?,'{}','TB0',
            '0','300','0',0,0,'300','0',NULL,'goal','p')""",
            (json.dumps(stored), grading().semantic_sha),
        )
        for key, status, minutes in (("a", "EARNED", 300), ("b", "MISSED", 100)):
            con.execute(
                """insert into perf_unit values(
              'team','shift',?,1,?,'PLAN',?,0,0,'[]',0,'planned',?,0,?,'[]','goal')""",
                (key, str(minutes), status, "QUALITY_OR_SAFETY_STOP" if key == "b" else None, key),
            )
        con.execute("insert into exec_defect values('team','shift','b','STOPPED',NULL,NULL,'NCR:1')")
        con.commit()


def test_cli_freezes_selected_grading_before_scheduling(monkeypatch, tmp_path):
    from focus.sim import runner

    selected = []

    def capture(db, **kwargs):
        selected.append(kwargs["grading_policy_id"])
        return {"repeatable": True}

    monkeypatch.setattr(runner, "simulate", capture)
    db = ["--db", str(tmp_path / "study.db")]
    runner.main(db)
    runner.main([*db, "--grading-policy-id", "grading-demo-v1"])
    assert selected == [None, "grading-demo-v1"]
    with pytest.raises(SystemExit):
        runner.main([*db, "--grading-policy-id", "unknown"])
    assert len(selected) == 2


def test_simulation_deterministic(tmp_path):
    first, second = simulate_pair(tmp_path, grading_policy_id=grading().policy_key)
    assert facts_sha(first) == facts_sha(second)
    assert len(list(read_sim(first))) == 42
    before = first.read_bytes()
    assert calibrate_scores.main(["sim", str(first), "--out", str(tmp_path)]) == 0
    data = json.loads((tmp_path / "calibration.json").read_bytes())
    assert data["grading_policy_id"] == grading().policy_id
    assert data["team_shifts"] == 42 and data["synthetic"]
    assert len(data["weight_grid"]) == 6
    assert before == first.read_bytes()


def test_current_simulation_calibrates_separately(simulation_pair, tmp_path):  # noqa: F811
    from focus.config import load_settings
    from focus.policy import load_policy_set

    with pytest.raises(ValueError, match="MIXED_POLICY"):
        facts_sha(simulation_pair[0])
    assert calibrate_scores.main(["sim", str(simulation_pair[0]), "--out", str(tmp_path)]) == 0
    data = json.loads((tmp_path / "calibration.json").read_bytes())
    current = load_policy_set(load_settings({})).grading
    assert data["grading_policy_id"] == current.policy_id
    assert data["grading_policy_sha"] == current.semantic_sha != grading().semantic_sha
    assert data["team_shifts"] == 42


@pytest.mark.parametrize(
    "statement",
    (
        "UPDATE sim_run SET policy_sha='wrong'",
        "UPDATE perf_team_shift SET policy_sha='wrong'",
        "INSERT INTO plan_goal(goal_id,grading_policy_id) VALUES ('goal','wrong')",
    ),
)
def test_rejects_mixed_physical_policy_bindings(tmp_path, statement):
    import sqlite3

    db = tmp_path / "mixed.db"
    _synthetic_db(db)
    with closing(sqlite3.connect(db)) as con:
        assert con.execute(statement).rowcount
        con.commit()
    for calibration in (True, False):
        with pytest.raises(ValueError, match="MIXED_POLICY"):
            list(read_sim(db, calibration=calibration))


def test_fixture_reader_calibration_is_exact_and_read_only(tmp_path):
    a, b = tmp_path / "a.db", tmp_path / "b.db"
    _synthetic_db(a)
    _synthetic_db(b)
    import sqlite3

    from tools.scoring_lab.calibration import _aggregate
    from tools.scoring_lab.facts import _team_rows

    # This hand calculation has no FINAL, so only exercise its arithmetic in isolation.
    before = a.read_bytes()
    rows = []
    for fixture in (a, b):
        with closing(sqlite3.connect(fixture)) as db:
            db.row_factory = sqlite3.Row
            (row,) = _team_rows(db, "scope", grading())
            rows.append(row)
        with pytest.raises(ValueError, match="UNVALIDATED_SIMULATION"):
            facts_sha(fixture)
    assert rows[0] == rows[1]
    assert row.units[-1].evidence == ("NCR:1",)
    assert row.planned_cut_lead == 20 and row.late_plan is False
    data = _aggregate([row], 20, None, False)
    assert data["grading_policy_id"] == grading().policy_id
    assert data["team_shifts"] == 1 and data["synthetic"]
    assert len(data["weight_grid"]) == 6 and str(data["by_shift_number"]["1"]["value"]) == "75.0"
    out = tmp_path / "calibration"
    with pytest.raises(SystemExit) as blocked:
        calibrate_scores.main(["sim", str(a), "--out", str(out), "--lead", "20"])
    assert blocked.value.code == 2 and not out.exists()
    assert before == a.read_bytes()


def test_harm_attribution_hand_case():
    waits = [
        {"team": a, "blocking_team": b, "person_minutes": n, "root_cause": cause}
        for a, b, n, cause in [
            ("A", "B", 20, "TEAM"),
            ("C", "B", 15, "TEAM"),
            ("B", "A", 100, "EXTERNAL"),
            ("C", "C", 40, "TEAM"),
        ]
    ]
    assert blocked_minutes(waits) == {"B": 35}
    assert rework_imposed([{"origin_team": "C", "rework_spm": 45}]) == {"C": 45}


def test_metrics_hand_computed():
    records = []
    for seed in range(3):
        for arm, score, cost in [("TB0", 99, 1000000), ("TB3", 95, 1200000), ("TB11", 97, 1100000)]:
            records.append(
                {
                    "team": "A",
                    "week": 1,
                    "pair": seed,
                    "designated": True,
                    "arm": arm,
                    "score": score,
                    "cost": cost,
                    "blocked": 0,
                    "D": 500,
                }
            )
    result = harm_metrics(records)
    assert result["M1"] == pytest.approx(-1)
    assert result["M2"] == 0 and result["PR"] == 1
    assert result["M3"] == {"TB3": 2, "TB11": 2}
    assert _diff(records, "TB3", absolute=True)["mean"] == 4
    assert _diff(records, "TB11")["mean"] == -2
    assert (
        idle_threshold(
            {"score": 99, "effort": 1, "hard": 0, "xp": 10},
            {"score": 98, "effort": 0.5, "hard": 0, "xp": 0},
        )
        == 2
    )
    assert independence(
        [{"archetype": "TB0", "size": i, "B0": i, "available": 5, "score": i} for i in range(1, 6)]
    ) == {"size": 1.0, "load": 1.0}


def test_bootstrap_reproducible():
    data = [10, 12, 48, 50, 52]
    assert bootstrap(data, seed=30) == bootstrap(data, seed=30)
    assert paired(data, [0] * 5)["mean"] == pytest.approx(34.4)
    assert bootstrap(data, clusters=["X", "X", "Y", "Y", "Y"])["clusters"] == 2
    assert holm({"A": 0.02, "B": 0.05}) == {"A": 0.04, "B": 0.05}
    assert sample_size() == 30


def test_decision_rules():
    ref = {
        "candidate": "SC0",
        "environment": "TAX10-hold-none",
        "axioms": True,
        "minimum_arm": 30,
        "M8": 0,
        "M8_interval": {"mean": 0, "count": 30, "complete": True, "exposed": True},
        "M5": dict.fromkeys(CAUSES, 0),
        "M2": 0,
        "M1": -0.6,
        "ic_skip": True,
        "band": 1,
        "power": 0.95,
        "size": 0.1,
        "load": 0.15,
        "pilot_agreement": 0.91,
    }
    proposal = dict(
        ref, candidate="SC2-3/10", M1=-0.8, no_gate_worse=True, better_fleets=2, holdout_confirmed=True
    )
    assert select([ref, proposal])["recommendation"] == "SC2-3/10"
    for changes in (
        {"M8": 0.1},
        {"M8_interval": None},
        {"minimum_arm": 29},
        {"M5": {}},
        {"pilot_agreement": 0.90},
        {"ic_skip": False},
        {"M1": -0.5},
        {"holdout_confirmed": False},
        {"load": 0.21},
        {"diagnostic": True},
    ):
        assert select([ref, dict(proposal, **changes)])["recommendation"] == "SC0"


def test_private_outputs_outside_repo(tmp_path, monkeypatch):
    monkeypatch.setenv("FOCUS_LAB_PRIVATE_DIR", str(tmp_path))
    assert private_path(tmp_path / "reports") == tmp_path / "reports"
    repo = Path(__file__).resolve().parents[2]
    with pytest.raises(ValueError, match="PRIVATE_OUTPUT_REQUIRED"):
        private_path(repo / "reports")
    assert main(["pilot-week", "--week", "2027-W05", "--ratings", "r.csv", "--out", str(repo)]) == 1


def test_random_streams_independent():
    run1 = stream(9, "duration", "BS").random()
    for _ in range(10):
        stream(9, "absence", "other").random()
    assert run1 == stream(9, "duration", "BS").random()
    assert run1 != stream(9, "duration", "AN").random()


def test_traits_off_changes_nothing():
    assert FloorSpec().typical() == trait_by_name("TB12")
    assert FloorSpec().defect_found == 0


def test_archetype_sanity():
    assert trait_by_name("TB2").skip_share == 0.27
    assert trait_by_name("TB3").skip_selector == "GATING"
    assert trait_by_name("TB4").oos_work == 0.5
    assert trait_by_name("TB8").quality_stop == 0
    sizes = {str(i): i for i in range(1, 13)}
    result = mixed_assignment(sizes, range(5), 10)
    assert {t.name for t in result.values()} == {f"TB{i}" for i in range(13)}
    assert result == mixed_assignment(sizes, range(5), 10)
    spec = load_spec(DEFAULTS.parent / "specs/ex2_twins.yaml")
    assert sum(len(list(assignments(spec, sizes, seed, 101))) for seed in spec["seeds"]) == 65


def test_equilibrium_requires_supported_profiles_and_assigns_all_teams():
    rows = [
        {
            "candidate": "SC0",
            "environment": "TAX8-nohold-none",
            "lambda": cost,
            "gamma": 0,
            "kappa": 0,
            "tercile": i,
            "best": arm,
            "exploratory": False,
        }
        for cost in [0, 5]
        for i, arm in enumerate(["TB0", "TB1", "TB2"])
    ]
    (spec,) = equilibrium_specs(rows)
    assert len(spec["cases"]) == 2
    sizes = {str(i): i for i in range(12)}
    ((arm, strategy, designated, disruptions),) = assignments(spec, sizes, 1, 101)
    assert arm == "TB0-TB1-TB2" and not designated and not disruptions
    assert [strategy[t].name for t in sizes] == ["TB0"] * 4 + ["TB1"] * 4 + ["TB2"] * 4
    assert not list(equilibrium_specs(rows[:2]))
    assert not list(equilibrium_specs([{**r, "exploratory": True} for r in rows]))
    assert not list(equilibrium_specs([{**r, "best": "TB0"} for r in rows]))
