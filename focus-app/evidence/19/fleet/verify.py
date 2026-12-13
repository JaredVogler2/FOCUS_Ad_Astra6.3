"""Compare saved shift trials and independently recompute grace periods and penalties."""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from zoneinfo import ZoneInfo


def amount(cents):
    return Fraction(cents["num"], cents["den"])


def prices(report):
    facts = report["economics"]
    known, unknown = Fraction(), 0
    assert len({r["line"] for r in facts["lines"]}) == 50
    estimated = 0
    for row in facts["lines"]:
        unload = date.fromisoformat(row["cs744_unload"])
        threshold = datetime.combine(
            unload + timedelta(days=3), datetime.min.time(), ZoneInfo("America/New_York")
        )
        assert row["due_local"] == threshold.isoformat()
        assert row["pricing"] in {"model_estimate", "exact_rate"}
        estimated += row["pricing"] == "model_estimate"
        daily = amount(row["daily_cents"])
        assert daily > 0
        if row["finish_minute"] is None:
            assert row["penalty_cents"] is row["delay_minutes"] is None
            unknown += 1
            continue
        delay = max(0, row["finish_minute"] - int(threshold.timestamp()) // 60)
        assert delay == row["delay_minutes"]
        penalty = daily * Fraction(delay, 1440)
        assert penalty == amount(row["penalty_cents"])
        known += penalty
    assert unknown == facts["unknown_completions"]
    assert known == amount(facts["known_subtotal_cents"])
    assert estimated == facts["model_estimates"] == 10


def verify(row):
    assert row["synthetic"] and row["shift"] in (1, 2)
    assert row["profile"]["baseline_tasks"] == 12 and row["profile"]["rework_tasks"] == 4
    for purpose in ("executable", "forecast"):
        report = row[purpose]
        if row["shift"] == 1 and purpose == "forecast":
            assert report is None
            continue
        publication = report["publication"]
        assert publication["purpose"] == purpose.upper() and publication["current"]
        assert publication["plan_id"] == report["manifest"]["plan_id"]
        assert publication["counts"] == report["manifest"]["counts"]
        assert (
            publication["counts"]["PlanJobDisposition"] == 800
            and publication["counts"]["PlanAircraftOutcome"] == 50
        )
        assert (
            report["manifest"]["signature_verified_by_signer"]
            and report["manifest"]["changed_hash_refused"]
        )
        assert (
            publication["manifest_sha"]
            == report["manifest"]["signed_manifest_sha"]
            == report["manifest"]["stored_rows_sha"]
        )
        assert report["plan_signature_verified"] and report["stage_equals_transfer"]
        assert report["frozen_goals_verified"] == publication["goals"]
        assert (publication["units"] > 0) == (purpose == "executable")
        assert not report["crew_overlaps"] and not report["cross_aircraft_dependencies"]
        assert sum(report["scheduling"]["dispositions"].values()) == 800
        assert set(report["validation"]) == {"FINAL", "DETACHED", "READBACK"}
        for key, check in {"CANDIDATE": report["candidate_check"], **report["validation"]}.items():
            assert check["groups"] == (15 if key == "CANDIDATE" else 16)
            assert not (check["required_skips"] or check["violations"])
        assert report["validation"]["READBACK"]["id"] == publication["readback_validation_id"]
        assert (
            publication["counts"]["CommitmentResult"]
            == report["readback_coverage"]["E_COMMITMENT"]["items"]
        )
        prices(report)
    checks = row["dispatch"]
    assert checks["status"] == "ok" and checks["plan_id"] == row["executable"]["publication"]["plan_id"]
    assert len({q["assignment_id"] for q in checks["checks"]}) == 2
    for check in checks["checks"]:
        assert not check["required_skips"] and check["validation_persisted"]
        assert check["source_run_id"] == row["source"]
        assert check["allowed"] == (not check["reasons"]) == (not check["repair_stored"])


def pair(first, second):
    assert first["shift"] == 1 and second["shift"] == 2
    for item in (first, second):
        verify(item)
    reference = json.loads((Path(__file__).parents[2] / "18/fleet/contingency.json").read_bytes())
    for shift, key in ((first, "full"), (second, "repair")):
        expected = reference[key]
        assert shift["facts"] == expected["facts"]
        for field in (
            "scheduling",
            "economics",
            "workers_on_multiple_lines",
            "assignments_per_aircraft",
        ):
            assert shift["executable"][field] == expected[field], (shift["shift"], field)
    assert first["source"] != second["source"] and first["snapshot"] != second["snapshot"]
    assert first["frozen_executable_digest"] == second["rechecked_prior_digest"]
    prior = first["executable"]["publication"]
    repair = second["executable"]
    assert prior["head_version"] == 1 and repair["publication"]["head_version"] == 2
    assert (
        repair["commitments"]["head_at_admission"]
        == repair["commitments"]["head_at_schedule"]
        == prior["plan_id"]
    )
    assert sum(repair["commitments"]["outcomes"].values()) == prior["counts"]["PlanAssignment"]
    assert repair["commitments"]["outcomes"]["CREW_CHANGED"] == len(second["relief"]) == 8
    assert repair["scheduling"]["dispositions"] == {"SCHEDULED": 788, "VERIFIED_COMPLETE": 12}
    (absent,) = second["facts"]["attendance"]
    relief = second["facts"]["extra_certification"]
    assert absent["PRESENT"] is False and relief["CERT_CODE"] == "SKILL"
    for change in second["relief"]:
        assert change["start"] == change["previous_start"]
        assert absent["BEMS_ID"] in change["previous_crew"] and absent["BEMS_ID"] not in change["crew"]
        assert relief["BEMS_ID"] in change["crew"]
    observations = second["forecast"]["publication"]["delivery"]
    assert len({r[0] for r in observations["decisions"]}) == observations["aircraft_observed"] == 50
    print(
        "Verified three publications, 150 priced aircraft records, two shift cuts and four dispatch decisions."
    )


if __name__ == "__main__":
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("shifts.jsonl")
    pair(*(json.loads(line) for line in source.read_text().splitlines()))
