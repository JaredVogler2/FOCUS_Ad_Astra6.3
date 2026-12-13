"""Drive the four analytics commands in a fresh isolated synthetic runtime."""

import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from focus.codec import canonical_bytes
from focus.data.scenario_store import read_scenarios
from tests.analytics_demo import app, cli, prepare
from tests.integration.test_twin_scenarios import _PLUS_ONE, _protected


def _digest(state):
    return sha256(state[0] + canonical_bytes(state[1])).hexdigest()


def verify(directory):
    example = prepare(directory)
    site = app(directory)
    service = site.extensions["focus"]
    client = site.test_client()
    assert client.post("/auth/demo-login", data={"persona": "manager"}).status_code == 303
    built = cli(directory, "twin", "--build")
    response = client.get("/api/v1/twin").json
    twin = response["data"]
    assert response["manifest"]["verified"] and response["status"] == "ready"
    assert built["ok"] and built["twin_key"] == twin["twin_key"]
    assert all(c["ok"] for c in built["checks"])
    original = _protected(service)
    started = monotonic()
    receipt = cli(
        directory,
        "scenario",
        "--source-run",
        example["source_run_id"],
        "--changes",
        json.dumps([_PLUS_ONE]),
        "--budget-seconds",
        "30",
    )
    elapsed = round(monotonic() - started, 3)
    assert receipt["outcome"] == "COMPLETED", receipt
    (row,) = read_scenarios(
        service.repositories.plans.store,
        service.settings.scope_key,
        "demo:manager",
        receipt["scenario_id"],
        allow_all=True,
    )
    result = row["result"]
    assert result["capability"] == "SCENARIO_ONLY" and len(result["completion"]) == 6
    assert row["baseline_candidate_id"] != row["scenario_candidate_id"]
    for arm in ("baseline", "scenario"):
        check = service.repositories.plans.validation(
            service.settings.scope_key, result["checks"][arm]["validation_id"]
        )
        assert check.valid and not check.violations and not check.required_skips
    after = _protected(service)
    assert original == after
    explanations = {}
    for provider, outcome in (
        ("none", "DETERMINISTIC"),
        ("mock", "VALIDATED"),
        ("recorded", "VALIDATED"),
    ):
        item = cli(
            directory,
            "explain",
            "--plan",
            example["executable_plan_id"],
            "--team",
            example["team"],
            "--shift-id",
            example["shift_id"],
            "--candidates",
            ",".join(example["candidate_ids"]),
            provider=provider,
        )
        assert item["outcome"] == outcome, item
        explanations[provider] = item
    assert explanations["mock"]["response_sha"] == explanations["recorded"]["response_sha"]
    assert original == _protected(service)
    return {
        "fixture": "manufacturing_demo",
        "inputs": example,
        "twin": built,
        "totals": twin["totals"],
        "recognition": twin["frozen_recognition"]["total"],
        "scenario": row,
        "scenario_cli_seconds": elapsed,
        "protected_before": _digest(original),
        "protected_after": _digest(after),
        "explanations": explanations,
    }


if __name__ == "__main__":
    with TemporaryDirectory() as path:
        print(json.dumps(verify(Path(path)), indent=2, sort_keys=True))
