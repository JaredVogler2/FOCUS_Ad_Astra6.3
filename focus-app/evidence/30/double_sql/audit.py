"""Reconcile an archived synthetic SQL cycle offline, without connecting or rerunning the solver.

Counts and hashes bind the worker observations. They do not reproduce SQL rows,
verify signatures with a key, or measure a subsequent browser session.
"""

import argparse
import json
import re
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.projections import _keys
from focus.data.registry import planning_datasets
from focus.orchestration import PLAN_STEPS
from focus.simulation.benchmark_failures import config

from ..dated.audit import _fraction, _require
from ..repeat_sql.audit import (
    CUT,
    SEED,
    _line,
    _minute,
    _prices,
    _proofs,
    checks,
    digest_id,
    expected,
    load_policy_set,
    load_settings,
    step_budgets,
)
from ..stage_sql import compare as stage

HERE = Path(__file__).resolve().parent
# Bind the measured harness, including tools as they existed at acquisition.
# Do not regenerate this value from a later checkout.
HARNESS = "6c7ba7a12c73e6bd2b98a3a86fd0a27dcb5ea195f70b82334309b432b6af7e4b"
RECOVERED_HARNESS = "567eff4a3b67805f9d9a73c3a82db172e23104dad5344931164150e4781048c7"
# a50a079 changed the SQL replica to support released fleets. Keep the original
# pins and require the entire new helper set, including the original driver.
RELEASED_HARNESS = "b7f92603d6272c832711681e028ebeea62e55b8335dfbb2bcb1897f4e7a725f0"
RECOVERY_DRIVER = "0f0193d103992fee9edbdd81d44eb199b8f2079c1f9312326943a2307a701c21"
STAGE_DRIVER = "94c917606f64410747f0a91896d6b8941f010602afb8722574b2a0ba9ef06eb0"
RELEASE = (
    "visible_jobs",
    "visible_baseline",
    "visible_rework",
    "station_loaded",
    "awaiting_station_load",
    "lifetime_stress_jobs",
)


def _same(actual, wanted, label):
    # Python considers False equal to zero. The receipt contract distinguishes them.
    _require(canonical_bytes(actual) == canonical_bytes(wanted), label)


def _profile(doc, profile, policy):
    s = doc["sample"]
    i, scope = s["sample"], s["report"]["scope"]
    _require(
        profile in ("stage", "double")
        and type(i) is int
        and i in (0, 1)
        and s["recovered"] is bool(i)
        and doc["synthetic"] is s["synthetic"] is doc["seal_observed"] is True
        and checks._integer(doc["setup_ns"], 1)
        and checks._digest(doc["source_sha"])
        and s["window"]["data_cut_utc"] == CUT
        and s["window"]["target_shift_id"] == "DEMO:2026-10-26:S1",
        "trial identity",
    )
    options = dict(stage.OPTIONS, sample=i)
    scale, tag, driver = 4, "dense", STAGE_DRIVER
    if profile == "double":
        scale, tag = 8, "double"
        options["trial_gc"] = 70000
        if i:
            _require(doc.get("recovery_driver_sha") == RECOVERY_DRIVER, "recovery driver")
        else:
            _require("recovery_driver_sha" not in doc, "unexpected interruption")
        # The revised harness removes private directories as each worker exits.
        # The original run used the enclosing cycle's cleanup. Both read the same input.
        binding = content_sha256(doc["harness"])
        _require(binding in (RECOVERED_HARNESS, RELEASED_HARNESS) or (not i and binding == HARNESS), "measured harness")
        driver = doc["harness"]["evidence/30/double_sql/compare.py"]
    _require(
        doc["driver_sha"] == driver and re.search(rf":{tag}722-50-{SEED}:[a-f0-9]{{32}}:{i}$", scope),
        "driver or scope",
    )
    _same(doc["trial"], options, "trial options")
    _same(doc["config"], config(SimpleNamespace(**options, max_repairs=None), policy), "policy")
    oracle = expected(50, dated=True, demo=True, cs722=True)
    _same(doc["release"], {k: scale * oracle[k] for k in RELEASE}, "release window")
    # The paired SQL line checker counts four copies of each small calendar cohort.
    # Scale the cohorts themselves for the larger profile, retaining all dates.
    return {
        line["line"]: [
            (code, date, b * (scale // 4), r * (scale // 4)) for code, date, b, r in line["stations"]
        ]
        for line in oracle["lines"]
    }


def _inventory(doc, prices):
    sample = doc["sample"]
    report, counts = sample["report"], sample["fleet_counts"]
    src = sample["receipts"]["acquire_admit"]
    datasets, gaps = src["datasets"], src["readiness_gaps"]
    jobs, repairs = doc["release"]["visible_jobs"], doc["release"]["visible_rework"]
    _same(
        src["census"],
        {"lines": 50, "rows": jobs, "duplicate_rows": 0, "dispositions": {"ADMITTED": jobs}},
        "census",
    )
    _require(
        counts["aircraft"] == 50
        and counts["all_jobs"] == counts["open_jobs"] == jobs
        and all(checks._integer(n) for n in counts.values())
        and src["head_version"] == 1
        and checks._digest(src["snapshot_sha"])
        and src["snapshot_id"] == "SNP-" + src["snapshot_sha"]
        and src["source_run_id"]
        == report["source_run_id"]
        == digest_id("RUN", (report["scope"], report["key"]))
        and datasets.keys() == {spec.name for spec in planning_datasets()}
        and all(
            checks._integer(d["rows"]) and d["status"] == ("ROWS" if d["rows"] else "CERTIFIED_EMPTY")
            for d in datasets.values()
        ),
        "source and dataset inventory",
    )
    _same(gaps, report["readiness_gaps"], "readiness")
    rows = Counter()
    for entry in sample["table_inserts"]["acquire_admit"]:
        rows[entry["table"]] += entry["rows"]
    _require(
        rows.keys() == set(_keys()) | {"focus.ReadinessGap"}
        and rows["focus.ReadinessGap"] == sum(gaps.values())
        and all(checks._integer(n, 1) for n in gaps.values())
        and gaps["ASSUMED_PLANNING_TERM"]
        == rows["focus.SnapshotAircraftEconomics"]
        == datasets["econ_aircraft_mapping"]["rows"]
        == 50
        and gaps["MODEL_RATE_ESTIMATE"] == sum(p[3] for p in prices.values())
        and not gaps.get("SOURCE_ROW_INVALID")
        and datasets["master_task_list"]["rows"]
        == datasets["buyoff_plan"]["rows"]
        == datasets["flow_budget"]["rows"]
        == jobs
        == rows["focus.SnapshotJobRequirement"]
        and rows["focus.SnapshotReworkLink"]
        == repairs
        == datasets["neo_graph_rework"]["rows"]
        == datasets["rework_classification"]["rows"]
        and datasets["etracs_active"]["rows"]
        == rows["focus.SnapshotPartShortage"]
        == rows["focus.SnapshotReleaseMilestone"]
        == doc["shortages"]
        and datasets["shift_roster"]["rows"]
        == datasets["person_team_map"]["rows"]
        == rows["focus.SnapshotRosterSpan"]
        == rows["focus.SnapshotPersonAssignment"]
        == counts["people"]
        > 0
        and rows["focus.SnapshotPerson"] == counts["people"] + counts["virtual_people"]
        and rows["focus.SnapshotPersonHolding"] == datasets["mechanic_certs"]["rows"] > 0,
        "missing source, roster, price or part rows",
    )
    return rows


def _timeline(s):
    """Check the recorded clocks and handover order even for a late display."""
    names = [step.name for step in PLAN_STEPS]
    order = []
    for name in names:
        if name == "sign_accept_executable" and s["recovered"]:
            order.append("interrupted_signer")
        order.append(name)
        if name == "project_executable":
            order.extend(("board_dispatch", "board_display"))
    order.extend(("audit", "display"))
    if s["recovered"]:
        order.extend("replay_" + n for n in [*names, "audit"])
    timing = s["timings"]
    _require(timing.keys() == set(order), "worker inventory")
    end = 0
    for name in order:
        item = timing[name]
        wall, finish = item["wall_ms"], item["cumulative_ms"]
        _require(
            checks._integer(wall, 1) and checks._integer(finish, wall) and end <= finish - wall + 1,
            "overlapping workers",
        )
        end = finish
    _require(checks._integer(s["total_ms"], end), "cycle duration")
    for p in checks.PURPOSES:
        name = "sign_accept_" + p.lower()
        first = "interrupted_signer" if p == "EXECUTABLE" and s["recovered"] else name
        signed = s["receipts"][name]
        for worker, field in ((first, "accepted_at_utc"), (name, "finalized_at_utc")):
            stamp = datetime.fromisoformat(signed[field])
            ms = (stamp - datetime.fromisoformat(CUT)) // timedelta(milliseconds=1)
            item = timing[worker]
            _require(0 <= item["cumulative_ms"] - ms <= item["wall_ms"] + 1, "signer clock")
    board = s["executable_board"]
    _require(
        board["goal_units"] == board["checked"]
        and max(board["reasons"].values(), default=0) <= board["counts"]["blocked"]
        and datetime.fromisoformat(board["observed_utc"])
        < datetime.fromisoformat(s["receipts"]["sign_accept_forecast"]["accepted_at_utc"])
        and board["engineering"]["earlier_pull_or_cut_utc"]
        == s["engineering"]["earlier_pull_or_cut_utc"],
        "lead display",
    )
    if s["recovered"]:
        ms = s["same_key_replay"]["ms"]
        _require(
            checks._integer(ms, 1)
            and s["total_ms"] - s["wall_through_browser_shutdown_ms"] >= ms
            and ms + 1 >= sum(timing[n]["wall_ms"] for n in order if n.startswith("replay_")),
            "replay clock",
        )


def _frozen(s):
    signed = s["receipts"]["sign_accept_executable"]
    frozen = s["frozen"]
    _require(
        checks._digest(frozen["goals_sha"])
        and checks._integer(frozen["units"], 1)
        and checks._integer(frozen["goals"], 1)
        and frozen["units"] == signed["units"]
        and frozen["goals"] == signed["goals"],
        "frozen goal inventory",
    )
    reuse = s["stage_reuse"]
    stages = ["stage_readback_" + p.lower() for p in checks.PURPOSES]
    _require(reuse.keys() == set(stages), "staging pair")
    for i, name in enumerate(stages):
        r = reuse[name]
        _require(
            r["snapshot"] == s["receipts"]["acquire_admit"]["snapshot_id"]
            and all(checks._integer(r[k], 1) for k in ("bytes", "read_ns", "verify_ns"))
            and r["bytes"] == reuse[stages[0]]["bytes"]
            and r["reused"] is bool(i)
            and r["read_ns"] + r["verify_ns"] <= (s["timings"][name]["wall_ms"] + 1) * 10**6,
            "stager input mismatch",
        )


def _crew(sample, actual, counts):
    """Each fixture assignment has a named crew. Virtual support has no assigned demand."""
    groups = actual["crews"]
    _require(
        type(actual["crew_errors"]) is int
        and actual["crew_errors"] == 0
        and len(groups) == 1
        and len(groups[0]) == 5
        and all(checks._integer(n) for n in groups[0]),
        "unmatched crew sizes or invalid crew groups",
    )
    virtual, seats, people, lines, assignments = groups[0]
    _require(
        virtual == 0
        and seats == counts["PlanCrewMember"]
        and lines == sum(int(row["Placed"]) > 0 for row in actual["lines"])
        and assignments == counts["PlanAssignment"] <= seats
        and 0 < people <= min(seats, sample["fleet_counts"]["people"]),
        "named crews",
    )
    return {
        "named_people": people,
        "named_seats": seats,
        "virtual_seats": 0,
        "assignments": assignments,
    }


def _plan(doc, purpose, stations, prices, rows):
    s = doc["sample"]
    checks._check_plan(s, purpose, doc["config"])
    suffix = purpose.lower()
    forecast = purpose == "FORECAST"
    solved, signed = (s["receipts"][k + suffix] for k in ("schedule_", "sign_accept_"))
    proofs = s["validation"][purpose]
    coverage = solved["validation"]["coverage"]
    candidate = proofs["candidate"]["checks"]
    actual = doc["external_readback"][purpose]
    crew = _crew(s, actual, signed["row_counts"])
    lines = actual["lines"]
    obj, crit = solved["objective"], solved["criticality"]
    _require(
        actual["plan"] == signed["plan_id"]
        and checks._digest(signed["content_sha"])
        and checks._digest(signed["manifest_sha"])
        and checks._integer(s["acceleration"]["sweeps"][purpose]["rust"], 1)
        and solved["search"].items() <= s["report"]["search"][purpose].items()
        and solved["search"]["moves"] == solved["search"]["accepted_moves"] == 0
        and candidate["E_LINEAGE"] == 1
        and candidate["V8"] == rows["focus.SnapshotPool"]
        and candidate["V9"] >= doc["shortages"]
        and candidate["E_COMMITMENT"] == signed["row_counts"]["CommitmentResult"] == 0
        and all(
            p["vacuous"] == {"E_COMMITMENT": coverage["E_COMMITMENT"]["reason"]}
            and type(p["violations"]) is type(p["required_skips"]) is int
            for p in proofs.values()
        )
        and all(checks._integer(v["items"]) for v in coverage.values())
        and all(checks._integer(v) for v in signed["row_counts"].values())
        and all(
            type(p[k]) is int
            for p in (solved["validation"], s["receipts"]["validate_" + suffix])
            for k in ("violations", "required_skips")
        ),
        "proof, search or projection mismatch",
    )
    _same(obj, s["report"]["objective"][purpose], "reported objective")
    _same(crit, s["report"]["criticality"][purpose], "reported criticality")
    _same([row["LineNumber"] for row in lines], list(map(str, sorted(stations))), "line inventory")
    _same([row["line"] for row in crit["lines"]], sorted(stations), "daily exposure inventory")
    unknown, exposure = [], []
    total = Fraction(0)
    minutes = late = placed = 0
    for row, item in zip(lines, crit["lines"], strict=True):
        line = item["line"]
        _require(all(x is None or type(x) is str for x in row.values()), "SQL column types")
        marginal = item["cost_per_day_usd"]
        value = _line(row, stations[line], prices[line], forecast, marginal)
        placed += int(row["Placed"])
        if row["LastRelease"] is not None:
            _require(_minute(row["LastRelease"]) >= _minute(CUT), "release before cut")
        if value is None:
            unknown.append(line)
            exposure.append(("FINISH_UNKNOWN", None))
        else:
            delay, cost = value
            minutes += delay
            late += delay > 0
            total += cost
            exposure.append(("LATE" if delay else "ON_TIME", _fraction(marginal)))
    known = len(lines) - len(unknown)
    highest = max((v for _, v in exposure if v is not None), default=None)
    _same(crit["highest_cost_per_day_usd"], highest, "peak exposure")
    _same(
        crit["lines"],
        [
            {
                "line": n,
                "state": k,
                "cost_per_day_usd": v,
                "weight": None if v is None else (v / highest if highest else Fraction(0)),
            }
            for n, (k, v) in zip(sorted(stations), exposure, strict=True)
        ],
        "relative exposure",
    )
    _require(
        all(checks._integer(v) for v in crit["states"].values())
        and Counter(k for k, _ in exposure) == Counter(crit["states"])
        and crit["aircraft"] == len(lines)
        and crit["known"] == known
        and crit["unknown"] == len(unknown)
        and obj["aircraft_without_finish"] == unknown
        and obj["finish_unknown"] == len(unknown)
        and obj["finish_conditional" if forecast else "finish_known"] == known
        and obj["cost_steering"] == ("none" if not known else "partial" if unknown else "full")
        and not obj["past_due_when_planned"]
        and placed == solved["dispositions"].get("CONDITIONAL" if forecast else "SCHEDULED", 0)
        and placed + obj["unplanned_open_jobs"] == doc["release"]["visible_jobs"],
        "priced and unpriced deliveries",
    )
    return {
        **crew,
        "placed": placed,
        "unknown_finish": len(unknown),
        "late": late,
        "late_minutes": minutes,
        "priced_subset_cents": {"num": total.numerator, "den": total.denominator},
        "priced_subset_usd": format(Decimal(round(total)) / 100, ".2f"),
    }


def _compare_reference(s, plans, ref, profile, policy):
    spec = stage.base.PROFILE
    if profile == "double":
        spec = replace(spec, baseline_tasks=512, rework_tasks=320)
    _same(ref["spec"], spec, "reference profile")
    _same(ref["fleet"], s["fleet_counts"], "reference fleet")
    _require(
        ref["synthetic"] is True
        and ref["published"] is ref["solver"] is False
        and ref["cut"] == CUT
        and ref["policy"] == policy.policy_id,
        "reference cut or policy",
    )
    results = ref["results"] if profile == "double" else {r["purpose"]: r for r in ref["trials"]}
    _require(results.keys() == plans.keys(), "reference purposes")
    for purpose, plan in plans.items():
        solved = s["receipts"]["schedule_" + purpose.lower()]
        facts = results[purpose]["facts"]
        expected_facts = {
            "decision_digest": solved["decision_digest"],
            "assignments": plan["assignments"],
            "duties": solved["duties"],
            "dispositions": solved["jobs"],
            "known_cents": plan["priced_subset_cents"],
            "unpriced": plan["unknown_finish"],
            "checks": s["validation"][purpose]["candidate"]["checks"],
            "violations": 0,
            "required_skips": 0,
        }
        _same({k: facts[k] for k in expected_facts}, expected_facts, f"{purpose} reference decisions")


def audit(doc, *, profile="double", reference=None):
    """Return a checked cycle summary. The stage profile replays the smaller SQL control."""
    s = doc["sample"]
    cfg = load_settings({"FOCUS_MODE": "fixture", "FOCUS_ROLE": "app"})
    policy = load_policy_set(cfg).planning
    stations = _profile(doc, profile, policy)
    prices = _prices(SEED, stations)
    _require(
        s["validation"].keys() == doc["external_readback"].keys() == set(checks.PURPOSES),
        "purpose inventory",
    )
    checks._validity(s["validity"])
    checks._check_steps(s)
    checks._check_app_reuse(s)
    checks._check_binary_source(s)
    checks._check_inserts(s)
    checks._check_acquisition(s, step_budgets(policy))
    checks._check_dated(s, {"status": "ROWS", "rows": doc["shortages"]})
    checks._check_timing(s)
    checks.validate_board(s)
    _timeline(s)
    _frozen(s)
    rows = _inventory(doc, prices)
    plans = {p: _plan(doc, p, stations, prices, rows) for p in checks.PURPOSES}
    seen = set()
    _proofs(s, seen)
    _require(
        len(seen) == 8 and s["executable_board"]["named_people"] <= plans["EXECUTABLE"]["named_people"],
        "proof or lead roster inventory",
    )
    if reference is not None:
        _compare_reference(s, plans, reference, profile, policy)
    board = s["executable_board"]
    return {
        "fixture": True,
        "reference_matched": reference is not None,
        "release": doc["release"],
        "shortages": doc["shortages"],
        "model_mean_lines": sum(p[3] for p in prices.values()),
        "distinct_proofs": len(seen),
        "recovery": s["recovered"],
        "frozen": s["frozen"],
        "lead": board["engineering"],
        "manager": s["engineering"],
        "cycle_ms": s["total_ms"],
        "replay_ms": s["same_key_replay"]["ms"] if s["recovered"] else None,
        "warnings": s["window"]["flags"],
        "step_overruns": s["window"]["over_step_budget"],
        "worker_peaks_mib": s["peak_rss_mb"],
        "plans": plans,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path, nargs="?", default=HERE / "receipt.json")
    parser.add_argument("--reference", type=Path, default=HERE / "reference.json")
    args = parser.parse_args()
    result = audit(
        strict_loads(args.receipt.read_bytes()), reference=strict_loads(args.reference.read_bytes())
    )
    print(json.dumps(result, indent=2, sort_keys=True))
