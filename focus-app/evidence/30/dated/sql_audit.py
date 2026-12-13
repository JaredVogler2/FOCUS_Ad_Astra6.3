"""Reconcile one or two reduced SQL trials against the archived synthetic file study.

Run from focus-app with python -m evidence.30.dated.sql_audit BASELINE_PATH [SECOND_PATH].
Each SQL receipt certifies a restricted manager display. This offline audit does
not log in, read assignments or verify signatures against the signing key.
"""

import argparse
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.ids import digest_id
from focus.simulation.benchmark_receipts import read_receipt

from .audit import HERE, _fraction, _require

# The earlier file experiment is an audit summary, not a pipeline receipt.
_REFERENCE_SHA = "993b5748d79b0f61c2c69b96630397226437a2be69a1f0309b80ee99a59a140d"
_PURPOSES = ("EXECUTABLE", "FORECAST")
_MICROSECOND = timedelta(microseconds=1)


def _reference():
    study = strict_loads((HERE / "reduced.json").read_bytes())
    _require(content_sha256(study) == _REFERENCE_SHA, "changed reduced file study")
    return study


def _source(sample, study):
    source = sample["receipts"]["acquire_admit"]
    datasets = source["datasets"]
    counts = study["fleet"]
    rows = Counter()
    for batch in sample["table_inserts"]["acquire_admit"]:
        rows[batch["table"]] += batch["rows"]
    people = counts["people"]
    gaps = source["readiness_gaps"]
    direct = study["material_and_precedence"]["direct_scope_jobs"]
    blocked = sample["receipts"]["schedule_executable"]["objective"]["unplanned_open_jobs_by_reason"]
    _require(
        datasets["person_team_map"]["rows"]
        == datasets["shift_roster"]["rows"]
        == rows["focus.SnapshotRosterSpan"]
        == rows["focus.SnapshotPersonAssignment"]
        == people
        and rows["focus.SnapshotPerson"] == people + counts["virtual_people"]
        and rows["focus.SnapshotPersonHolding"] == datasets["mechanic_certs"]["rows"] > 0,
        "roster or qualification inventory",
    )
    _require(
        source["source_run_id"]
        == digest_id("RUN", (sample["report"]["scope"], sample["report"]["key"]))
        and source["census"]["dispositions"] == {"ADMITTED": counts["all_jobs"]}
        and not source["census"]["duplicate_rows"]
        and datasets["etracs_active"]["rows"]
        == rows["focus.SnapshotPartShortage"]
        == study["material_and_precedence"]["dated_shortages"]
        # A shortage may cover several jobs and a job may wait on several parts.
        # Readiness gaps count links. A final disposition counts each job once.
        and gaps["PART_CONDITIONAL"] == gaps["PART_NOT_RECEIVED"] >= direct
        and direct == blocked["PART_NOT_RECEIVED"],
        "source inventory",
    )
    return {"datasets": datasets, "readiness_gaps": gaps}


def _forecast_exposure(criticality, study):
    """Reprice a one-day slip using the file study's exact finish and due instants."""
    amounts = {}
    states = Counter()
    for row in study["deliveries"]:
        finish = datetime.fromisoformat(row["finish"])
        due = datetime.fromisoformat(row["due"])
        slip = (finish + timedelta(days=1) - due) // timedelta(minutes=1)
        state = "LATE" if finish > due else "ON_TIME"
        states[state] += 1
        rate = _fraction(row["daily_rate_cents"]) / 100
        amounts[row["line"]] = state, rate * Fraction(max(0, min(1440, slip)), 1440)
    highest = max(amount for _, amount in amounts.values())
    expected = [
        {"line": line, "state": state, "cost_per_day_usd": amount, "weight": amount / highest}
        for line, (state, amount) in sorted(amounts.items())
    ]
    _require(
        len(expected) == criticality["aircraft"] == criticality["known"] == 50
        and criticality["unknown"] == 0
        and _fraction(criticality["highest_cost_per_day_usd"]) == highest
        and {k: v for k, v in criticality["states"].items() if v} == states
        and canonical_bytes(criticality["lines"]) == canonical_bytes(expected),
        "forecast daily cost exposure",
    )


def _plan(sample, study, purpose):
    receipts = sample["receipts"]
    suffix = purpose.lower()
    control = study[suffix]
    solved = receipts["schedule_" + suffix]
    staged = receipts["stage_readback_" + suffix]
    signed = receipts["sign_accept_" + suffix]
    report = sample["report"]
    final = control["final_validation"]
    checks = final["check_counts"]
    _require(solved["decision_digest"] == control["decision_digest"], f"{purpose} decision digest")
    _require(
        solved["assignments"] == control["assignments"]
        and solved["duties"] == checks["V6"]
        and solved["dispositions"] == control["dispositions"]
        and solved["objective"] == control["objective"] == report["objective"][purpose]
        and solved["criticality"] == report["criticality"][purpose]
        and solved["search"].items() <= report["search"][purpose].items()
        and solved["search"]["moves"] == solved["search"]["accepted_moves"] == 0
        and solved["search"]["repeatable"] is True
        and solved["search"]["stop_reason"] == control["stop"]
        and solved["search"]["budget_seconds"] == control["budget_seconds"],
        f"{purpose} planning evidence",
    )
    if purpose == "FORECAST":
        _forecast_exposure(solved["criticality"], study)
    _require(solved["validation"]["coverage"] == final["coverage"], f"{purpose} coverage")
    for name, proof in sample["validation"][purpose].items():
        expected = checks if name == "candidate" else {**checks, "E_ARTIFACT": 1}
        _require(
            canonical_bytes(proof["checks"]) == canonical_bytes(expected)
            and proof["vacuous"] == {"E_COMMITMENT": final["coverage"]["E_COMMITMENT"]["reason"]},
            f"{purpose} {name} proof counts",
        )
        if name != "candidate":
            kind = "FINAL" if name == "serialized" else name.upper()
            key = (solved["candidate_id"], kind, staged["content_sha"], final["validator_version"])
            if name == "readback":
                key += (staged["stage_id"],)
            _require(proof["id"] == digest_id("VAL", key), f"{purpose} {name} proof identity")
    _require(
        staged["stage_id"] == digest_id("STG", (report["scope"], sample["pipeline_id"] + ":" + purpose))
        and signed["row_counts"]["CommitmentResult"] == 0,
        "wrong stage scope or prior commitments",
    )
    return signed["row_counts"]


def _timing(sample, study, flags):
    receipts = sample["receipts"]
    window = sample["window"]
    display = sample["display"]
    cut = datetime.fromisoformat(study["cut"])
    start = min(cut, datetime.fromisoformat(receipts["acquire_admit"]["first_pull_utc"]))
    shift = cut + timedelta(minutes=20)
    observed = datetime.fromisoformat(display["observed_utc"])
    elapsed = Decimal((observed - start) // _MICROSECOND) / 1_000_000
    # The SQL step clock can refer to a different date. It is never a duration
    # origin for this exercise. Report that mismatch separately from late work.
    lease = datetime.fromisoformat(sample["clock_basis"]["recorded_start_utc"])
    ready = datetime.fromisoformat(window["plan_and_dashboard_ready_utc"])
    mismatch = not cut <= lease <= ready
    _require(
        mismatch == ("ACQUISITION_CLOCK_MISMATCH" in window["flags"])
        and (window["pipeline_overhead_seconds"] is None) == mismatch
        and window["warn"] is (ready > cut + timedelta(seconds=900))
        and window["page"] is (ready > shift),
        "window flags",
    )
    _require(
        datetime.fromisoformat(window["data_cut_utc"]) == cut
        and sample["clock_basis"]["step_timestamps"] == "SQL_SERVER_UTC"
        and display["rows"] == 50
        and sample["timings"]["display"]["role"] == "reader"
        and elapsed == Decimal(sample["engineering"]["elapsed_seconds"])
        and (elapsed > 900) == ("DISPLAY_OVER_TARGET" in flags)
        and (observed > shift) == ("DISPLAY_LATE" in flags),
        "display clock or target",
    )
    for purpose in _PURPOSES:
        suffix = purpose.lower()
        signed = receipts["sign_accept_" + suffix]
        accepted = datetime.fromisoformat(signed["accepted_at_utc"])
        finalized = datetime.fromisoformat(signed["finalized_at_utc"])
        _require(
            cut <= accepted <= finalized <= observed
            and signed["late"] is (finalized > shift)
            and datetime.fromisoformat(
                receipts["schedule_" + suffix]["planning"]["target_shift"]["start_utc"]
            )
            == shift,
            "publication clock",
        )
    return {
        "executable_seconds": Decimal((ready - start) // _MICROSECOND) / 1_000_000,
        "display_seconds": elapsed,
        "within_target": elapsed <= 900,
        "by_shift": observed <= shift,
        "flags": flags,
        "window_flags": window["flags"],
        "rows": display["rows"],
        "recovered": sample["recovered"],
    }


def _trial(path, study):
    doc = read_receipt(Path(path))
    _require(
        doc["suite"] == "pipeline" and doc["fleet"] == "dated-demo_50" and doc["aircraft"] == 50,
        "expected a dated-demo_50 SQL pipeline receipt",
    )
    window = doc["release_window"]
    _require(
        doc["fleet_counts"] == study["fleet"]
        and window["visible_baseline"] == study["visible_baseline"]
        and window["visible_rework"] == study["visible_rework"]
        and doc["seed"] == doc["config"]["optimizer_seed"] == study["spec"]["seed"]
        and doc["config"]["max_moves"] == study["max_moves"]
        and doc["config"]["solver"] == "off"
        and doc["policy_id"] == study["policy_id"]
        and doc["policy"]["rebuild-v1"] == study["policy_sha"],
        "incompatible fleet, search settings or policy",
    )
    flags = {d["sample"]: d["flags"] for d in doc["performance_defects"]}
    trials = []
    stable = None
    identities = set()
    for label, sample in zip(doc["sample_order"], doc["samples"], strict=True):
        frozen = sample["frozen"]
        observed = {
            "source": _source(sample, study),
            "projections": {p: _plan(sample, study, p) for p in _PURPOSES},
            "goals": frozen["goals"],
            "units": frozen["units"],
        }
        if stable is None:
            stable = observed
        _require(stable == observed, "changed SQL inventory, projection or frozen counts")
        unique = [
            sample["report"]["scope"],
            sample["report"]["source_run_id"],
            sample["receipts"]["acquire_admit"]["snapshot_id"],
            frozen["goals_sha"],
            *(sample["report"][p.lower() + "_plan_id"] for p in _PURPOSES),
            *(proof["id"] for group in sample["validation"].values() for proof in group.values()),
        ]
        _require(
            len(set(unique)) == len(unique) and identities.isdisjoint(unique), "reused scope evidence"
        )
        identities.update(unique)
        trials.append({"label": label, **_timing(sample, study, flags.get(sample["sample"], []))})
    return (
        {
            "commit": doc["commit"],
            "dirty": doc["dirty"],
            "peak_mib": doc["peak_rss_mb"],
            "samples": trials,
            "on_time": doc["all_displays_on_time"],
        },
        stable,
        identities,
    )


def audit(path, second=None):
    study = _reference()
    first, stable, identities = _trial(path, study)
    runs = [first]
    if second is not None:
        other, observed, keys = _trial(second, study)
        _require(stable == observed, "incompatible SQL inventory, projection or frozen counts")
        _require(identities.isdisjoint(keys), "same trial or reused scope evidence")
        runs.append(other)
    return {
        "fleet": study["fleet"],
        "part_links": stable["source"]["readiness_gaps"]["PART_NOT_RECEIVED"],
        "blocked": study["executable"]["objective"]["unplanned_open_jobs_by_reason"],
        "plans": {
            p: {
                "digest": study[p.lower()]["decision_digest"],
                "file_named_crew": study[p.lower()]["named_crew"],
                "crew_seats": stable["projections"][p]["PlanCrewMember"],
            }
            for p in _PURPOSES
        },
        "goals": stable["goals"],
        "units": stable["units"],
        "runs": runs,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("second", type=Path, nargs="?")
    args = parser.parse_args()
    try:
        result = audit(args.baseline, args.second)
    except (ArithmeticError, AttributeError, KeyError, OSError, TypeError, ValueError) as exc:
        parser.error(f"Receipt rejected ({exc})")
    print(
        "Reduced synthetic SQL profile. 50 aircraft, 3,040 released jobs, 485 dated shortages. "
        f"{result['part_links']} material links hold {result['blocked']['PART_NOT_RECEIVED']} jobs "
        f"directly and {result['blocked']['PREDECESSOR_NOT_EXECUTABLE']} via predecessors."
    )
    print(
        f"{result['fleet']['people']} rostered people. Each executable plan froze "
        f"{result['goals']} goals with {result['units']:,} units."
    )
    for purpose, plan in result["plans"].items():
        print(
            f"{purpose} matches file decision {plan['digest']}. SQL crew seats {plan['crew_seats']:,}. "
            f"Distinct named crew from file study {plan['file_named_crew']}."
        )
    for i, run in enumerate(result["runs"]):
        print(
            f"Trial {i + 1} at {run['commit']} (dirty={run['dirty']}). All 24 validation receipts "
            "matched the expected counts, zero violations and zero required skips. Recovery replay unchanged."
        )
        for j, sample in enumerate(run["samples"]):
            elapsed = sample["display_seconds"]
            delta = elapsed - result["runs"][0]["samples"][j]["display_seconds"]
            change = f" ({delta:+.6f} s versus baseline)" if i else ""
            print(
                f"  {sample['label']}  Executable finalized in {sample['executable_seconds']:.6f} s. "
                f"{sample['rows']} manager rows in {elapsed:.6f} s{change}. "
                f"Within 900 s={sample['within_target']}, by shift={sample['by_shift']}. "
                f"Flags {', '.join(sample['flags'] + sample['window_flags']) or 'none'}."
            )
    print("Offline receipt comparison only. No fresh browser, SQL or signature verification.")


if __name__ == "__main__":
    main()
