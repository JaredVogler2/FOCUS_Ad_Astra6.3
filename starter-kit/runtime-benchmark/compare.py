#!/usr/bin/env python3
"""Score synthetic, performance-only FOCUS comparisons after independent receipt verification."""
import argparse
import json
import re
from pathlib import Path
from statistics import median

TARGET_US = 900_000_000
ENDPOINTS = ("lead", "manager")
HEX = re.compile(r"[a-f0-9]{64}")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(value):
    return isinstance(value, str) and HEX.fullmatch(value) is not None


def observe(run, size, cache, seen):
    envelope = run["verified_input"]
    report = run["timeline"]
    require(digest(envelope), "independently verified exact input digest required")
    require(digest(run["environment"]), "pinned environment digest required")
    require(report["status"] == "synthetic" and report["producer"] == "seeded SQL replica"
            and report["dirty"] is False, "not a completed clean synthetic SQL receipt")
    require(digest(report["observer_sha"]), "missing observer identity")
    receipt = report["receipt_sha"]
    require(digest(receipt) and receipt not in seen, "missing or duplicate receipt")
    seen.add(receipt)
    samples = [s for s in report["samples"] if s["cache"] == cache]
    require(len(samples) == 1, "cache class missing or ambiguous")
    s = samples[0]
    counts = s["fleet_counts"]
    require(counts["aircraft"] == 50 and counts["open_jobs"] == size, "wrong fleet scope")
    require(s["recovered"] is False and not s["warnings"], "recovery or clock warning; diagnose separately")
    require(s["projection_state"] == {"EXECUTABLE":"READ_MODEL_VERIFIED",
                                     "FORECAST":"READ_MODEL_VERIFIED"}, "unverified publication")
    require(digest(s["decision_sha"]), "missing canonical decision digest")
    require(set(s["search"]) == {"EXECUTABLE", "FORECAST"}, "missing search receipt")
    require(all(p.get("repeatable") is True and p.get("stop_reason") != "DEADLINE"
                for p in s["search"].values()), "deadline or nonrepeatable work")
    for key in ENDPOINTS:
        ep = s[key]
        require(type(ep["elapsed_us"]) is int and ep["elapsed_us"] > 0
                and type(ep["by_shift"]) is bool
                and type(ep["navigation_us"]) is int and ep["navigation_us"] > 0,
                "missing authenticated browser evidence")
    return (envelope, run["environment"], report, s)


def compare(study):
    size, cache = study["jobs"], study["cache"]
    require(type(size) is int and size in (120000, 135000, 150000, 200000), "invalid workload")
    require(isinstance(cache, str) and bool(cache.strip()), "missing cache class")
    require(len(study["noise"]) >= 3 and len(study["pairs"]) >= 4, "need 3 A/A and 4 A/B pairs")
    seen = set()
    revisions = {}
    ranges = {key: {"noise": [], "pairs": []} for key in ENDPOINTS}
    global_signature = None
    for phase in ("noise", "pairs"):
        expected = ("control", "control" if phase == "noise" else "candidate")
        orders = set()
        for pair in study[phase]:
            left, right = pair["control"], pair["other"]
            order = tuple(pair["order"])
            require(order in (expected, expected[::-1]), "invalid measured run order")
            orders.add(order)
            runs = [observe(run, size, cache, seen) for run in (left, right)]
            for arm, (src, env, report, s) in zip(expected, runs):
                require(report["arm"] == arm, "wrong arm")
                rev = report["revision"]
                require(isinstance(rev, str) and re.fullmatch(r"[a-f0-9]{40}", rev), "invalid revision")
                revisions.setdefault(arm, rev)
                require(revisions[arm] == rev, "mixed revisions within arm")
                sig = (src, env, report["observer_sha"], report["hardware"], report["options"],
                       report["policy_ids"], report["seed"], s["fleet_counts"], s["decision_sha"])
                if global_signature is None:
                    global_signature = sig
                require(global_signature == sig, "input, environment, policy, or decisions differ")
            for key in ENDPOINTS:
                a, b = (result[3][key] for result in runs)
                ranges[key][phase].append((a["elapsed_us"], b["elapsed_us"], b["by_shift"]))
        if phase == "pairs":
            require(len(orders) == 2, "counterbalance A/B order")
    output = {}
    for key, rows in ranges.items():
        noise = max(abs(a-b) for a,b,_ in rows["noise"])
        pairs = rows["pairs"]
        gains = [a-b for a,b,_ in pairs]
        output[key] = {
            "control_median_us": median(a for a,_,_ in pairs),
            "candidate_median_us": median(b for _,b,_ in pairs),
            "worst_candidate_us": max(b for _,b,_ in pairs),
            "max_observed_control_jitter_us": noise,
            "median_paired_gain_us": median(gains),
            "pairs_faster": sum(g > 0 for g in gains),
            "beyond_observed_jitter": median(gains) > noise and sum(g > 0 for g in gains) * 4 >= len(gains) * 3,
            "all_candidate_within_900s_and_by_shift": all(b <= TARGET_US and shift for _,b,shift in pairs),
            "candidate_worst_gap_to_900s_us": max(b for _,b,_ in pairs) - TARGET_US,
        }
    return {"status": "compared_synthetic_only", "jobs": size, "cache": cache,
            "pairs": len(study["pairs"]), "results": output}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    args = parser.parse_args()
    try:
        report = compare(json.loads(args.study.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(json.dumps({"status": "not_comparable", "reason": str(error)}))
        return 2
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
