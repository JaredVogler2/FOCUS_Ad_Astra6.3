"""Join the private positive and negative SQL results without exposing credentials or payloads."""

import ast
import json
import sys
from pathlib import Path

from focus.web.operations import REGISTRY

from ..recheck.summarize import summary

DENIALS = {"Snapshot": 230, "CandidatePlan": 230, "PlanStage": 229, "SourceDataset": 230}
ROLES = [
    "app",
    "command",
    "dispatcher",
    "evaluator",
    "gridiron",
    "reader",
    "retention",
    "source",
    "stager",
]
STEPS = ("usp_AcceptPlan", "usp_FinalizePlanAcceptance")


def require(ok):
    if not ok:
        raise ValueError("MISSING_OR_UNEXPECTED_ACCESS_PROOF")


def check(report):
    modules = report["batches"]
    expected = {"history": 17, "web": 1}
    require(modules.keys() == expected.keys())
    for name, n in expected.items():
        batch = modules[name]
        require(batch["commit"] == report["commit"] and batch["totals"] == {"passed": n})
        require(batch["synthetic"] is True and len(batch["junit_sha256"]) == 64)

    def passes(batch, path, test):
        return modules[batch]["files"]["tests/" + path + ".py"]["functions"][test]

    for test in (
        "test_app_reader_cannot_select_payload_columns",
        "test_only_signer_can_execute_both_acceptance_steps",
    ):
        require(passes("history", "sql/test_app_reader_denials", test) == {"passed": 1})
    require(
        passes("history", "integration/test_delivery_commitments", "test_sql_procedure_replay_is_noop")
        == {"passed": 1}
    )
    require(
        passes("history", "bench/test_benchmark_delivery", "test_enter_exit_unknown_and_new_commitment")
        == {"passed": 2}
    )
    require(
        passes("history", "bench/test_benchmark_delivery", "test_reject_turnover_corruption")
        == {"passed": 12}
    )
    require(
        passes("web", "integration/test_analytics_sql", "test_restricted_analytics_sql")
        == {"passed": 1}
    )
    require(report["non_signer_denials"] == {k: {role: 229 for role in ROLES} for k in STEPS})
    require(report["payload_denials"] == {name: DENIALS for name in expected})
    require(report["reader_get"] == sorted(op.name for op in REGISTRY if op.read_only))


def collect(root, folder):
    source = json.loads((folder / "checkout.json").read_bytes())
    require(source["dirty"] is False)
    output = {"commit": source["commit"], "batches": {}, "payload_denials": {}}
    for scope in ("history", "web"):
        output["batches"][scope] = summary(root, folder / (scope + ".xml"))
        lines = (folder / (scope + ".log")).read_text().splitlines()
        denied = [
            line.lstrip(".").split()
            for line in lines
            if line.lstrip(".").startswith("WEB_READER_DENIED ")
        ]
        require(len(denied) == 4)
        output["payload_denials"][scope] = {table: int(code) for _, table, code in denied}
        if scope == "history":
            require(
                all(
                    lines.count(f"SIGNER_ONLY {proc} {ROLES} 229")
                    + lines.count(f".SIGNER_ONLY {proc} {ROLES} 229")
                    == 1
                    for proc in STEPS
                )
            )
            output["non_signer_denials"] = {proc: {role: 229 for role in ROLES} for proc in STEPS}
        else:
            (proof,) = [line for line in lines if line.startswith("SQL_READER_GET ")]
            _, count, names = proof.split(" ", 2)
            output["reader_get"] = ast.literal_eval(names)
            require(len(output["reader_get"]) == int(count))
    check(output)
    return output


if __name__ == "__main__":
    print(json.dumps(collect(*map(Path, sys.argv[1:])), indent=2, sort_keys=True))
