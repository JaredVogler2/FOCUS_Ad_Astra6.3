"""Pre-publication schedule, whole-census receipts and isolation of both purposes."""

from collections import Counter
from hashlib import sha256
from importlib import import_module
from types import SimpleNamespace

import pytest

from focus.cli import main
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.fixture_store import FixtureStore
from focus.data.plan_store import Plans
from focus.data.runtime_store import Workers
from focus.engine.max.optimizer.orchestrator import MaxOptimizer
from focus.validation.plan import GATE_CHECKS, REQUIRED_CHECKS


@pytest.fixture(scope="module")
def cut(tmp_path_factory):
    root = tmp_path_factory.mktemp("schedule")
    cfg = load_settings({"FOCUS_RUNTIME_DIR": str(root)})
    path = root / cfg.scenario_id
    snapshot, *_ = import_module("evidence.14.fleet_costs").load_cut(path, 6)
    return SimpleNamespace(root=root, snapshot=snapshot, plans=Plans(FixtureStore(path)))


@pytest.fixture
def schedule(cut, monkeypatch, capsys):
    monkeypatch.setenv("FOCUS_RUNTIME_DIR", str(cut.root))
    monkeypatch.setenv("FOCUS_ROLE", "app")

    def launch(purpose="EXECUTABLE", *flags, expect=0, policy=None, moves=2):
        code = main(
            [
                "schedule",
                "--source-run",
                cut.snapshot.source_run_id,
                "--purpose",
                purpose,
                "--policy",
                policy or cut.snapshot.policy_id,
                "--budget-seconds",
                "30",
                "--max-moves",
                str(moves),
                "--solver",
                "off",
                *flags,
            ]
        )
        result = strict_loads(capsys.readouterr().out.encode())
        assert code == expect, result.get("code")
        return result

    return launch


def read(cut, result):
    raw = cut.plans.read_candidate(cut.snapshot.scope, result["candidate_id"])
    assert "CND-" + sha256(raw).hexdigest() == result["candidate_id"]
    candidate = strict_loads(raw)
    assert candidate["receipt"]["worker_run_id"] == result["worker_run_id"]
    assert candidate["receipt"]["decision_digest"] == result["decision_digest"]
    return candidate


@pytest.mark.parametrize("purpose, known", [("EXECUTABLE", 4), ("FORECAST", 5)])
def test_a44_cli_schedule_reports_weights_complete_dispositions_and_costs(
    cut, schedule, purpose, known
):
    result = schedule(purpose)
    assert result["status"] == "ok" and result["proof"] == "HEURISTIC_NO_PROOF"
    assert result["global_optimality_proven"] is False and result["purpose"] == purpose
    assert {int(line) for line in result["weights"]} == set(cut.snapshot.census.lines)
    assert all(w["status"] == "WEIGHTED" for w in result["weights"].values())
    assert result["objective"]["rate_known"] == 6
    assert result["objective"]["cost_known"] == known
    assert result["objective"]["cost_steering"] == "partial"
    assert len(result["dispositions"]) == len(cut.snapshot.census.jobs)
    assert result["baseline_comparison"]["final_key"] == read(cut, result)["objective_key"]
    for line in result["aircraft_outcomes"]:
        cost = line["cost"]
        assert cost["daily_rate_cents"]["num"] > 0
        if line["completion"]["state"] == "UNKNOWN":
            assert cost["penalty_cents"] is None and cost["reason"] == "COMPLETION_UNKNOWN"
        else:
            assert cost["penalty_cents"] is not None
    if purpose == "FORECAST":
        assert result["objective"]["aircraft_without_finish"] == [1306]
        assert result["objective"]["finish_conditional"] > 0


def test_complete_inventory_and_truthful_receipt(cut, schedule):
    r = schedule()
    plan = read(cut, r)
    dispositions = plan["dispositions"]
    assert dispositions == r["dispositions"]
    assert len(dispositions) == r["jobs"] == 19
    assert {d["job"] for d in dispositions} == cut.snapshot.census.by_id.keys()
    assert Counter(d["disposition"] for d in dispositions) == r["disposition_counts"]
    assert sum(d["disposition"] == "BLOCKED" and bool(d["reason"]) for d in dispositions) == 7
    assert len(plan["assignments"]) == r["assignments"] and len(plan["duties"]) == r["duties"]
    assert plan["aircraft_outcomes"] == r["aircraft_outcomes"]
    assert r["validated"] >= 2 and r["validator_rejections"] == []
    assert not cut.plans.head(r["scope"], r["purpose"])


def test_final_candidate_passes_independent_duty_reconstruction(cut, schedule):
    r = schedule()
    assert read(cut, r)["duties"]
    for kind, ident, vid in [
        ("FINAL", r["candidate_id"], r["validation"]["id"]),
        *(("PATH", row["candidate_id"], row["validation_id"]) for row in r["path_validations"]),
    ]:
        check = cut.plans.validation(r["scope"], vid)
        assert check.valid and check.kind == kind and check.candidate_id == ident
        assert check.plan_sha == ident[4:]
        assert not check.violations and not check.required_skips
        assert set(check.coverage) == set(REQUIRED_CHECKS if kind == "FINAL" else GATE_CHECKS)
        assert all(check.check_counts[k] > 0 and check.coverage[k].required for k in GATE_CHECKS)
        if kind == "FINAL":
            assert check.coverage["E_COMMITMENT"].status == "VACUOUS"
            assert check.coverage["E_COMMITMENT"].reason
        path = strict_loads(cut.plans.read_candidate(r["scope"], ident))
        assert path["receipt"]["worker_run_id"] == r["worker_run_id"]


def test_forecast_labels_virtual_support_and_executable_excludes_it(cut, schedule):
    plans = {p: read(cut, schedule(p)) for p in ("EXECUTABLE", "FORECAST")}
    jobs = {canonical_bytes(j.key): k for k, j in cut.snapshot.census.by_id.items()}
    virtual = "VIRTUAL_SUPPORT_POOL"
    support = {
        jobs[canonical_bytes(a["phase"]["job"])]
        for a in plans["FORECAST"]["assignments"]
        if virtual in a["conditional_reasons"]
    }
    assert support
    executable = plans["EXECUTABLE"]
    assert not any(a["conditional_reasons"] for a in executable["assignments"])
    assert not support.intersection(
        jobs[canonical_bytes(a["phase"]["job"])] for a in executable["assignments"]
    )
    blocked = {
        r["job"] for r in executable["dispositions"] if r["reason"] == "SUPPORT_RESOURCE_UNAVAILABLE"
    }
    assert support <= blocked


def test_a79_forecast_failure_does_not_touch_executable(cut, schedule, monkeypatch):
    executable = schedule()
    before = read(cut, executable)
    scope = executable["scope"]
    valid = cut.plans.validation(scope, executable["validation"]["id"])
    decode = MaxOptimizer.decode
    attempted = []

    def fault(self, *args, **kwargs):
        attempted.append(self.ctx.purpose)
        if len(attempted) == 3:
            raise RuntimeError("synthetic forecast interrupted mid-search")
        return decode(self, *args, **kwargs)

    monkeypatch.setattr(MaxOptimizer, "decode", fault)
    assert schedule("FORECAST", expect=1)["code"] == "COMMAND_FAILED"
    assert attempted == ["FORECAST"] * 3
    assert read(cut, executable) == before
    assert valid.valid and cut.plans.validation(scope, valid.id) == valid
    assert not cut.plans.head(scope, "FORECAST") and not cut.plans.head(scope, "EXECUTABLE")


def test_same_source_replay_separates_worker_evidence_from_scheduling_decisions(cut, schedule):
    a, b = schedule(moves=0), schedule(moves=0)
    assert a["decision_digest"] == b["decision_digest"]
    assert a["worker_run_id"] != b["worker_run_id"]
    assert a["candidate_id"] != b["candidate_id"]
    assert read(cut, a)["assignments"] == read(cut, b)["assignments"]
    assert {x["candidate_id"] for x in a["path_validations"]}.isdisjoint(
        x["candidate_id"] for x in b["path_validations"]
    )


def test_worker_cancel_before_planning_stores_no_candidate(schedule, monkeypatch):
    claim = Workers.claim

    def stop(self, scope, run_id, **kwargs):
        lease = claim(self, scope, run_id, **kwargs)
        self.request_cancel(run_id, self.clock.now(), scope_key=scope, requested_by=None)
        return lease

    monkeypatch.setattr(Workers, "claim", stop)
    monkeypatch.setattr(Plans, "put_candidate", lambda *a: pytest.fail("saved cancelled plan"))
    result = schedule(expect=1)
    assert result["status"] == "blocked" and result["code"] == "CANCELLED"


def test_scheduler_rejects_wrong_role_policy_and_rebuilds_without_a_prior_plan(schedule, monkeypatch):
    assert schedule(policy="POL-" + "0" * 64, expect=1)["code"] == "POLICY_MISMATCH"
    result = schedule("FORECAST", "--planning", "repair")
    assert result["mode"] == "FULL_SOLVE" and result["validation"]["valid"]
    assert result["planning"]["requested"] == "repair"
    assert result["planning"]["reason"] == "REPAIR_NO_INCUMBENT"
    monkeypatch.setenv("FOCUS_ROLE", "source")
    assert schedule(expect=3)["code"] == "APP_ROLE_REQUIRED"
