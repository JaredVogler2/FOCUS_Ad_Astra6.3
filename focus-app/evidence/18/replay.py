"""Run independent CLI clients on a fresh prior-head fixture, then check the saved corpus."""

import argparse
import json
import os
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.codec import canonical_bytes

HERE = Path(__file__).parent


def demo(target):
    with TemporaryDirectory() as root:
        env = {**os.environ, "FOCUS_ROLE": "app", "FOCUS_RUNTIME_DIR": root, "FOCUS_MODE": "fixture"}

        def run(name, *command):
            output = subprocess.run(
                [sys.executable, *command], env=env, check=True, stdout=subprocess.PIPE
            )
            (target / f"{name}.json").write_bytes(output.stdout)
            return json.loads(output.stdout)

        cut = run(
            "cut", "-m", "evidence.17.previous_shift", root, "--purpose", "EXECUTABLE", "--shift", "2"
        )
        plan = run(
            "run",
            "-m",
            "focus.cli",
            "schedule",
            "--source-run",
            cut["source_run"],
            "--purpose",
            "EXECUTABLE",
            "--planning",
            "auto",
            "--max-moves",
            "0",
        )
        candidate = plan["candidate_id"]
        result = run("valid", "-m", "focus.cli", "validate", "--candidate", candidate, "--all-required")
        run("again", "tools/validate_plan.py", "--candidate", candidate)
        assert result["id"] == plan["validation"]["id"]
    return verify_demo(target)


def verify_demo(target):
    cli = (target / "valid.json").read_bytes()
    assert cli == (target / "again.json").read_bytes()
    overall = json.loads((target / "run.json").read_bytes())
    valid = json.loads(cli)
    assert overall["candidate_id"] == valid["candidate_id"]
    assert overall["validation"]["id"] == valid["id"] and valid["kind"] == "FINAL"
    assert valid["valid"] and not valid["violations"] and valid["required_skips"] == 0
    assert len(valid["coverage"]) == 15
    for name, row in valid["coverage"].items():
        assert row["required"] and row["status"] == "CHECKED"
        assert row["items"] == valid["check_counts"][name] > 0
    return sha256(cli).hexdigest()


def matrix(cases):
    """Summarize the primary finding per path, retaining all secondary findings in JSON."""

    def finding(key, row):
        if key not in row["observed"]:
            return "—"
        findings = row["observed"][key]
        if findings == ["FINAL_ONLY"]:
            return "Final only"
        if set(row["expected"]) <= set(findings):
            return "Match"
        return " + ".join(findings)

    records = [
        "| Case | Expected | PATH | FINAL | CLI | DETACHED | READBACK |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name, row in sorted(cases.items()):
        columns = [
            name,
            " + ".join(row["expected"]),
            *(finding(k, row) for k in ("PATH", "FINAL", "CLI", "DETACHED", "READBACK")),
        ]
        records.append("| " + " | ".join(columns) + " |")
    return "\n".join(records)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, help="A new directory for a fresh CLI and mutation trial")
    args = parser.parse_args()
    saved = json.loads((HERE / "corpus.json").read_bytes())
    assert len(saved) == 49
    assert matrix(saved) in (HERE / "REPORT.md").read_text()
    print("Archived CLI output SHA-256", verify_demo(HERE))
    if args.out:
        from tests.integration.test_validator_mutations import corpus

        args.out.mkdir(parents=True, exist_ok=False)
        print("Fresh CLI output SHA-256", demo(args.out))
        with TemporaryDirectory() as temp:
            fresh = corpus(Path(temp))
        (args.out / "corpus.json").write_bytes(canonical_bytes(fresh) + b"\n")
        assert fresh == saved
        print("Matched all observed codes over", len(saved), "cases")


if __name__ == "__main__":
    main()
