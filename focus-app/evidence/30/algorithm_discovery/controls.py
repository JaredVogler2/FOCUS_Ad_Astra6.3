"""Recompute the control noise and retained objective from every registered sample."""

import sys
from datetime import datetime
from fractions import Fraction
from itertools import product
from pathlib import Path
from statistics import median

from focus.codec import canonical_bytes, content_sha256
from focus.engine.projections import decision_digest
from focus.timebase import to_minute
from focus.validation.decode import decode_candidate
from focus.validation.plan import REQUIRED_CHECKS

from .compare import compare
from .sources import PRIMARY, PURPOSES, require
from .study import admitted, order, read


def sample(root, slot, arm, ref, *, name="sample"):
    path = root / slot
    item = read(path / (name + ".json"))
    trace = read(path / (name + "-trace.json"))
    plan = decode_candidate(
        (path / (name + "-candidate.json")).read_bytes(), candidate_id=item["candidate_id"]
    )
    summary = item["summary"]
    require(
        item["synthetic"] is True
        and item["ref"] == ref
        and item["arm"] == arm
        and item["complete"] is True
        and item["summary_sha"] == content_sha256(summary)
        and summary["digest"]
        == decision_digest(plan)
        == plan.receipt["decision_digest"]
        == summary["retained"][-1]
        and summary["trace_sha"] == content_sha256(trace["proposals"])
        and summary["priority_sha"] == content_sha256(trace["priority"])
        and summary["validated"] == len(trace["proposals"])
        and summary["first_passes"] == trace["proposals"][:2]
        and canonical_bytes(plan.aircraft_outcomes) == canonical_bytes(summary["aircraft"])
        and canonical_bytes(plan.objective_key) == canonical_bytes(summary["key"]["fields"])
        and plan.receipt["algorithm"] == summary["algorithm"]
        and plan.receipt["repeatable"] is summary["repeatable"] is True
        and plan.receipt["stop_reason"] == summary["stop"]
        and plan.receipt["moves"] == summary["moves"]
        and canonical_bytes(plan.receipt["accepted_moves"]) == canonical_bytes(summary["accepted"])
        and not any(row["rejected"] for row in trace["proposals"]),
        "INVALID_SAMPLE",
    )
    return {**{k: v for k, v in item.items() if k != "summary"}, "slot": slot, "name": name}, summary


def verify(summary, cut, expected):
    data = cut["input"]
    require(
        summary["violations"] == summary["required_skips"] == summary["path_rejections"] == 0
        and summary["repeatable"] is True
        and summary["algorithm"] == expected
        and summary["solver"] == "DISABLED"
        and summary["engine"] == "python"
        and summary["guard"] == 30
        and summary["configured_moves"] == 400
        and summary["configured_repairs"] == 20
        and sum(summary["dispositions"].values()) == data["inventory"]["all_jobs"]
        and len(summary["aircraft"]) == data["inventory"]["aircraft"]
        and summary["prior"] == cut["prior"]
        and set(summary["checks"]) == set(summary["coverage"]) == set(REQUIRED_CHECKS),
        "BAD_PLAN",
    )
    for k, n in summary["checks"].items():
        record = summary["coverage"][k]
        require(
            record["items"] == n
            and record["required"] is True
            and (
                record["status"] == "CHECKED"
                if n > 0
                else record["status"] == "VACUOUS" and record["reason"] and n == 0
            ),
            "MISSING_CHECK",
        )
    if cut["prior"]:
        require(
            summary["mode"] == summary["stop"] == "REPAIR"
            and summary["moves"] == 0
            and summary["max_moves"] == summary["max_repairs"] == 0
            and summary["validated"] == 2
            and cut["prior"]["moves"] == 400
            and cut["prior"]["id"] == data["accepted"],
            "BAD_REPAIR",
        )
    else:
        require(
            summary["mode"] == "FULL_SOLVE"
            and summary["stop"] == "MOVE_LIMIT"
            and summary["moves"] == summary["max_moves"] == 400
            and summary["max_repairs"] == 20
            and summary["validated"] >= 402,
            "BAD_COLD",
        )
    cutoff = to_minute(datetime.fromisoformat(data["cutoff"]))
    require(compare(summary, summary, cutoff)["no_worse"], "PRICE_RECONCILIATION")


def noise(rows):
    require(len(rows) == 6, "MISSING_PAIR")
    ns = [r["elapsed_ns"] for r in rows]
    require(all(type(x) is int and x > 0 for x in ns), "INVALID_CLOCK")
    return median(Fraction(abs(a - b), max(a, b)) for a, b in zip(ns[::2], ns[1::2], strict=True))


def audit(root, cases=PRIMARY):
    report = {"profile": read(root / "profile.json"), "controls": {}}
    require(
        report["profile"]["dirty"] is False and report["profile"]["synthetic"] is True, "BAD_REVISION"
    )
    for case, purpose in product(cases, PURPOSES):
        key = case + "-" + purpose.lower()
        path = root / key
        ref = read(path / "ref.json")
        cut = read(path / "source/cut.json")
        require(
            cut["synthetic"]
            and cut["case"] == case
            and cut["purpose"] == purpose
            and content_sha256(cut) == ref
            and admitted(path, ref, "noise"),
            "CONTROL_UNAVAILABLE",
        )
        rows = []
        for slot, arm, seed, _ in order("noise"):
            row, definition = sample(path, slot, arm, ref)
            require(
                row["hashseed"] == str(seed) and row["case"] == case and row["purpose"] == purpose,
                "WRONG_PAIR",
            )
            rows.append(row)
        verify(definition, cut, "FOCUS-rich-MAX")
        report["controls"][key] = {
            "cut": cut,
            "definition": definition,
            "samples": rows,
            "noise": str(noise(rows)),
        }
    return report


if __name__ == "__main__":
    sys.stdout.buffer.write(canonical_bytes(audit(Path(sys.argv[1]))) + b"\n")
