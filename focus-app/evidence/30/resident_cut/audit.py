"""Recheck every signed publication, readback and measured browser in study order."""

from collections import Counter
from hashlib import sha256
from pathlib import Path

from focus.codec import canonical_bytes, strict_loads
from focus.validation.plan import ARTIFACT_CHECKS, REQUIRED_CHECKS

from .runner import ARMS, PURPOSES, verify


def require(ok):
    if not ok:
        raise ValueError("RESIDENT_EVIDENCE_MISMATCH")


def review(path, arm):
    raw = path.read_bytes()
    doc = strict_loads(raw)
    require(
        doc["arm"] == arm
        and doc["commit"] == "45e0c5c3ebdeef63ee39c6cc28c8fe6f245a3057"
        and canonical_bytes(doc) == raw
    )
    checked = verify(doc)
    s = doc["sample"]
    board = s["executable_board"]
    require(s["display"]["rows"] == s["display"]["navigation"]["rows"] == 50)
    require(board["checked"] == board["goal_units"] == board["navigation"]["rows"] == 36)
    require(board["counts"]["unchecked"] == board["required_skips"] == 0)
    require(board["counts"]["dispatchable"] + board["counts"]["blocked"] == 36)
    require(s["validity"]["inventory_complete"] and s["validity"]["coverage_nonzero"])
    require(
        s["window"]["pipeline_overhead_seconds"] is None
        and "ACQUISITION_CLOCK_MISMATCH" in checked["warnings"]
    )
    require(checked["start_utc"] == checked["cutoff_utc"])
    require(
        all(checked[name]["within_900s"] and checked[name]["by_shift"] for name in ("lead", "manager"))
    )
    require(checked["operational_window"] and not s["window"]["late"])
    require(
        board["persona"] == "lead-prod-01"
        and board["counts"] == {"dispatchable": 14, "blocked": 22, "unchecked": 0, "actions": 36}
    )
    require(
        board["reasons"]
        == {"QA_HOLD_OPEN": 6, "PREDECESSOR_INCOMPLETE": 20, "INSUFFICIENT_REMAINING_TIME": 4}
    )
    calls = Counter()
    for step in ("schedule_executable", "board_dispatch", "schedule_forecast"):
        calls.update(doc["observations"][step]["calls"])
    require(
        calls["rebuilds"]
        == calls["graphs"]
        == calls["snapshot_inflates"]
        == (3 if arm == "isolated" else 1)
    )
    require(calls["journal_reads"] == calls["bounds"] == 5 and calls["capture_decodes"] == 5 * 46)
    require(calls["rechecks"] == (2 if arm == "isolated" else 4))
    target = doc["observations"]["acquire_admit"]["producer"]["target"]
    require(
        target is None
        if arm != "templates"
        else target
        == {
            "charged_bytes": 192813,
            "compiled": 0,
            "entries": 102,
            "evicted": False,
            "fallbacks": 0,
            "hits": 102,
        }
    )
    evidence = {}
    for purpose in PURPOSES:
        p = s["receipts"]["schedule_" + purpose.lower()]
        require(sum(p["dispositions"].values()) == 2897 and not p["global_optimality_proven"])
        require(
            p["mode_ran"] == "FULL_SOLVE"
            and checked["search"][purpose]["stop_reason"] == "DEADLINE"
            and not checked["search"][purpose]["repeatable"]
        )
        require(
            p["dispositions"] == {"SCHEDULED": 2207, "BLOCKED": 690}
            if purpose == "EXECUTABLE"
            else p["dispositions"] == {"CONDITIONAL": 2897}
        )
        checks = s["validation"][purpose]
        require(set(checks) == {"candidate", "detached", "readback", "serialized"})
        for label, proof in checks.items():
            expected = REQUIRED_CHECKS if label == "candidate" else ARTIFACT_CHECKS
            require(
                proof["valid"]
                and proof["violations"] == proof["required_skips"] == 0
                and proof["checks"]["E_INVENTORY"] == 2897
                and proof["checks"]["E_ECONOMICS"] == 50
                and set(proof["checks"]) == set(expected)
                and proof["vacuous"]
                == {"E_COMMITMENT": "no accepted assignments to defend at this cut"}
                and all(
                    (n == 0 and proof["vacuous"][k]) if k in proof["vacuous"] else n > 0
                    for k, n in proof["checks"].items()
                )
            )
        evidence[purpose] = {
            k: p[k] for k in ("decision_digest", "assignments", "duties", "dispositions", "objective")
        }
    return {
        "raw_sha": sha256(raw).hexdigest(),
        "verified_sha": sha256(canonical_bytes(checked)).hexdigest(),
        "arm": arm,
        "decisions": evidence,
        "calls": dict(calls),
        "template": target,
        "counts": board["counts"],
        "reasons": board["reasons"],
        "actions_sha": board["actions_sha"],
        "goal_sha": board["goal_sha"],
        "lead_us": checked["lead"]["elapsed_us"],
        "lead_navigation_us": checked["lead"]["navigation_us"],
        "manager_navigation_us": checked["manager"]["navigation_us"],
        "setup_ns": doc["setup_ns"],
        "manager_us": checked["manager"]["elapsed_us"],
        "warnings": checked["warnings"],
        "window": checked["operational_window"],
        "peak_mib": checked["peak_rss_mb"],
        **{
            key: checked[key]
            for key in (
                "input_profile_sha",
                "snapshot_sha",
                "source_rows_sha",
                "decision_sha",
                "search",
            )
        },
    }


def study(folder):
    results = [
        review(folder / f"{i}-{arm}.json", arm) for i, arm in enumerate((*ARMS, *reversed(ARMS)), 1)
    ]
    for key in ("input_profile_sha", "snapshot_sha", "source_rows_sha"):
        require(len({r[key] for r in results}) == 1)
    return results


if __name__ == "__main__":
    import sys

    sys.stdout.buffer.write(canonical_bytes(study(Path(__file__).with_name("sql"))) + b"\n")
