"""Run the Stage 20 acceptance sequence in separate, credential-free fixture processes."""

import argparse
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.codec import canonical_bytes, strict_loads

ROLES = ("source", "app", "stager", "signer", "app", "stager", "signer", "app", "retention")


def check(directory):
    roles = []
    started = perf_counter_ns()

    def call(*args, role="web", exit_code=0):
        before = perf_counter_ns()
        run = subprocess.run(
            [sys.executable, "-m", "focus.cli", *args],
            env={"FOCUS_MODE": "fixture", "FOCUS_ROLE": role, "FOCUS_RUNTIME_DIR": directory},
            check=False,
            capture_output=True,
        )
        after = perf_counter_ns()
        data = strict_loads(run.stdout)
        if run.returncode != exit_code:
            raise RuntimeError(args, run.returncode, data.get("code"))
        roles.append(
            {
                "arguments": args,
                "role": role,
                "exit": exit_code,
                "wall_ms": (after - before) // 1000000,
                "elapsed_ms": (after - started) // 1000000,
                "receipt": data
                if "--status" not in args
                else {"state": data["state"], "version": data["version"]},
            }
        )
        return data

    call("demo-bootstrap", "--scenario", "manufacturing_demo", "--reset")
    key = "gate20"
    for i, role in enumerate(ROLES):
        if i == 1:
            block = call("pipeline", "--key", key, "--role", "signer", role="signer", exit_code=1)
            assert block["status"] == "blocked" and block["waiting_for"] == [
                "stage_readback_executable"
            ]
        result = call("pipeline", "--key", key, "--role", role, role=role)
        assert result["completed"] and result["status"] == "ok"
    status = call("pipeline", "--key", key, "--status")
    assert status["state"] == "completed" and len(status["steps"]) == len(status["outbox"]) == 12
    assert len({event["step"] for event in status["outbox"]}) == 12
    assert status["executable_plan_id"] and status["forecast_plan_id"]
    assert status["window"]["within_budget"] and status["window"]["late"] is False
    for purpose in ("EXECUTABLE", "FORECAST"):
        assert status["projection_status"][purpose] == "READ_MODEL_VERIFIED"
        assert all(status[section][purpose] for section in ("search", "objective", "criticality"))
    assert status["engineering"]["within_target"] is None
    assert call("pipeline", "--key", key, "--role", "source", role="source")["replayed"]
    assert call("pipeline", "--key", key, "--status") == status
    second = key + "-eval"
    result = call(
        "pipeline", "--key", second, "--part", "evaluate", "--role", "evaluator", role="evaluator"
    )
    assert result["completed"] == ["collect_observations", "evaluate"]
    call("pipeline", "--key", second, "--part", "evaluate", "--role", "gridiron", role="gridiron")
    evaluation = call("pipeline", "--key", second, "--status")
    assert evaluation["state"] == "completed"
    # Stage 21 installed all eight observation feeds. At 10:00 the
    # manufacturing fixture contains no actual rows visible yet.
    assert evaluation["evaluation"]["unknown"] == 0
    assert evaluation["evaluation"]["evaluated"] == 0
    assert evaluation["evaluation"]["status"] == "UNKNOWN"
    assert call("pipeline", "--key", key, "--status") == status
    return {
        "roles": {
            "workload": "manufacturing_demo",
            "synthetic": True,
            "clock": "Fixed shift clock. Outer elapsed time includes CLI startup and blocked signer probe.",
            "invocations": roles,
        },
        "status": status,
        "evaluate": evaluation,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if not __debug__:
        raise ValueError("Run with assertions enabled")
    with TemporaryDirectory() as path:
        result = check(path)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        for key, doc in result.items():
            (args.out / (key + ".json")).write_bytes(canonical_bytes(doc) + b"\n")
    print(
        canonical_bytes(
            {
                "invocations": len(result["roles"]["invocations"]),
                "state": result["status"]["state"],
                "grades": result["evaluate"]["evaluation"]["evaluated"],
            }
        ).decode()
    )
