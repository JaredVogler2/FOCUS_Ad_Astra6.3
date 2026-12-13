"""Bounded Stage 22 fixture replay of effective-dated ownership and physical position."""

import argparse
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from importlib import import_module
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.codec import canonical_bytes, content_sha256, decode_canonical, strict_loads
from focus.config import load_settings
from focus.contracts.evaluation import Components
from focus.contracts.events import OffplanFact, OosFact, UnitFact
from focus.data.history_store import TeamShift
from focus.performance import history, score
from focus.runtime import build_services

HERE = Path(__file__).resolve().parent
RULES = json.loads((HERE / "assignments.json").read_text())
SCOPE = "SITE=DEMO;PROGRAM=787"
BUILDING = "Building A"
GRANT = frozenset({"PROD-A", "PROD-B", "QA"})
UNASSIGNED = "UNASSIGNED"
FIELDS = ("B0", "B", "E", "D", "Cp", "U", "Uc", "O", "oos_affected")


def require(ok, code):
    if not ok:
        raise ValueError(code)


def maps(sample, at):
    def active(interval):
        lo, hi = map(datetime.fromisoformat, RULES["intervals"][interval])
        require(lo < hi, "INVALID_INTERVAL")
        return lo <= at < hi

    owners, positions = {}, {}
    for team, interval, site, owner in RULES["owners"]:
        if active(interval):
            require(team not in owners, "AMBIGUOUS_OWNER")
            owners[team] = (site, owner)
    for *phase, interval, position in sample["phases"]:
        if active(interval):
            require(tuple(phase) not in positions, "AMBIGUOUS_POSITION")
            positions[tuple(phase)] = position
    return owners, positions


def authorize(sample, grant):
    """Deny partial or cross-building grants before opening either fixture."""
    require(RULES["synthetic"] is True, "SYNTHETIC_REQUIRED")
    owners, positions = maps(sample, datetime.fromisoformat(RULES["start"]))
    teams = set(sample["teams"])
    if not teams or not teams <= grant or any(owners.get(t, (None,))[0] != BUILDING for t in teams):
        raise PermissionError("OUT_OF_SCOPE")
    return owners, positions


def phase_key(phase):
    return phase.job.line, phase.job.native_id, phase.kind, phase.ordinal


def decode(data, kind):
    return decode_canonical(canonical_bytes(data), kind)


@dataclass(frozen=True)
class Allocation:
    team: str
    phase: tuple
    components: Components
    sequence_events: int
    offplan: bool = False


def partition(e, data, policy, seen):
    """Join each signed earning unit to its own sealed job projection and sequence entries."""
    shift = decode(data["shift"], TeamShift)
    require(shift.window_start_utc == datetime.fromisoformat(RULES["start"]), "WRONG_SHIFT")
    require(
        len(shift.jobs) <= 32
        and len(data["oos"]) <= 32
        and len(data["unit_facts"]) + len(data["offplan"]) == len(shift.jobs),
        "FIXTURE_LIMIT",
    )
    units = [decode(r, UnitFact) for r in data["unit_facts"]]
    extra = [decode(r, OffplanFact) for r in data["offplan"]]
    jobs = {j.unit_id: j for j in shift.jobs if j.unit_id}
    require(len(jobs) == len(units) == len(shift.jobs) - len(extra), "UNIT_COVERAGE")
    by_unit = defaultdict(list)
    for raw in data["oos"]:
        event = decode(raw, OosFact)
        require(event.goal_id == e.goal_id and event.unit_id in jobs, "ORPHAN_SEQUENCE")
        by_unit[event.unit_id].append(event)
    result = []
    for unit in units:
        require(unit.goal_id == e.goal_id and unit.unit_id not in seen, "WRONG_OR_DUPLICATE_UNIT")
        seen.add(unit.unit_id)
        job = jobs[unit.unit_id]
        require(job.minutes == unit.standard_person_minutes, "UNIT_MINUTES")
        phase = job.line_number, job.soi, job.phase_kind, job.phase_ordinal
        events = by_unit[unit.unit_id]
        require(all(phase_key(v.work) == phase for v in events), "SEQUENCE_PHASE_MISMATCH")
        c = score.components((unit,), (), events, policy)
        result.append(Allocation(e.team, phase, c, len(events)))
    for row in extra:
        require(row.event_id not in seen and (row.team, row.shift_id) == (e.team, e.shift_id), "EXTRA")
        seen.add(row.event_id)
        result.append(
            Allocation(e.team, phase_key(row.phase), score.components((), (row,), (), policy), 0, True)
        )
    total = score.pooled(a.components for a in result)
    require(total == e.components, "TEAM_COMPONENT_MISMATCH")
    status, value, _ = score.score_trace(total, policy, data["coverage"])
    require((status, value) == (e.status, e.result), "TEAM_SCORE_MISMATCH")
    return result


def number(x):
    return x if x is None else x.numerator if x.denominator == 1 else str(x)


def compact(c, status, result, count):
    return {
        "records": count,
        **{name: number(getattr(c, name)) for name in FIELDS},
        "status": status,
        "demo_score": str(result.score) if result else None,
    }


def summarize(allocations, positions, owners, evaluations, policy):
    grouped, team_cells, owner_cells = defaultdict(list), defaultdict(list), defaultdict(list)
    split = defaultdict(lambda: defaultdict(list))
    for a in allocations:
        key = positions.get(a.phase, UNASSIGNED)
        grouped[key].append(a)
        team_cells[a.team, key].append(a)
        owner_cells[owners[a.team][1]].append(a)
        split[a.phase[:2]][key].append(a)

    def pool(rows):
        return score.pooled(a.components for a in rows)

    def report(rows, *block):
        participants = {a.team for a in rows}
        reasons = (*score.period_reasons(evaluations[t] for t in sorted(participants)), *block)
        c = pool(rows)
        status, result, notes = score.score_trace(c, policy, reasons)
        return compact(c, status, result, len(rows)), list(notes)

    # Independent partitions must reconstruct both canonical team rows and the canonical building.
    teams = {}
    for team, e in evaluations.items():
        cells = {p: rows for (t, p), rows in team_cells.items() if t == team}
        require(score.pooled(pool(rows) for rows in cells.values()) == e.components, "TEAM_SPLIT")
        teams[team] = {
            **compact(e.components, e.status, e.result, sum(map(len, cells.values()))),
            "owner": owners[team][1],
            "positions": {p: len(rows) for p, rows in sorted(cells.items())},
        }
    building = score.aggregate(evaluations.values(), policy, scope_key=SCOPE)
    for buckets in (grouped, owner_cells):
        require(score.pooled(map(pool, buckets.values())) == building.components, "BUILDING_SPLIT")
    total, notes = report(allocations)
    require(
        total == compact(building.components, building.status, building.result, len(allocations))
        and notes == list(building.status_reasons),
        "BUILDING_SCORE",
    )
    block = ("UNMAPPED_POSITION",) if UNASSIGNED in grouped else ()

    def explain(rows, *block):
        value, notes = report(rows, *block)
        return {**value, "reasons": notes}

    return {
        "teams": teams,
        "owners": {k: explain(v) for k, v in sorted(owner_cells.items())},
        "building": {**total, "reasons": notes},
        "position_blocks": list(block),
        "positions": {k: explain(v, *block) for k, v in sorted(grouped.items())},
        "split_jobs": [
            {
                "line": line,
                "job": job,
                "positions": {
                    p: {
                        "records": len(rows),
                        "issued": number(pool(rows).B),
                        "sequence_entries": sum(r.sequence_events for r in rows),
                    }
                    for p, rows in sorted(cells.items())
                },
            }
            for (line, job), cells in sorted(split.items())
            if len(cells) > 1
        ],
    }


def replay(directory, aircraft, grant=GRANT):
    sample = RULES["samples"][str(aircraft)]
    owners, positions = authorize(sample, grant)
    cfg = load_settings(
        {
            "FOCUS_MODE": "fixture",
            "FOCUS_ROLE": "evaluator",
            "FOCUS_RUNTIME_DIR": str(directory.resolve(strict=True)),
        }
    )
    require(
        cfg.scope_key == SCOPE and cfg.mode == "fixture" and cfg.scenario_id == "manufacturing_demo",
        "WRONG_SCOPE",
    )
    svc = build_services(cfg)
    policy = svc.policies.grading
    require(score.policy_status(policy) == "DEMONSTRATION", "WRONG_POLICY")
    rows = tuple(islice(history.iter_rows(svc), 4))
    require(sorted(r.team for r in rows) == sorted(sample["teams"]), "INCOMPLETE_MEMBERSHIP")
    allocations, evaluations, seen = [], {}, set()
    pub = svc.repositories.plans.store.get("publication:" + SCOPE)
    for row in rows:
        e = row.evaluation
        require(
            e.scope_key == SCOPE
            and e.shift_id == RULES["shift"]
            and e.policy_sha == policy.semantic_sha,
            "WRONG_EVALUATION",
        )
        stage = pub["stages"][pub["plans"][row.shift.plan_of_record_id]["stage_id"]]
        require(stage["namespace"] == "FIXTURE" and stage["purpose"] == "EXECUTABLE", "WRONG_SOURCE")
        manifest = strict_loads(svc.repositories.sources.read_evidence(stage["source"]).manifest)
        require(manifest["census"]["lines"] == aircraft, "WRONG_AIRCRAFT")
        data = history.evidence(svc, e)
        require(data is not None, "EXPIRED_DETAILS")
        allocations.extend(partition(e, data, policy, seen))
        evaluations[e.team] = e

    complete = summarize(allocations, positions, owners, evaluations, policy)
    require(not complete["position_blocks"], "UNEXPECTED_MISSING_POSITION")
    late_owners, late_positions = maps(sample, datetime.fromisoformat(RULES["move"]))
    (changed,) = [k for k in positions if positions[k] != late_positions[k]]
    incomplete = positions.copy()
    del incomplete[changed]
    gap = summarize(allocations, incomplete, owners, evaluations, policy)
    require(all(r["demo_score"] is None for r in gap["positions"].values()), "PARTIAL_SCORE")
    require(gap["building"] == complete["building"], "LOST_UNASSIGNED")
    require(owners["PROD-B"] != late_owners["PROD-B"], "NO_TRANSFER")
    require(
        all(history.canonical(svc, t, RULES["shift"]) == e for t, e in evaluations.items()),
        "REVISION_DRIFT",
    )
    return {
        "aircraft_in_source": aircraft,
        "lines_with_work": len({a.phase[0] for a in allocations}),
        "offplan_records": sum(a.offplan for a in allocations),
        "sequence_entries": sum(a.sequence_events for a in allocations),
        "revisions": {t: e.revision for t, e in evaluations.items()},
        "knowledge_utc": sorted({e.knowledge_time_utc.isoformat() for e in evaluations.values()}),
        "scope": BUILDING,
        "move_probe": {
            "team": "PROD-B",
            "at_shift_start": owners["PROD-B"],
            "at_move": late_owners["PROD-B"],
            "phase": changed,
            "position_at_start": positions[changed],
            "position_at_move": late_positions[changed],
        },
        **complete,
        "unmapped_probe": {
            "blocks": gap["position_blocks"],
            "retained": gap["positions"][UNASSIGNED],
            "building_unchanged": True,
            "position_scores_withheld": True,
        },
    }


def receipt(six, fleet):
    try:
        replay(six, 6, {"PROD-A"})
    except PermissionError as exc:
        require(str(exc) == "OUT_OF_SCOPE", "SCOPE_CHECK")
    else:
        raise AssertionError("INCOMPLETE_GRANT_ACCEPTED")
    return {
        "synthetic": True,
        "policy": "DEMONSTRATION",
        "shift": RULES["shift"],
        "assignments_sha": content_sha256(RULES),
        "one_team_building_request": "OUT_OF_SCOPE",
        "samples": [replay(six, 6), replay(fleet, 50)],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--six", type=Path)
    parser.add_argument("--fleet", type=Path)
    parser.add_argument("--copy-plan", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.six and args.fleet and not args.copy_plan:
        data = receipt(args.six, args.fleet)
    elif not (args.six or args.fleet):
        if not __debug__:
            raise RuntimeError("Assertions required by fixture generators")
        with TemporaryDirectory() as work:
            root = Path(work)
            six, fleet = root / "six", root / "fleet"
            six.mkdir()
            fleet.mkdir()
            import_module("evidence.22.replay").evaluate(six)
            import_module("evidence.22.fleet").run(fleet, args.copy_plan)
            data = receipt(six, fleet / "runtime")
    else:
        parser.error("Supply both fixture roots or neither")
    target = HERE / "receipt.json"
    encoded = json.dumps(data, indent=2) + "\n"
    if args.check:
        require(target.read_text() == encoded, "STALE_RECEIPT")
    else:
        target.write_text(encoded)
    print("Reconciled 6 and 50 aircraft fixture samples with all position, owner and team splits.")


if __name__ == "__main__":
    main()
