"""Reconcile both SQL cycles with source terms, per-line release counts and file decisions."""

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from pathlib import Path

from focus.codec import strict_loads
from focus.config import load_settings
from focus.data.scale_fixture import SEED
from focus.ids import digest_id
from focus.pipeline_status import step_budgets
from focus.policy import load_policy_set
from focus.simulation import benchmark_pipeline as checks
from focus.simulation.release_window import expected

from ..board_next.audit import _proofs
from ..dated.audit import _midnight, _prices, _require
from ..denser_sql import compare as base

HERE = Path(__file__).resolve().parent
CUT = "2026-10-26T09:40:00Z"


def _minute(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)  # SQL datetime2 UTC
    minutes, remainder = divmod(stamp - datetime(1970, 1, 1, tzinfo=UTC), timedelta(minutes=1))
    _require(not remainder, "sub-minute SQL projection")
    return minutes


def _display(value):
    return Decimal(round(value * 100)) / 100


def _line(row, stations, terms, forecast, marginal):
    line = int(row["LineNumber"])
    code, model, operator, _, rate = terms
    _require(
        (row["CustomerCode"], int(row["MinorModel"]), row["OperatorName"]) == (code, model, operator)
        and row["RateAuthority"] == "ASSUMED"
        and Decimal(row["DailyRateCentsDisplay"]) == _display(rate),
        f"pricing for line {line}",
    )
    # Independent four-workday station calendar and two full local grace days.
    unload = date.fromisoformat(stations[-1][1])
    remaining = 3
    while remaining:
        unload += timedelta(days=1)
        remaining -= unload.weekday() < 5
    due = _midnight(unload + timedelta(days=3))
    _require(
        row["Cs744UnloadDate"] == unload.isoformat() and _minute(row["DueUtc"]) == due,
        f"due for line {line}",
    )
    jobs = 4 * sum(b + r for _, _, b, r in stations)
    placed = int(row["Placed"])
    missing = jobs - placed
    _require(
        int(row["OpenJobs"]) == int(row["N"]) == jobs
        and int(row["UnplannedOpenJobs"]) == missing
        and 0 <= placed <= jobs
        and (placed > 0) == (row["LastRelease"] is not None)
        and (not forecast or not missing),
        f"job inventory for line {line}",
    )
    if missing:
        _require(
            row["FinishState"] == row["CostState"] == "UNKNOWN"
            and row["CostUnknownReason"] == "COMPLETION_UNKNOWN"
            and row["MinutesLate"] is row["FinishUtc"] is marginal is None
            and row["ControllableCostCentsDisplay"] is row["UnavoidableCostCentsDisplay"] is None,
            f"invented completion for line {line}",
        )
        return None
    state = "CONDITIONAL" if forecast else "KNOWN"
    cutoff = _minute(CUT)
    earliest = max(_midnight(date.fromisoformat(day)) for _, day, b, r in stations if b or r)
    _require(
        row["FinishState"] == row["CostState"] == state
        and row["CostUnknownReason"] is None
        and row["FinishUtc"] == row["LastRelease"]
        and _minute(row["FinishUtc"]) >= max(earliest, cutoff),
        f"delivery for line {line}",
    )
    finish = _minute(row["FinishUtc"])
    late = max(0, finish - due)
    exposed = min(1440, max(0, finish + 1440 - due))
    penalty = rate * late / 1440
    fixed = rate * max(0, cutoff - due) / 1440
    _require(
        int(row["MinutesLate"]) == late
        and Decimal(row["ControllableCostCentsDisplay"]) == _display(penalty - fixed)
        and Decimal(row["UnavoidableCostCentsDisplay"]) == _display(fixed)
        and marginal is not None
        and Fraction(marginal["num"], marginal["den"]) * 100 == rate * exposed / 1440,
        f"minute cost for line {line}",
    )
    return late, penalty


def _plan(sample, readback, purpose, stations, prices, prior):
    suffix = purpose.lower()
    forecast = purpose == "FORECAST"
    solved = sample["receipts"]["schedule_" + suffix]
    signed = sample["receipts"]["sign_accept_" + suffix]
    _require(
        readback["plan"] == signed["plan_id"] == sample["report"][suffix + "_plan_id"]
        and solved["global_optimality_proven"] is False
        and solved["objective"]["cost_steering"] == ("full" if forecast else "partial")
        and all(solved[k] == prior[k] for k in ("decision_digest", "assignments", "duties"))
        and sum(solved["dispositions"].values()) == prior["dispositions"]
        and sample["validation"][purpose]["candidate"]["checks"] == prior["checks"]
        and prior["required_skips"] == prior["violations"] == 0,
        "file / SQL decisions or validation",
    )
    crews = readback["crews"]
    counts = signed["row_counts"]
    _require(
        crews == [[0, counts["PlanCrewMember"], 824 if forecast else 814, 50, solved["assignments"]]]
        and readback["crew_errors"] == 0
        and counts["PlanAssignment"] == solved["assignments"],
        "invalid crew or assignment inventory",
    )
    rows = readback["lines"]
    _require([int(row["LineNumber"]) for row in rows] == sorted(stations), "missing or duplicate line")
    _require(
        [item["line"] for item in solved["criticality"]["lines"]] == sorted(stations),
        "criticality inventory",
    )
    marginal = {item["line"]: item["cost_per_day_usd"] for item in solved["criticality"]["lines"]}
    total = Fraction(0)
    late = minutes = 0
    unknown = []
    for row in rows:
        line = int(row["LineNumber"])
        result = _line(row, stations[line], prices[line], forecast, marginal[line])
        if result is None:
            unknown.append(line)
        else:
            delay, penalty = result
            late += delay > 0
            minutes += delay
            total += penalty
    placed = sum(int(row["Placed"]) for row in rows)
    _require(
        placed == solved["dispositions"]["CONDITIONAL" if forecast else "SCHEDULED"]
        and unknown == solved["objective"]["aircraft_without_finish"]
        and len(unknown) == solved["objective"]["finish_unknown"] == (0 if forecast else 40)
        and prior["known_cents"] == {"num": total.numerator, "den": total.denominator},
        "coverage or total cost",
    )
    return {
        "placed": placed,
        "assignments": solved["assignments"],
        "named_people": crews[0][2],
        "named_seats": crews[0][1],
        "virtual_seats": sum(row[1] for row in crews if row[0]),
        "unknown_finish": len(unknown),
        "late": late,
        "late_minutes": minutes,
        "priced_subset_cents": prior["known_cents"],
        "priced_subset_usd": format(Decimal(round(total)) / 100, ".2f"),
    }


def load(path=HERE):
    return [strict_loads((path / f"receipt-{index}.json").read_bytes()) for index in (0, 1)]


def audit(docs):
    fixture = expected(50, dated=True, demo=True, cs722=True)
    stations = {item["line"]: item["stations"] for item in fixture["lines"]}
    prices = _prices(SEED, stations)
    file_run = strict_loads((HERE.parent / "collection_next/denser.json").read_bytes())
    prior = {trial["purpose"]: trial["facts"] for trial in file_run["trials"]}
    cfg = load_settings({"FOCUS_MODE": "fixture", "FOCUS_ROLE": "app"})
    budgets = step_budgets(load_policy_set(cfg).planning)
    digest = sha256((HERE / "compare.py").read_bytes()).hexdigest()
    seen, cycles = set(), []
    _require(len(docs) == 2, "pair required")
    for index, doc in enumerate(docs):
        sample = doc["sample"]
        source = sample["receipts"]["acquire_admit"]
        signed = sample["receipts"]["sign_accept_executable"]
        _require(
            doc["synthetic"] is doc["seal_observed"] is True
            and doc["driver_sha"] == digest
            and doc["trial"] == dict(base.OPTIONS, sample=index)
            and sample["sample"] == index
            and sample["window"]["data_cut_utc"] == CUT
            and sample["recovered"] is bool(index)
            and doc["shortages"] == 1646
            and doc["release"]
            == {
                k: 4 * fixture[k]
                for k in (
                    "visible_jobs",
                    "station_loaded",
                    "awaiting_station_load",
                    "lifetime_stress_jobs",
                    "visible_baseline",
                    "visible_rework",
                )
            }
            and source["census"]
            == {
                "lines": 50,
                "rows": 11588,
                "duplicate_rows": 0,
                "dispositions": {"ADMITTED": 11588},
            }
            and checks._digest(sample["frozen"]["goals_sha"])
            and source["source_run_id"]
            == sample["report"]["source_run_id"]
            == digest_id("RUN", (sample["report"]["scope"], sample["report"]["key"]))
            and source["snapshot_id"] == "SNP-" + source["snapshot_sha"]
            and sample["frozen"]["goals"] == signed["goals"] == 93
            and sample["frozen"]["units"] == signed["units"] == 3185,
            "input, shift or recovery mismatch",
        )
        base.verify(doc)
        checks._validity(sample["validity"])
        checks._check_acquisition(sample, budgets)
        _proofs(sample, seen)
        board = sample["executable_board"]
        _require(
            board["checked"] == board["goal_units"] == 44
            and board["counts"] == {"actions": 44, "dispatchable": 22, "blocked": 22, "unchecked": 0}
            and board["named_people"] == 8
            and sample["display"]["rows"] == 50,
            "incomplete authorized display",
        )
        plans = {
            purpose: _plan(
                sample, doc["external_readback"][purpose], purpose, stations, prices, prior[purpose]
            )
            for purpose in ("EXECUTABLE", "FORECAST")
        }
        cycles.append(
            {
                "recovery": sample["recovered"],
                "lead_s": board["engineering"]["elapsed_seconds"],
                "manager_s": sample["engineering"]["elapsed_seconds"],
                "cycle_ms": sample["total_ms"],
                "replay_ms": sample["same_key_replay"]["ms"] if index else None,
                "worker_peaks_mib": sample["peak_rss_mb"],
                "warnings": sample["window"]["flags"],
                "step_overruns": sample["window"]["over_step_budget"],
                "search_flags": {
                    k: sample["receipts"]["schedule_" + k]["search"]["flags"]
                    for k in ("executable", "forecast")
                },
                "plans": plans,
            }
        )
    a, b = (doc["sample"] for doc in docs)
    _require(
        all(docs[0][k] == docs[1][k] for k in ("setup_ns", "commit", "source_sha", "config"))
        and a["report"]["scope"].rsplit(":", 1)[0] == b["report"]["scope"].rsplit(":", 1)[0]
        and all(a["report"][k] != b["report"][k] for k in ("scope", "pipeline_id", "source_run_id"))
        and a["decision_digest"] == b["decision_digest"]
        and cycles[0]["plans"] == cycles[1]["plans"],
        "independent scopes or repeated decisions",
    )
    return {
        "fixture": True,
        "model_mean_lines": sum(p[3] for p in prices.values()),
        "distinct_proofs": len(seen),
        "cycles": cycles,
    }


if __name__ == "__main__":
    print(json.dumps(audit(load()), indent=2, sort_keys=True))
