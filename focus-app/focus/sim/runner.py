"""Run an isolated synthetic floor study. No writes to operational source, plan or score stores."""

import argparse
import json
from contextlib import closing
from dataclasses import asdict, fields, replace
from datetime import timedelta
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.calendar import ShiftPolicy, shifts_between, site_timezone
from focus.clock import FixedClock
from focus.config import load_settings
from focus.data.fixture_store import FixtureStore
from focus.data.fullscale_fixture import FleetSpec, build_fleet
from focus.data.runtime_store import RuntimeRepositories
from focus.engine.max.optimizer.orchestrator import _budget
from focus.performance.disruption import NOMINALLY_EXCUSABLE
from focus.pipeline_source import create_request, next_cut_utc
from focus.runtime import build_services
from focus.sim.db import SCHEMA_VERSION, open_db
from focus.sim.engine import exact, schedule, utc
from focus.sim.execute import Floor, Progress, capacity
from focus.sim.feedback import attendance, supply
from focus.sim.recognition import goals, grade
from focus.sim.state import Replica, snapshot_at, stamp
from focus.sim.traits import FloorSpec, TeamTraits
from focus.simulation.release_window import reconcile
from focus.simulation.released_fleet import TARGETS, expected_window, fleet_spec
from focus.timebase import from_minute


def teams(fleet: FleetSpec) -> dict[str, int]:
    fixture = build_fleet(fleet)
    return {t: fixture.members_per_shift[t] for t in fleet.teams}


def _json(val):
    return json.dumps(
        val,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
        default=lambda x: exact(x) if isinstance(x, Fraction) else str(x),
    )


def _identity(obj):
    return sha256(_json(obj).encode("utf-8")).hexdigest()


def _fleet_profile(fleet):
    """Preserve historical fingerprints when optional source experiments are disabled."""
    values = asdict(fleet)
    for field in fields(fleet):
        if field.metadata.get("omit_if_none") and values[field.name] is None:
            del values[field.name]
    return values


_NOMINAL = FloorSpec()


def simulate(
    db: Path,
    *,
    days: int,
    fleet: FleetSpec,
    seed: int,
    floor: FloorSpec = _NOMINAL,
    traits: dict[str, TeamTraits] | None = None,
    twin_pair_id: str | None = None,
    planning="auto",
    purposes=("EXECUTABLE", "FORECAST"),
    max_moves=None,
    max_repairs=None,
    disruptions: dict[str, str] | None = None,
    grading_policy_id: str | None = None,
    released_jobs: int | None = None,
    work_guard_seconds: int | None = None,
):
    """One deterministic synthetic population, one private SQLite output."""
    traits = traits or {}
    disruptions = disruptions or {}
    if (
        type(days) is not int
        or not 1 <= days <= fleet.horizon_days
        or (released_jobs is not None and fleet != fleet_spec(released_jobs))
        or type(seed) is not int
        or not -(2**63) <= seed < 2**63
        or planning not in {"auto", "repair", "full"}
        or not purposes
        or not set(purposes) <= {"EXECUTABLE", "FORECAST"}
        or len(set(purposes)) != len(purposes)
        or not (set(traits) | set(disruptions)) <= set(fleet.teams) | {"QA"}
        or not set(disruptions.values()) <= NOMINALLY_EXCUSABLE
        or any(type(x) is not TeamTraits for x in traits.values())
        or any(x is not None and (type(x) is not int or x < 0) for x in (max_moves, max_repairs))
    ):
        raise ValueError("INVALID_SIMULATION_DESIGN")
    options = {"max_moves": max_moves, "max_repairs": max_repairs}
    # Offline work-bound study only. Do not reduce either configured work limit.
    if work_guard_seconds is not None:
        if (
            type(work_guard_seconds) is not int
            or not 1 <= work_guard_seconds < 2**31
            or max_moves is not None
            or max_repairs is not None
        ):
            raise ValueError("INVALID_WORK_GUARD")
        options["budget_seconds"] = work_guard_seconds
    profile = dict(
        fleet=_fleet_profile(fleet), floor=asdict(floor), traits_enabled=bool(traits), **options
    )
    fixture = build_fleet(fleet)
    assignments = {team: asdict(t) for team, t in traits.items()}
    with TemporaryDirectory() as tmp, closing(open_db(Path(db))) as con:
        root = Path(tmp)
        settings = {"FOCUS_RUNTIME_DIR": str(root), "FOCUS_ROLE": "app"}
        if grading_policy_id is not None:
            settings["FOCUS_GRADING_POLICY_ID"] = grading_policy_id
        cfg = load_settings(settings)
        services = build_services(
            cfg,
            repositories=RuntimeRepositories(FixtureStore(root / cfg.scenario_id)),
            clock=FixedClock(fixture.cutoff),
        )
        policy = services.policies.planning
        work_log = None
        if work_guard_seconds is not None:
            if any(work_guard_seconds < _budget(policy, k) for k in purposes):
                raise ValueError("INVALID_WORK_GUARD")
            work_log = []
        grading = services.policies.grading
        zone = site_timezone(policy)
        identity = _identity(
            (
                seed,
                days,
                profile,
                twin_pair_id,
                planning,
                purposes,
                assignments,
                disruptions,
                policy.semantic_sha,
                grading.semantic_sha,
            )
        )
        con.execute(
            "INSERT INTO sim_run VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                identity,
                SCHEMA_VERSION,
                seed,
                fleet.seed,
                twin_pair_id,
                planning,
                ",".join(purposes),
                policy.policy_id,
                grading.semantic_sha,
                _json(profile),
                fleet.aircraft,
                days,
                "RUNNING",
                1,
                "DEMONSTRATION",
                cfg.scope_key,
                zone,
            ),
        )
        con.executemany(
            "INSERT INTO method_trait VALUES (?,?,?,?)",
            (
                (
                    team,
                    traits[team].name if team in traits else None,
                    _json(assignments.get(team)),
                    disruptions.get(team),
                )
                for team in fixture.members_per_shift
            ),
        )
        replica = Replica(con, fixture, zone)
        con.commit()
        cut = fixture.cutoff
        history = []
        release_window = []
        progress = Progress()
        completed_by_day = {}
        start = cut.astimezone(replica.zone).date()
        shifts = shifts_between(
            start, start + timedelta(days=days - 1), ShiftPolicy.from_policy(policy), cfg.site
        )
        for shift in shifts:
            services = replace(services, clock=FixedClock(cut))
            req = create_request(services, "sim-" + shift.id, cutoff=cut)
            if req.shift_start != from_minute(shift.start):
                raise ValueError("SIMULATION_CUT_MISMATCH")
            upserts, removals = replica.pull(shift, cut, seed, floor)
            # Source and plan identities never depend on the twin's strategy label.
            snapshot = snapshot_at(replica, services, cut, _identity((fleet.seed, seed, shift.id)))
            if released_jobs is not None and not release_window:
                # The profile fixes the first cut only. New orders and floor events
                # must be allowed to change every subsequent census.
                if (
                    len(snapshot.census.jobs) != released_jobs
                    or len(snapshot.census.lines) != fleet.aircraft
                ):
                    raise ValueError("RELEASE_CENSUS_MISMATCH")
                reconcile(snapshot, expected_window(released_jobs))
            if fleet.release_lead_days is not None:
                # The scheduled cohorts and separately discovered defects can
                # arrive at the same cut. Reconcile them against the source,
                # including completed jobs that have left the active census.
                previous = release_window[-1] if release_window else {}
                totals = replica.release_counts
                floor_repairs = (
                    totals["source_rework"]
                    - previous.get("source_rework", 0)
                    - totals["released_rework"]
                )
                if (
                    floor_repairs < 0
                    or totals["source_baseline"] - previous.get("source_baseline", 0)
                    != totals["released_baseline"]
                ):
                    raise ValueError("RELEASE_CENSUS_MISMATCH")
                release_window.append(
                    dict(
                        shift_id=shift.id,
                        local_cut_date=replica.release_day.isoformat(),
                        active_aircraft=len(snapshot.census.lines),
                        census_jobs=len(snapshot.census.jobs),
                        new_floor_rework=floor_repairs,
                        **totals,
                    )
                )
            execution = None
            # A failed forecast cannot inherit criticality from the preceding cut.
            forecast = {}
            for purpose in purposes:
                output = schedule(
                    con,
                    services,
                    snapshot,
                    fixture,
                    shift,
                    purpose,
                    planning,
                    options,
                    work_log=work_log,
                )
                if purpose == "EXECUTABLE" and output:
                    execution = output
                    history.append(execution.history)
                elif purpose == "FORECAST" and output is not None:
                    forecast = output
            status = (
                "ACCEPTED" if execution else "INVALID" if "EXECUTABLE" in purposes else "FORECAST_ONLY"
            )
            con.execute(
                "INSERT INTO sim_shift VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    shift.id,
                    shift.start_date.isoformat(),
                    shift.number,
                    stamp(cut),
                    utc(shift.start),
                    utc(shift.end),
                    status,
                    upserts,
                    removals,
                ),
            )
            history = [h for h in history if max(h.production_days) >= shift.start_date]
            by_team = goals(shift, history, grading, fixture.members_per_shift)
            short = supply(replica, shift, seed, floor)
            late, absent = attendance(replica, shift, seed, floor)
            capacity(con, shift, replica, absent, by_team)
            records = []
            finished_before = len(progress.finished_jobs)
            if execution:
                records = Floor(
                    replica,
                    seed,
                    floor,
                    traits,
                    progress,
                    shift,
                    by_team,
                    execution,
                    short,
                    late,
                    disruptions,
                ).run()
            if released_jobs is not None and "EXECUTABLE" in purposes:
                # Count each job once, after required QA. A day with a rejected
                # executable plan cannot supply a complete throughput observation.
                day = shift.start_date.isoformat()
                prior = completed_by_day.get(day, 0)
                completed_by_day[day] = (
                    prior + len(progress.finished_jobs) - finished_before
                    if execution and prior is not None
                    else None
                )
            grade(
                con,
                shift,
                grading,
                fixture.members_per_shift,
                by_team,
                traits,
                floor.typical(),
                forecast,
                execution,
                records,
            )
            con.commit()
            cut = next_cut_utc(req, policy)
            del execution, output, snapshot, records
        last = con.execute("""SELECT CASE WHEN valid=1 THEN controllable_late_cost_cents END
            FROM plan_run WHERE purpose='FORECAST' ORDER BY rowid DESC LIMIT 1""").fetchone()
        invalid = con.execute("""SELECT count(*) FROM plan_run p
            LEFT JOIN plan_validation v USING(plan_id,validation_id)
            WHERE p.valid IS NOT 1 OR p.violations IS NOT 0 OR p.required_skips IS NOT 0
               OR v.validation_id IS NULL""").fetchone()[0]
        repeatable = (
            not invalid
            and not con.execute(
                "SELECT 1 FROM plan_validation WHERE repeatable IS NOT 1 LIMIT 1"
            ).fetchone()
        )
        receipt = {
            "run_id": identity,
            "synthetic": True,
            "status_label": "DEMONSTRATION",
            "status": "INVALID" if invalid else "COMPLETE" if repeatable else "NONREPEATABLE",
            "repeatable": repeatable,
            "planning": planning,
            "purposes": list(purposes),
            "optimizer_clock": "MONOTONIC",
            "shift_times": "SIMULATED",
            "seed": seed,
            "fleet_seed": fleet.seed,
            "twin_pair_id": twin_pair_id,
            "days": days,
            "shifts": len(shifts),
            "aircraft": fleet.aircraft,
            "profile": json.loads(_json(profile)),
            "traits": assignments,
            "disruptions": disruptions,
            "policy_sha": grading.semantic_sha,
            "planning_policy_sha": policy.semantic_sha,
            "controllable_late_cost_cents": last[0] if last else None,
            "invalid_plans": invalid,
            "decision_digests": [
                r[0] for r in con.execute("SELECT decision_digest FROM plan_run ORDER BY rowid")
            ],
        }
        if work_log is not None:
            receipt["fixed_work"] = work_log
        if release_window:
            receipt["release_window"] = release_window
        if released_jobs is not None:
            receipt["initial_released_jobs"] = released_jobs
            if completed_by_day:
                receipt["daily_completed_jobs"] = completed_by_day
        con.execute("UPDATE sim_run SET status=?", (receipt["status"],))
        con.commit()
        return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument(
        "--released-jobs",
        type=int,
        choices=TARGETS,
        help="Initial released jobs across 50 aircraft. Fixes the fleet seed and CS722 profile. "
        "Use --seed to vary floor events independently. Later shifts evolve with actual simulation events.",
    )
    parser.add_argument("--aircraft", type=int, default=50)
    parser.add_argument("--days", type=int, default=14)
    parser.add_argument("--seed", type=int, default=2601027)
    parser.add_argument("--fleet-seed", type=int)
    parser.add_argument("--planning", choices=("auto", "full", "repair"), default="auto")
    parser.add_argument(
        "--grading-policy-id",
        choices=("grading-demo-v1", "grading-demo-v2"),
        help="Set a synthetic grading bundle before the run. Use v1 for historical lab replays.",
    )
    parser.add_argument("--purposes", default="EXECUTABLE,FORECAST")
    parser.add_argument("--max-moves", type=int)
    parser.add_argument("--max-repairs", type=int)
    parser.add_argument("--baseline-tasks", type=int)
    parser.add_argument("--rework-tasks", type=int)
    parser.add_argument(
        "--cs722",
        action="store_true",
        help="Use CS722 at position 2 of the four-position flow. Omit to replay older station codes.",
    )
    parser.add_argument(
        "--rework-weights",
        nargs=4,
        type=int,
        metavar=("P0", "P1", "P2", "P3"),
        help="Nonnegative relative repair counts by position. Does not change baseline counts.",
    )
    parser.add_argument(
        "--complete-etrac",
        action="store_true",
        help="Date the original synthetic eTRAC shortages. Later floor events may introduce unknowns.",
    )
    parser.add_argument("--horizon-days", type=int, default=120)
    parser.add_argument("--team-count", type=int)
    parser.add_argument(
        "--release-lead-days",
        type=int,
        help="Stagger owner baseline releases this many local calendar days before CS load. "
        "Written repairs arrive during the four working dates at the station.",
    )
    parser.add_argument("--mode", choices=("owner", "reference"), default="owner")
    args = parser.parse_args(argv)
    if args.mode != "owner" and (args.cs722 or args.rework_weights or args.complete_etrac):
        parser.error("--cs722, --rework-weights and --complete-etrac require --mode owner")
    if args.rework_weights and (min(args.rework_weights) < 0 or not any(args.rework_weights)):
        parser.error("repair weights must be nonnegative with a positive sum")
    options = {
        "aircraft": args.aircraft,
        "seed": args.fleet_seed,
        "mode": args.mode,
        "baseline_tasks": args.baseline_tasks,
        "rework_tasks": args.rework_tasks,
        "horizon_days": args.horizon_days,
        "team_count": args.team_count,
        "release_lead_days": args.release_lead_days,
        "cs722_profile": True if args.cs722 else None,
        "rework_weights": tuple(args.rework_weights) if args.rework_weights else None,
        "etrac_dates": "complete" if args.complete_etrac else None,
    }
    supplied = {key: value for key, value in options.items() if value is not None}
    if args.released_jobs is None:
        supplied.setdefault("seed", args.seed)
        fleet = FleetSpec(**supplied)
    else:
        fleet = fleet_spec(args.released_jobs)
        for name, value in supplied.items():
            if getattr(fleet, name) != value:
                option = "fleet-seed" if name == "seed" else name.replace("_", "-")
                parser.error(f"--{option} conflicts with --released-jobs {args.released_jobs}")
    receipt = simulate(
        args.db,
        days=args.days,
        fleet=fleet,
        released_jobs=args.released_jobs,
        seed=args.seed,
        planning=args.planning,
        grading_policy_id=args.grading_policy_id,
        purposes=tuple(args.purposes.split(",")),
        max_moves=args.max_moves,
        max_repairs=args.max_repairs,
    )
    print(_json(receipt))
    if not receipt["repeatable"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
