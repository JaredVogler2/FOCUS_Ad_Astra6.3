"""Offline reconciliation of the three normal paths and exceptional recovery."""

from datetime import datetime, timedelta

from focus.codec import content_sha256
from focus.simulation import benchmark_pipeline as checks
from focus.simulation.benchmark_receipts import PURPOSES
from tools.benchmark_cycle import _require

from ..pull_to_display import timeline
from ..released_fleet.extended import OPTIONS
from .orders import MODES, NORMAL, RECOVERY
from .scenario import CUTOFF, NEXT, PILOT, PRIMARY

US = timedelta(microseconds=1)


def history(sample):
    """Bind the complete prior head and source to the next cut without transporting credentials."""
    signed = {}
    for purpose in PURPOSES:
        receipt = sample["receipts"]["sign_accept_" + purpose.lower()]
        signed[purpose] = {
            "plan_id": receipt["plan_id"],
            "accepted_at_utc": receipt["accepted_at_utc"],
            "finalized_at_utc": receipt["finalized_at_utc"],
            "acceptance": sample["acceptance"][purpose],
        }
    signed["EXECUTABLE"]["goals_sha"] = sample["frozen"]["goals_sha"]
    return {"heads": signed, "previous": sample["observations"]["derived"]}


def _checks(doc):
    s, config = doc["sample"], doc["config"]
    arm, size = doc["arm"], doc["jobs"]
    prior = arm == "prior"
    _require(doc["synthetic"] is True and not doc["dirty"] and doc["options"] == OPTIONS)
    _require(
        config["max_moves"] == 400
        and config["max_repairs"] == 20
        and config["engine_requested"] == "native"
        and config["solver"] == "off"
        and config["planning"] == ("full" if prior else "auto")
        and doc["experiment"]["mode"] == "POLICY_DEFAULTS"
        and not doc["experiment"]["overrides"]
        and s["sample"] == 0
        and s["paired_input_reuse"]
        and not s["recovered"]
        and s["synthetic"] is True
        and size in (PILOT, PRIMARY)
        and (doc["scenario"] == "prior" if prior else doc["scenario"] in ("quiet", "high"))
        and (doc["base"] is None) == prior,
        "TRIAL_POLICY_MISMATCH",
    )
    checks._validity(s["validity"])
    checks._check_acquisition(s, doc["step_budgets"])
    checks._check_steps(s)
    checks._check_inserts(s)
    obs = s["observations"]
    a = s["receipts"]["acquire_admit"]
    counts = s["fleet_counts"]
    census = a["census"]
    info = obs["derived"]
    exchange = obs["exchange"]
    feeds = obs["feeds"]
    _require(
        a["head_version"] == (1 if prior else 2)
        and datetime.fromisoformat(a["cutoff"]) == (CUTOFF if prior else NEXT)
        and datetime.fromisoformat(a["first_pull_utc"]) == datetime.fromisoformat(obs["first_pull_utc"])
        and a["snapshot_id"] == "SNP-" + a["snapshot_sha"] == info["snapshot_id"]
        and len(feeds) == 46
        and info["order_sha"] == feeds["master_task_list"][4] == exchange["content_sha"]
        and sum(census["dispositions"].values())
        == census["rows"]
        == size
        == a["datasets"]["master_task_list"]["rows"]
        == feeds["master_task_list"][0]
        == exchange["rows"]
        == counts["all_jobs"]
        == info["reused"] + info["recomputed"]
        and counts["open_jobs"] == size - (0 if prior else 1)
        and counts["aircraft"] == census["lines"] == 50
        and not census["duplicate_rows"]
        and not any(census["dispositions"].get(k) for k in ("EXCLUDED", "QUARANTINED"))
        and not a["readiness_gaps"].get("SOURCE_ROW_INVALID")
        and exchange["mode"] == ("direct_sql" if arm == "full" else MODES[arm]),
        "TRIAL_INPUT_MISMATCH",
    )
    if arm == "reuse":
        _require(0 < info["reused"] < size and info["recomputed"] > 0)
    else:
        _require(info["reused"] == 0)
    if not prior and arm != "full":
        changes = exchange["changes"]
        _require(
            changes["deleted"] == changes["inserted"] > 1
            and changes["backdated"] is True
            and changes["unchanged"] + changes["updated"] + changes["inserted"] == size
            and changes["updated"] >= 2
            and (changes["updated"] > size // 2) == (doc["scenario"] == "high")
            and exchange["start_utc"] == a["cutoff"],
            "INVALID_INTERVAL",
        )
    for purpose in PURPOSES:
        solved = s["receipts"]["schedule_" + purpose.lower()]
        planning = solved["planning"]
        _require(planning["requested"] == config["planning"])
        if prior:
            _require(solved["mode_ran"] == "FULL_SOLVE")
        else:
            _require(solved["mode_ran"] in ("FULL_SOLVE", "REPAIR"))
            _require(solved["mode_reason"] and planning["target_shift"]["number"] == 2)
        checks._check_plan(
            s, purpose, config, expected_mode=solved["mode_ran"], expected_version=1 if prior else 2
        )
    checks._check_dated(s, a["datasets"]["etracs_active"], verified_complete=0 if prior else 1)
    board = s["executable_board"]
    if not prior:
        old = doc["base"]["heads"]["FORECAST"]
        _require(
            board["prior_forecast"]
            == {
                "plan_id": old["plan_id"],
                "head_version": 1,
                "accepted_at": old["accepted_at_utc"],
                "manifest_ok": True,
            }
            and board["prior_forecast"]["plan_id"] != s["receipts"]["sign_accept_forecast"]["plan_id"],
            "PRIOR_HEADER_MISMATCH",
        )
    else:
        _require("prior_forecast" not in board)
    _require(s["frozen"]["units"] == s["receipts"]["sign_accept_executable"]["units"] > 0)
    _require(checks._digest(s["frozen"]["goals_sha"]))


def verify(doc):
    _checks(doc)
    s, arm = doc["sample"], doc["arm"]
    obs = s["observations"]
    row = timeline._sample(doc, s, arm)
    t = s["timings"]
    start, cut = map(datetime.fromisoformat, (row["start_utc"], row["cutoff_utc"]))
    finish = t["project_forecast"]["cumulative_ms"]
    begin = t["schedule_forecast"]["cumulative_ms"] - t["schedule_forecast"]["wall_ms"]
    forecast_us = (cut - start) // US + finish * 1000
    _require(row["lead"]["elapsed_us"] < forecast_us <= row["manager"]["elapsed_us"])
    normal = arm in NORMAL
    # Report the 900 s verdict only for ordinary pre-shift lead displays.
    lead = row["lead"].pop("within_900s")
    row["manager"].pop("within_900s")
    clocks = {
        "cycle": "normal" if normal else "recovery" if arm == RECOVERY else "initial",
        "lead_900s": lead if normal else None,
        "forecast_us": (finish - begin) * 1000,
        "forecast_from_start_us": forecast_us,
        "signed_20min": row["operational_window"],
        "lead_20min": row["lead"]["by_shift"],
        "manager_20min": row["manager"]["by_shift"],
    }
    fixed = ("moves", "accepted_moves", "max_moves", "max_repairs", "stop_reason", "repeatable")
    hashes = {
        "feed_sha": content_sha256(obs["feeds"]),
        "derived_sha": obs["derived"]["derived_sha"],
        "input_sha": row["input_profile_sha"],
        "decision_sha": row["decision_sha"],
        "lead_sha": s["executable_board"]["display_values_sha"],
        "fleet_sha": s["display"]["display_values_sha"],
        "review": s["decision_review"],
        "checks": {
            p: {k: [v["checks"], v["vacuous"]] for k, v in proof.items()}
            for p, proof in s["validation"].items()
        },
        "base": content_sha256(doc["base"]),
        "policy": doc["policies"],
        "config": doc["config"],
        "scope": s["report"]["scope"],
        "inventory": s["fleet_counts"],
    }
    searches = {}
    for p in PURPOSES:
        solve = s["receipts"]["schedule_" + p.lower()]
        searches[p] = {k: solve["search"][k] for k in fixed}
        searches[p]["mode"] = solve["mode_ran"]
        searches[p]["reason"] = solve["mode_reason"]
    return {
        "arm": arm,
        "scenario": doc["scenario"],
        "jobs": doc["jobs"],
        "commit": doc["commit"],
        "clocks": clocks,
        "timeline": row,
        "source": obs["exchange"],
        "derived": obs["derived"],
        "master_sql_us": obs["independent_master_sql_us"],
        "storage": obs["resident_bytes"],
        "comparisons": hashes,
        "search": searches,
        "validation": s["validity"],
    }


def compare(control, candidate):
    _require(
        control["arm"] == "full"
        and candidate["arm"] in (*NORMAL[1:], RECOVERY)
        and all(control[k] == candidate[k] for k in ("jobs", "scenario", "commit")),
        "UNMATCHED_TREATMENT",
    )
    diff = [
        k for k in control["comparisons"] if control["comparisons"][k] != candidate["comparisons"][k]
    ]
    equal_search = control["search"] == candidate["search"]
    repeatable = all(s["repeatable"] for d in (control, candidate) for s in d["search"].values())
    return {
        "scenario": control["scenario"],
        "arm": candidate["arm"],
        "differences": diff,
        "identical_search_work": equal_search,
        "repeatable": repeatable,
        "eligible_for_timing": not diff and equal_search and repeatable and candidate["arm"] in NORMAL,
    }
