"""Paired synthetic skip stress. This is an audit, never an alternative grade."""

import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import asdict
from fractions import Fraction
from pathlib import Path

from focus.codec import content_sha256
from focus.data.fullscale_fixture import FleetSpec
from focus.sim.runner import simulate
from focus.sim.traits import FloorSpec, TeamTraits
from tools.scoring_lab.candidates import SC0, candidate, score
from tools.scoring_lab.components import extended, pool
from tools.scoring_lab.facts import grading, read_sim

from ..horizon.shifts import SEED, study

FLEET = FleetSpec(
    aircraft=50,
    seed=SEED,
    baseline_tasks=16,
    rework_tasks=10,
    release_lead_days=30,
    horizon_days=70,
    cs722_profile=True,
    rework_weights=(1, 1, 4, 4),
    etrac_dates="complete",
)
FLOOR = FloorSpec(pull_ahead=1.0, idle_threshold_minutes=0, pull_horizon_minutes=1440)
MODES = ("NONE", "IN_SEQUENCE")
PROPOSAL = candidate("SC2", Fraction(3, 10))


def traits(mode):
    trait = TeamTraits(
        "GATING-15", skip_share=0.15, skip_selector="GATING", backfill=mode, pull_ahead=1.0
    )
    return dict.fromkeys(FLEET.teams, trait)


def generate(folder, mode):
    folder.mkdir()
    result = simulate(
        folder / "floor.db",
        days=2,
        fleet=FLEET,
        seed=SEED,
        max_moves=0,
        max_repairs=0,
        traits=traits(mode),
        floor=FLOOR,
    )
    (folder / "run.json").write_text(json.dumps(result))


def check_design(db, receipt, mode):
    expected = {team: asdict(t) for team, t in traits(mode).items()}
    assert receipt["profile"] == {
        "fleet": json.loads(json.dumps(asdict(FLEET), default=str)),
        "floor": asdict(FLOOR),
        "max_moves": 0,
        "max_repairs": 0,
        "traits_enabled": True,
    }
    assert receipt["traits"] == expected and not receipt["disruptions"]
    assert receipt["days"] == 2 and receipt["planning"] == "auto"
    assert receipt["fleet_seed"] == receipt["seed"] == SEED
    assert receipt["policy_sha"] == grading().semantic_sha
    rows = list(db.execute("SELECT * FROM method_trait"))
    assert len(rows) == len(expected) + 1
    assert {r["team"] for r in rows} == {*expected, "QA"}
    for row in rows:
        treatment = expected.get(row["team"])
        assert json.loads(row["traits"]) == treatment and row["disruption"] is None
        assert row["archetype"] == (treatment["name"] if treatment else None)


def summarize(records, work):
    values = [extended(r) for r in records]  # Checks exact parity with stored scores
    assert not any(c.reasons or c.tier_unknown_spm for c in values)
    assert all(r.stored_status in {"neutral", "demonstration"} for r in records)
    assert sum(r.harm.worked_minutes for r in records) == sum(work.values())
    total = pool(values)
    assert total.U == total.Uc
    skips = [u for r in records for u in r.units if u.skipped_by_choice]
    matched = 0
    changed = 0
    examples = []
    for r, c in zip(records, values, strict=True):
        # Matching across teams or shifts would even charge QA's unrelated surplus.
        overlap = min(c.Uc, c.S_M)
        matched += overlap
        alt = score(c, PROPOSAL, grading())
        assert alt.status == r.stored_status
        changed += alt.rounded != r.stored_score
        if not overlap:
            assert alt.rounded == r.stored_score
        if c.Uc:
            examples.append(
                {
                    "team": r.team,
                    "shift": r.shift_id,
                    "spm": {k: str(getattr(c, k)) for k in ("B", "E", "Cp", "Uc", "S_M", "O")},
                    "same_shift_overlap_spm": str(overlap),
                    "chosen_must_skip_spm": str(
                        sum(u.spm for u in r.units if u.skipped_by_choice and u.tier == "MUST")
                    ),
                    "demo": str(r.stored_score),
                    "sc2": str(alt.rounded),
                }
            )
    return {
        "team_shifts": Counter(r.stored_status for r in records),
        "units": Counter(u.status for r in records for u in r.units),
        "skip_counts": Counter(u.tier for u in skips),
        "skip_spm": {
            t: str(sum(u.spm for u in skips if u.tier == t)) for t in ("MUST", "PLAN", "FILL")
        },
        "worked_person_minutes": work,
        "spm": {k: str(getattr(total, k)) for k in ("B0", "B", "E", "D", "Cp", "U", "Uc", "S_M", "O")},
        "pooled_demo": str(score(total, SC0, grading()).rounded),
        "same_shift_overlap_spm": str(matched),
        "sc2_changed_shifts": changed,
        "offplan_shifts": examples,
    }


def examine(folder, mode):
    path = folder / "floor.db"
    receipt = json.loads((folder / "run.json").read_bytes())
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        check_design(db, receipt, mode)
        cuts = study(db, receipt)["shifts"]
        waits = dict(
            db.execute("""
            SELECT root_cause, SUM(person_minutes) FROM exec_wait
            WHERE blocking_team<>team GROUP BY root_cause""")
        )
        hours = {"production": {"planned": 0, "extra": 0}, "QA": {"planned": 0, "extra": 0}}
        for team, extra, minutes in db.execute("""
            SELECT team, offplan, SUM(worked_minutes) FROM exec_work GROUP BY team,offplan"""):
            hours["QA" if team == "QA" else "production"]["extra" if extra else "planned"] += minutes
        units = {
            (r["team"], r["shift_id"], r["phase_id"], r["segment"], r["unit_id"]): dict(r)
            for r in db.execute("""
                SELECT u.team,u.shift_id,u.phase_id,g.segment,u.unit_id,u.status,u.spm,
                       u.reasons,u.skipped_by_choice,u.line,u.tier
                FROM perf_unit u JOIN plan_goal_unit g USING(goal_id,unit_id,phase_id)""")
        }
        assert len(units) == db.execute("SELECT COUNT(*) FROM perf_unit").fetchone()[0]
        pulls = list(
            db.execute("""
            SELECT w.team,w.phase_id,w.shift_id,a.shift_id AS future,w.line,a.spm,w.worked_minutes
            FROM exec_work w JOIN perf_team_shift s USING(team,shift_id)
            JOIN plan_assignment a USING(assignment_id,plan_id,phase_id,team,line)
            JOIN perf_offplan o ON (o.shift_id,o.team,o.phase_id,o.line,o.spm)
                             = (w.shift_id,w.team,w.phase_id,w.line,a.spm)
            WHERE w.offplan AND w.status='EARNED' AND o.oos_by_choice=0""")
        )
    records = list(read_sim(path))
    assert len(records) == 186 == len({(r.team, r.shift_id) for r in records})
    assert sum(r.harm.blocked_minutes_imposed for r in records) == waits["TEAM"]
    assert sum(len(r.offplan) for r in records) == len(pulls)
    report = {"cross_team_wait_person_minutes": waits}
    for scope, work in hours.items():
        report[scope] = summarize([r for r in records if (r.team == "QA") == (scope == "QA")], work)
    return report, cuts, units, pulls, {(r.team, r.shift_id): r.stored_score for r in records}


def compare(none, in_sequence):
    if not __debug__:
        raise RuntimeError("Assertions required for the simulation audit")
    control, first, before, _, prior = examine(none, "NONE")
    treatment, second, after, pulls, current = examine(in_sequence, "IN_SEQUENCE")
    assert control["QA"] == treatment["QA"]
    assert prior.keys() == current.keys()
    examples = treatment["production"]["offplan_shifts"]
    assert {k for k in prior if prior[k] != current[k]} == {(r["team"], r["shift"]) for r in examples}
    for r in examples:
        r["demo_without_pull"] = str(prior[r["team"], r["shift"]])
    assert before.keys() == after.keys()
    assert {k for k in before if before[k]["skipped_by_choice"]} == {
        k for k in after if after[k]["skipped_by_choice"]
    }
    digests, memberships, forecasts = [], [], []
    for a, b in zip(first, second, strict=True):
        assert a["shift_id"] == b["shift_id"]
        assert a["membership_sha"] == b["membership_sha"]
        memberships.append(a["membership_sha"])
        for purpose in ("EXECUTABLE", "FORECAST"):
            digest = a["plans"][purpose]["decision_digest"]
            assert digest == b["plans"][purpose]["decision_digest"]
            digests.append(digest)
        assert a["finish_minutes_utc"] == b["finish_minutes_utc"]
        assert a["forecast_cents"] == b["forecast_cents"]
        forecasts.append(
            {
                "shift": a["shift_id"],
                "known_finishes": a["plans"]["FORECAST"]["known_finish"],
                "fleet_cents": a["forecast_cents"],
            }
        )
    # Track the sole disposition change by the exact frozen unit, then match the
    # earlier credited first segment to the future assignment on the same phase.
    (key,) = [k for k in before if before[k]["status"] != after[k]["status"]]
    unit = after[key]
    assert before[key]["status"] == "EARNED" and unit["status"] == "MISSED"
    assert not unit["skipped_by_choice"] and unit["segment"] == 1
    assert json.loads(unit["reasons"]) == ["COMPLETION_CREDITED_ELSEWHERE_OR_LATE"]
    (pull,) = [
        p
        for p in pulls
        if p["future"] == unit["shift_id"]
        and all(p[k] == unit[k] for k in ("team", "line", "phase_id", "spm"))
    ]
    assert pull["shift_id"] < pull["future"]
    return {
        "synthetic": True,
        "seed": SEED,
        "policy": grading().semantic_sha,
        "matched_decisions": len(digests),
        "decisions_sha256": content_sha256(digests),
        "membership_sha256": content_sha256(memberships),
        "common_forecasts": forecasts,
        "shifted_segment": {
            "team": pull["team"],
            "line": pull["line"],
            "segment": unit["segment"],
            "early_shift": pull["shift_id"],
            "planned_shift": pull["future"],
            "spm": str(Fraction(unit["spm"])),
            "worked_person_minutes": pull["worked_minutes"],
            "tier": unit["tier"],
            "skipped_by_choice": bool(unit["skipped_by_choice"]),
            "NONE": before[key]["status"],
            "IN_SEQUENCE": unit["status"],
            "reason": json.loads(unit["reasons"])[0],
        },
        "NONE": control,
        "IN_SEQUENCE": treatment,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("none", type=Path)
    parser.add_argument("in_sequence", type=Path)
    parser.add_argument("--generate", action="store_true", help="Create both new run directories first")
    args = parser.parse_args()
    if args.generate:
        for directory, mode in zip((args.none, args.in_sequence), MODES, strict=True):
            generate(directory, mode)
    print(json.dumps(compare(args.none, args.in_sequence), indent=2, sort_keys=True))
