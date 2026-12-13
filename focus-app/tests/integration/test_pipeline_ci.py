"""Check both CI entry points without provisioning a runner, SQL or a schedule."""

import re
import subprocess
from pathlib import Path

import pytest
import yaml

from focus import pipeline_cli
from focus.config import load_settings
from focus.orchestration import EVALUATE_STEPS, PLAN_STEPS

ROOT = Path(__file__).resolve().parents[2]
WRAPPER = ROOT / "ops/pipeline_role.sh"
LIVE = ROOT / ".github/workflows/live-pipeline.yml"
GITLAB = yaml.safe_load((ROOT / ".gitlab-ci.yml").read_text())
GITHUB = yaml.safe_load(LIVE.read_text())
PAIRS = {"schedule": "executable", "forecast": "forecast"}


def test_verification_uses_only_synthetic_data():
    github = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    jobs = {
        "lint_imports",
        "schema",
        "sql_server",
        "actionlint",
        "fixture_pipeline",
        "unit_integration",
    }
    assert jobs <= github["jobs"].keys() and jobs <= GITLAB.keys()
    season = "bash evidence/25/verify_sql.sh"
    assert season in github["jobs"]["sql_server"]["steps"][-1]["run"]
    assert season in GITLAB["sql_server"]["script"]
    assert set(github["on"]) == {"push", "pull_request"}
    assert GITLAB[".verification"]["rules"] == [{"if": '$CI_PIPELINE_SOURCE != "schedule"'}]
    assert GITLAB["fixture_pipeline"]["extends"] == ".verification"
    script = GITLAB["fixture_pipeline"]["script"][0]
    assert script.strip() == github["jobs"]["fixture_pipeline"]["steps"][-1]["run"].strip()
    assert 'FOCUS_RUNTIME_DIR="$(mktemp -d)"' in script
    assert "demo-bootstrap --scenario manufacturing_demo --reset" in script
    assert "pipeline --key ci --role all" in script and "pipeline --key ci --status" in script
    assert "FOCUS_ROLE=retention python -m focus.cli retention --kind ALL --apply" in script
    version = re.search(r"playwright==([\d.]+)", (ROOT / "requirements.lock").read_text())[1]
    assert f":v{version}-" in GITLAB["ui"]["image"] == github["jobs"]["ui"]["container"]
    for job in github["jobs"].values():
        assert "environment" not in job and "self-hosted" not in job["runs-on"]
    parent = ROOT.parent / ".github/workflows/live-pipeline.yml"
    if (ROOT.parent / ".github/workflows/focus-app-ci.yml").exists():
        assert parent.read_bytes() == LIVE.read_bytes()


def test_dependency_producer_smoke_uses_fixed_local_inputs(tmp_path):
    import json
    import os
    import sys

    job = GITLAB["producer_imports"]
    assert job["extends"] == ".verification"
    script = job["script"][-1]
    assert "--query" not in script and "--input-jsonl evidence/30/pnet_export/pairs.jsonl" in script
    assert "--confirmation evidence/30/pnet_reuse/confirmation.json" in script
    result = subprocess.run(
        ["sh", "-ec", script],
        cwd=ROOT,
        capture_output=True,
        check=True,
        timeout=30,
        env={
            "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"],
            "TMPDIR": str(tmp_path),
        },
    )
    exported, prepared, checked = map(json.loads, result.stdout.splitlines())
    assert exported["rows"] == 4 and prepared["binding_sha"] in script
    assert prepared["approved_stage_receipt"] is checked["approved_stage_receipt"] is False
    marker = checked["pnet_generation"]
    assert marker["content_sha"] == exported["content_sha"]
    assert marker["manifest_sha"] == exported["manifest_sha"]
    assert marker["confirmed_at_utc"] == "2026-10-26T17:40:00Z"


def test_nonproduction_requires_explicit_opt_in_and_role_boundaries():
    assert set(GITHUB["on"]) == {"workflow_dispatch"}
    assert GITHUB["permissions"] == {"contents": "read"}
    assert GITHUB["concurrency"] == {
        "group": "focus-${{ vars.FOCUS_SCOPE_KEY }}",
        "cancel-in-progress": False,
    }
    assert GITLAB[".nonproduction"]["resource_group"] == "focus-$ASTRA_SCOPE_LOCK"
    assert "FOCUS_SIGN_KEY_REF" not in LIVE.read_text()
    assert "FOCUS_SIGN_KEY_REF" not in (ROOT / ".gitlab-ci.yml").read_text()
    roles = {spec.name: spec.role for spec in PLAN_STEPS + EVALUATE_STEPS}
    roles.update(stage_sql="staging", late_risk="app")
    seen = set()
    for name, gh in GITHUB["jobs"].items():
        gl = GITLAB[name]
        rule = gl["rules"][0]
        assert gl["extends"] == ".nonproduction" and "when" not in gl
        for token in ("schedule", "CI_COMMIT_REF_PROTECTED", "CI_DEFAULT_BRANCH", "owner-enabled"):
            assert token in rule["if"]
        for token in ("github.ref_protected", "default_branch", "owner-enabled", "FOCUS_SCOPE_KEY"):
            assert token in gh["if"]
        assert gh.get("needs", []) == gl["needs"]
        assert all(
            GITLAB["stages"].index(GITLAB[before]["stage"]) < GITLAB["stages"].index(gl["stage"])
            for before in gl["needs"]
        )
        assert "self-hosted" in gh["runs-on"] and gl["tags"][0] in gh["runs-on"]
        prefix = "bash ops/pipeline_role.sh "
        assert gl["script"] == [
            cmd for cmd in gh["steps"][-1]["run"].splitlines() if cmd.startswith(prefix)
        ]
        if name in PAIRS:
            purpose = PAIRS[name]
            assert gl["script"] == [f"{prefix}schedule_{purpose} --through-validation"]
            steps = (f"schedule_{purpose}", f"validate_{purpose}")
        else:
            steps = [cmd.removeprefix(prefix) for cmd in gl["script"]]
        for step in steps:
            assert step not in seen
            seen.add(step)
            role = roles[step]
            assert gh["environment"] == gl["environment"]["name"] == "focus-" + role
            if role == "signer":
                assert rule["when"] == "manual" and rule["allow_failure"] is False
            if role == "evaluator":
                assert gl["allow_failure"] == {"exit_codes": [3]}
            if role == "app":
                assert gl["tags"] == ["focus-scheduler"]
    assert seen == roles.keys()
    assert GITLAB["forecast"]["rules"][0]["when"] == "always"
    assert "needs.source.result == 'success'" in GITHUB["jobs"]["forecast"]["if"]
    assert GITLAB["late_risk"]["needs"] == []
    assert GITLAB["late_risk"]["resource_group"] != GITLAB[".nonproduction"]["resource_group"]


def _run(env, step="schedule_executable", *options):
    return subprocess.run(
        ["/bin/bash", str(WRAPPER), step, *options],
        check=False,
        env=env,
        capture_output=True,
        text=True,
        timeout=5,
    )


@pytest.fixture
def runner(tmp_path):
    # An empty environment and a stub Python executable preclude live requests.
    stub = tmp_path / "python"
    stub.write_text('#!/bin/bash\nprintf "%s %s\\n" "$FOCUS_ROLE" "$*" >> "$CAPTURE"\n')
    stub.chmod(0o700)
    return {
        "PATH": str(tmp_path),
        "CAPTURE": str(tmp_path / "invocations"),
        "ASTRA_NONPRODUCTION": "owner-enabled",
        "ASTRA_ISOLATED_RUNNER": "nonproduction",
        "ASTRA_INSTALLED_REVISION": "c" * 40,
        "ASTRA_RUNNER_ROLE": "app",
        "GITLAB_CI": "true",
        "CI_COMMIT_REF_PROTECTED": "true",
        "CI_COMMIT_SHA": "c" * 40,
        "CI_COMMIT_BRANCH": "main",
        "CI_DEFAULT_BRANCH": "main",
        "CI_PIPELINE_SOURCE": "schedule",
        "CI_PIPELINE_ID": "145",
        "FOCUS_MODE": "live",
        "FOCUS_SQL_DATABASE": "FOCUS_VERIFY",
        "FOCUS_SCOPE_KEY": "SITE=DEMO;PROGRAM=787",
        "FOCUS_PIPELINE_PART": "plan",
    }


@pytest.mark.parametrize(
    "overrides,code",
    [
        ({"ASTRA_NONPRODUCTION": ""}, "NONPRODUCTION_AUTHORIZATION_REQUIRED"),
        ({"CI_COMMIT_REF_PROTECTED": "false"}, "UNPROTECTED_CODE_REF"),
        ({"CI_PIPELINE_SOURCE": "push"}, "UNPROTECTED_CODE_REF"),
        ({"ASTRA_INSTALLED_REVISION": "a" * 40}, "RUNNER_REVISION_MISMATCH"),
        ({"FOCUS_SQL_DATABASE": "SHARED"}, "ISOLATED_TARGET_REQUIRED"),
        ({"FOCUS_AUTO_ACCEPT": "true"}, "ISOLATED_TARGET_REQUIRED"),
        ({"FOCUS_SIGN_KEY_REF": "misplaced"}, "ROLE_MISMATCH"),
        ({"ASTRA_RUNNER_ROLE": "signer"}, "ROLE_MISMATCH"),
        ({"FOCUS_PIPELINE_PART": "evaluate"}, "STEP_PART_MISMATCH"),
    ],
)
@pytest.mark.parametrize("options", [(), ("--through-validation",)])
def test_wrapper_fails_before_starting_process(runner, overrides, code, options):
    result = _run(runner | overrides, "schedule_executable", *options)
    assert result.returncode == 1 and result.stderr.strip() == code
    assert not Path(runner["CAPTURE"]).exists()


def test_wrapper_invokes_only_assigned_step_and_preserves_key_across_retries(runner):
    for _ in range(2):
        result = _run(runner)
        assert result.returncode == 0, result.stderr
    lines = Path(runner["CAPTURE"]).read_text().splitlines()
    assert len(lines) == 6 and lines[:3] == lines[3:]
    assert lines[1].endswith("preflight --role app")
    assert lines[2] == (
        "app -I -m focus.cli pipeline --key gitlab-145 --part plan --role app "
        "--step schedule_executable"
    )


@pytest.mark.parametrize("purpose", PAIRS.values())
def test_pair_uses_one_app_worker_and_preserves_single_step_recovery(runner, purpose):
    for _ in range(2):
        assert _run(runner, f"schedule_{purpose}", "--through-validation").returncode == 0
    assert _run(runner, f"validate_{purpose}").returncode == 0
    lines = Path(runner["CAPTURE"]).read_text().splitlines()
    assert len(lines) == 9 and lines[:3] == lines[3:6]
    assert lines[1] == lines[7] == "app -I -m focus.cli preflight --role app"
    prefix = "app -I -m focus.cli pipeline --key gitlab-145 --part plan --role app --step "
    assert lines[2] == prefix + f"schedule_{purpose} --through-validation"
    assert lines[8] == prefix + f"validate_{purpose}"


@pytest.mark.parametrize(
    "args",
    [
        ("schedule_executable", "--step", "project_executable"),
        ("schedule_forecast", "--through-validation", "--through-validation"),
        ("schedule_executable", "--unknown"),
        ("schedule_other", "--through-validation"),
        ("validate_forecast", "--through-validation"),
        ("late_risk", "--through-validation"),
        ("stage_sql", "--through-validation"),
        ("sign_accept_executable", "--through-validation"),
    ],
)
def test_wrapper_refuses_any_other_pair_or_forwarded_option(runner, args):
    result = _run(runner, *args)
    assert result.returncode == 1 and result.stderr.strip() == "INVALID_ARGUMENTS"
    assert not Path(runner["CAPTURE"]).exists()


def test_cli_runs_the_requested_pair_then_replays_without_repeating_steps(tmp_path, monkeypatch):
    def run(role, step, *options):
        cfg = load_settings({"FOCUS_ROLE": role, "FOCUS_RUNTIME_DIR": str(tmp_path)})
        monkeypatch.setattr(pipeline_cli, "load_settings", lambda: cfg)
        result = pipeline_cli.command(
            ["--key", "gate", "--part", "plan", "--role", role, "--step", step, *options]
        )
        assert result["status"] == "ok", result
        return result

    run("source", "acquire_admit", "--solver", "off", "--max-moves", "0")
    for purpose in ("executable", "forecast"):
        schedule, validate = f"schedule_{purpose}", f"validate_{purpose}"
        pair = run("app", schedule, "--through-validation")
        assert pair["completed"] == [schedule, validate]
        assert run("app", schedule, "--through-validation")["replayed"]
        assert run("app", validate)["replayed"]
        if purpose == "executable":
            run("stager", "stage_readback_executable")
            run("signer", "sign_accept_executable")
            assert run("app", "project_executable")["completed"] == ["project_executable"]


def test_cli_rejects_out_of_scope_pairs_before_opening_the_store(monkeypatch):
    cfg = load_settings({"FOCUS_ROLE": "app"})
    monkeypatch.setattr(pipeline_cli, "load_settings", lambda: cfg)
    monkeypatch.setattr(pipeline_cli, "fixture_store", lambda _: pytest.fail("store opened"))
    args = ["--key", "gate", "--through-validation"]
    invalid = {"status": "invalid", "code": "INVALID_ARGUMENTS"}
    assert pipeline_cli.command(args) == invalid
    for spec in PLAN_STEPS + EVALUATE_STEPS:
        if spec.name not in ("schedule_executable", "schedule_forecast"):
            assert pipeline_cli.command([*args, "--step", spec.name]) == invalid
    start = [*args, "--step", "schedule_executable"]
    for options in (
        ["--part", "evaluate"],
        ["--role", "all"],
        ["--status"],
        ["--late-risk-check"],
        ["--reconcile-outbox"],
    ):
        assert pipeline_cli.command([*start, *options]) == invalid
    monkeypatch.setattr(pipeline_cli, "load_settings", lambda: load_settings({"FOCUS_ROLE": "source"}))
    assert pipeline_cli.command(start)["code"] == "ROLE_MISMATCH"


def _github_runner(runner):
    runner = {k: v for k, v in runner.items() if not k.startswith(("CI_", "GITLAB_"))}
    runner.update(
        GITHUB_ACTIONS="true",
        GITHUB_EVENT_NAME="workflow_dispatch",
        GITHUB_REF_PROTECTED="true",
        GITHUB_REF="refs/heads/main",
        DEFAULT_BRANCH="main",
        GITHUB_RUN_ID="476",
        GITHUB_SHA="c" * 40,
        GITHUB_OUTPUT=runner["CAPTURE"],
    )
    return runner


@pytest.mark.parametrize("provider", ["github", "gitlab"])
def test_validation_failure_stops_pair_and_preserves_provider_key(runner, provider):
    if provider == "github":
        runner = _github_runner(runner)
    key = "github-476" if provider == "github" else "gitlab-145"
    stub = Path(runner["PATH"]) / "python"
    stub.write_text(
        "#!/bin/bash\n"
        'if [[ $* == *" pipeline "* ]]; then printf "%s\\n" "$*" >> "$CAPTURE"; exit 3; fi\n'
    )
    result = _run(runner, "schedule_forecast", "--through-validation")
    assert result.returncode == 3 and not result.stdout
    prefix = f"-I -m focus.cli pipeline --key {key} --part plan --role app --step "
    assert Path(runner["CAPTURE"]).read_text().splitlines() == [
        prefix + "schedule_forecast --through-validation"
    ]


def test_wrapper_github_evaluation_allows_only_unavailable(runner):
    runner = _github_runner(runner)
    runner.update(ASTRA_RUNNER_ROLE="evaluator", FOCUS_PIPELINE_PART="evaluate")
    stub = Path(runner["PATH"]) / "python"
    stub.write_text('#!/bin/bash\nif [[ $* == *" pipeline "* ]]; then exit "$RESULT"; fi\n')
    assert _run(runner | {"RESULT": "1"}, "evaluate").returncode == 1
    assert _run(runner | {"RESULT": "2"}, "evaluate").returncode == 2
    ok = _run(runner | {"RESULT": "3"}, "evaluate")
    assert ok.returncode == 0 and "::warning::" in ok.stdout
    assert Path(runner["CAPTURE"]).read_text() == "unavailable=true\n"


@pytest.mark.parametrize("intake", [0, 1, 2, 3])
def test_gitlab_evaluate_resumes_collection_and_preserves_exit(runner, intake):
    runner.update(ASTRA_RUNNER_ROLE="evaluator", FOCUS_PIPELINE_PART="evaluate", INTAKE=str(intake))
    stub = Path(runner["PATH"]) / "python"
    stub.write_text(
        "#!/bin/bash\n"
        'if [[ $* == *" pipeline "* ]]; then\n'
        '  printf "%s\\n" "$*" >> "$CAPTURE"\n'
        '  if [[ $* == *" collect_observations "* ]]; then exit "$INTAKE"; fi\n'
        "fi\n"
    )
    result = _run(runner, "evaluate")
    assert result.returncode == intake
    args = "-I -m focus.cli pipeline --key gitlab-145 --part evaluate --role evaluator --step "
    expected = [
        args + "collect_observations --stage-receipt /var/opt/focus/receipts/gitlab-145-evaluate.json"
    ]
    if not intake:
        expected.append(args + "evaluate")
    assert Path(runner["CAPTURE"]).read_text().splitlines() == expected
    assert GITLAB["evaluate"]["allow_failure"] == {"exit_codes": [3]}


def test_native_gate_requires_a_wheel_and_checks_synthetic_plans():
    app = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    job = app["jobs"]["native_parity"]
    parent = ROOT.parent / ".github/workflows/focus-app-ci.yml"
    if parent.exists():
        assert yaml.safe_load(parent.read_text())["jobs"]["native_parity"] == job
    assert job["steps"][-1]["run"] == "bash tools/verify_native.sh"
    assert "maturin build --locked --offline" in job["steps"][-2]["run"]
    protected = GITLAB["native_parity"]
    assert protected["tags"] == ["focus-synthetic-native"]
    assert protected["script"] == ["bash tools/verify_native.sh"]
    assert 'CI_PIPELINE_SOURCE != "schedule"' in protected["rules"][0]["if"]
    gate = (ROOT / "tools/verify_native.sh").read_text()
    assert gate.index("from focus_native import") < gate.index("pytest")
    assert "candidate_starts" in gate and "paired30.py" in gate
    assert "maturin" not in gate and "cargo" not in gate
    assert "native_parity" not in GITHUB["jobs"]
