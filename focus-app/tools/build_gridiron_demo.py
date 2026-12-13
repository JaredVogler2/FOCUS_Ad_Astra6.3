"""Build synthetic canonical FOCUS history for the Gridiron demo.

Each stream is canonical UTF-8 JSONL. The manifest covers the uncompressed
bytes, including every LF, so zlib versions do not change the evidence.
No operational plans, identity references or external data are consumed.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import sys
import zlib
from collections import defaultdict
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.dont_write_bytecode = True

from focus.analytics import points
from focus.calendar import ShiftPolicy, build_shift
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.contracts.events import DefectEvidenceFact, FeedReceipt, OffplanFact, OosFact, UnitFact
from focus.contracts.planning import EarningUnit, FrozenGoal
from focus.data.history_store import TeamShift
from focus.gridiron.policy import GridironPolicy
from focus.ids import JobKey, PersonKey, PhaseKey, digest_id
from focus.performance import score as canonical
from focus.performance.outcomes import job_rows
from focus.policy import load_policy
from focus.timebase import Interval, from_minute, start_of_local_day

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "gridiron"
MASK = (1 << 64) - 1
FIXTURE_KEY_ID = "TEST-gridiron-history"


class SplitMix64:
    """Reference §9.2. Stage 25 can substitute the engine after the vector test."""

    def __init__(self, seed):
        self.state = seed & MASK

    def next_u64(self):
        self.state = (self.state + 0x9E3779B97F4A7C15) & MASK
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
        return z ^ (z >> 31)

    def uniform_int(self, lo, hi):
        n = hi - lo + 1
        if not 0 < n <= 1 << 64:
            raise ValueError("INVALID_DRAW_RANGE")
        limit = (1 << 64) - ((1 << 64) % n)
        while (x := self.next_u64()) >= limit:
            pass
        return lo + x % n

    def chance(self, ppm):
        return self.uniform_int(0, 999_999) < ppm

    def stepped(self, lo, hi, step):
        return lo + step * self.uniform_int(0, (hi - lo) // step)


class Streams:
    """One gzip buffer per table. Keep typed rows only for the disposable SQL load."""

    def __init__(self, sql=False):
        self.buffers = {}
        self.writers = {}
        self.hashes = {}
        self.sql = sql
        self.tables = defaultdict(list)
        self.evaluations = []

    def add(self, name, row):
        if name not in self.buffers:
            self.buffers[name] = io.BytesIO()
            self.writers[name] = gzip.GzipFile(
                filename="", fileobj=self.buffers[name], mode="wb", mtime=0, compresslevel=6
            )
            self.hashes[name] = hashlib.sha256()
        encoded = canonical_bytes(row) + b"\n"
        self.writers[name].write(encoded)
        self.hashes[name].update(encoded)
        if self.sql:
            self.tables[name].append(row)

    def close(self):
        for writer in self.writers.values():
            writer.close()
        return {k + ".jsonl.gz": v.hexdigest() for k, v in sorted(self.hashes.items())}


def active_franchise(person, week):
    transfer = person["transfer"]
    if transfer and transfer["week"] <= week:
        return transfer["franchise"]
    return person["franchise"]


def _matches(edge, code, week, day=None, shift=None):
    return (
        edge["week"] == week
        and edge["franchise"] == code
        and edge.get("day", day) == day
        and edge.get("shift", shift) == shift
    )


class Demo:
    def __init__(self, league, seed, sql=False):
        self.league = league
        self.cfg = league["generator"]
        self.scope = league["scope_key"]
        self.seed = seed
        self.rng = SplitMix64(seed)
        self.out = Streams(sql)
        self.defects = []
        self.plans = {}
        self.grading = load_policy(ROOT, "grading-demo-v1")
        self.planning = load_policy(ROOT, "rebuild-v1")
        self.calendar = ShiftPolicy.from_policy(self.planning)
        self.lag = GridironPolicy.from_policy(load_policy(ROOT, "gridiron-v1")).week_evidence_lag_hours
        if (
            league["mode"] != "FIXTURE"
            or self.scope != "SITE=DEMO;PROGRAM=787"
            or league["site_timezone"] != self.calendar.timezone
            or len({p["person_id"] for p in league["people"]}) != len(league["people"])
            or any(
                p["person_id"] != PersonKey("DEMO-GR-" + p["code"], "fixture-demo").id
                for p in league["people"]
            )
        ):
            raise ValueError("INVALID_SYNTHETIC_LEAGUE")

    def _work(self, line, day, number, index):
        soi = f"DEMO-{line}-{day:%Y%m%d}-{number}-{index:02d}"
        job = JobKey(self.cfg["site"], self.cfg["program"], line, soi, None, None, None, None)
        return PhaseKey(job, "WORK", 0)

    def _unit(self, goal, phase, day, minutes):
        policy = self.grading
        age = (
            self.rng.uniform_int(*self.cfg["days_behind"])
            if self.rng.chance(self.cfg["p_behind_ppm"])
            else 0
        )
        gate = day - timedelta(days=age)
        factor = points.behind_factor(day, gate, policy)
        return EarningUnit(
            digest_id("UNIT", (goal, phase.id, 1)),
            phase.job,
            phase,
            1,
            minutes,
            points.gate_basis(policy),
            gate,
            factor,
            points.recognition_value(minutes, factor, policy),
            "PLAN",
            "SYNTHETIC_HISTORY",
            "fixture-v1",
        )

    def _assignment(self, plan, team, shift, unit, crew, start, elapsed):
        assignment = digest_id("ASG", (plan, unit.phase.id, unit.segment))
        self.out.add(
            "PlanAssignment",
            {
                "plan_id": plan,
                "assignment_id": assignment,
                "team": team,
                "shift_id": shift.id,
                "job_id": unit.job.id,
                "phase_id": unit.phase.id,
                "phase_kind": unit.phase.kind,
                "segment_ordinal": unit.segment,
                "elapsed_minutes": elapsed,
                "crew_size": len(crew),
                "start_utc": from_minute(start),
                "end_utc": from_minute(start + elapsed),
                "line_number": unit.job.line,
                "soi": unit.job.native_id,
            },
        )
        for person in crew:
            # IsSynthetic denotes a *virtual* forecast-only placeholder in this
            # projection. These invented people have actual fixture roster entries.
            self.out.add(
                "PlanCrewMember",
                {
                    "plan_id": plan,
                    "assignment_id": assignment,
                    "person_id": person,
                    "role_code": "MECHANIC",
                    "is_synthetic": False,
                },
            )

    def _defect(self, job, team, at):
        lag = timedelta(days=self.rng.uniform_int(*self.cfg["defect_lag_days"]))
        key = "gridiron-demo-" + job.id
        self.defects.append(
            DefectEvidenceFact(
                digest_id("DEF", (self.scope, key)),
                key,
                at,
                at + lag,
                job,
                None,
                "NC",
                team,
                content_sha256((job.id, team, at)),
            )
        )

    def _evaluate(
        self, shift, team, plan, goal, facts, extras, oos, coverage, *, previous=None, known_at=None
    ):
        units = goal.units if goal else ()
        jobs = job_rows(units, facts, extras, oos, ())
        row = TeamShift(
            shift.start_date,
            shift.number,
            from_minute(shift.start),
            from_minute(shift.end),
            self.scope,
            None,
            "NO_SUPERINTENDENT",
            plan,
            False,
            jobs,
        )
        evidence = {
            "shift": row,
            "unit_facts": tuple(facts),
            "offplan": tuple(extras),
            "oos": tuple(oos),
            "coverage": coverage,
        }
        components = canonical.components(facts, extras, oos, self.grading)
        evaluation = canonical.build_evaluation(
            scope_key=self.scope,
            series_key=f"GOAL:{team}:{shift.id}:{self.grading.policy_key}",
            revision=previous.revision + 1 if previous else 1,
            supersedes=previous.evaluation_id if previous else None,
            goal_id=goal.id if goal else None,
            team=team,
            shift_id=shift.id,
            cutoff_utc=row.window_end_utc,
            knowledge_time_utc=known_at or row.window_end_utc,
            policy=self.grading,
            goal_set_sha=content_sha256((goal, ()) if goal else ()),
            evidence_sha=content_sha256(evidence),
            components=components,
            coverage_reasons=coverage,
        )
        # Verify through the public status API as well, including neutral and unknown.
        if canonical.status_and_score(components, self.grading, coverage) != (
            evaluation.status,
            evaluation.score,
            evaluation.grade,
            evaluation.status_reasons,
        ):
            raise ValueError("EVALUATION_STATUS_DRIFT")
        self.out.add(
            "TeamShiftPerformance",
            {
                "evaluation": evaluation,
                "production_day": shift.start_date,
                "shift_number": shift.number,
                "window_start_utc": row.window_start_utc,
                "window_end_utc": row.window_end_utc,
                "plan_of_record_id": plan,
            },
        )
        for i, job in enumerate(jobs):
            self.out.add(
                "JobOutcome", {"evaluation_id": evaluation.evaluation_id, "seq": i, "job": job}
            )
        if self.out.sql:
            self.out.evaluations.append((evaluation, evidence))
        return evaluation

    def _shift(self, week, week_end, plan, team, code, line, people, shift, rates):
        cfg = self.cfg
        rng = self.rng
        day = shift.start_date
        number = shift.number
        done_rate, defect_rate = rates
        if _matches(cfg["no_plan"], code, week):
            self._evaluate(shift, team, plan, None, (), (), (), ())
            return
        goal = digest_id("GOAL", (plan, team, shift.id))
        units, facts, oos, extras = [], [], [], []
        free = dict.fromkeys(people, shift.start)
        count = rng.uniform_int(*cfg["units"])
        for i in range(1, count + 1):
            phase = self._work(line, day, number, i)
            size = rng.uniform_int(*cfg["crew"])
            elapsed = rng.stepped(*cfg["minutes"])
            # Prefer people with the least work and draw ties without replacement.
            crew = sorted(free, key=lambda p: (free[p], rng.next_u64()))[:size]
            start = max(free[p] for p in crew)
            if len(crew) != size or start + elapsed > shift.end:
                raise ValueError("INSUFFICIENT_SYNTHETIC_CREW")
            free.update(dict.fromkeys(crew, start + elapsed))
            minutes = Fraction(size * elapsed)
            unit = self._unit(goal, phase, day, minutes)
            self._assignment(plan, team, shift, unit, crew, start, elapsed)
            self.out.add(
                "GoalUnit",
                {
                    "goal_id": goal,
                    "unit_seq": i,
                    "unit_id": unit.id,
                    "job_id": phase.job.id,
                    "phase_id": phase.id,
                    "phase_kind": phase.kind,
                    "segment_ordinal": unit.segment,
                    "line_number": line,
                    "standard_person_minutes": minutes,
                    "gate_basis": unit.gate_basis,
                    "behind_factor": unit.behind_factor,
                },
            )
            units.append(unit)
            draw = rng.uniform_int(0, 999_999)
            earned = draw < done_rate
            approved = not earned and draw < done_rate + cfg["p_excused_ppm"]
            at = from_minute(start + elapsed)
            facts.append(
                UnitFact(
                    goal,
                    unit.id,
                    "EARNED" if earned else "MISSED",
                    minutes,
                    (),
                    digest_id("EVT", (unit.id, "DONE")) if earned else None,
                    at if earned else None,
                    approved=approved,
                )
            )
            if earned and rng.chance(cfg["p_oos_ppm"]):
                oos.append(
                    OosFact(
                        digest_id("SQV", (unit.id, "OOS")),
                        phase,
                        from_minute(start),
                        goal,
                        unit.id,
                        minutes,
                        True,
                        True,
                        "OUT_OF_SEQUENCE_BY_CHOICE",
                    )
                )
            if earned and rng.chance(defect_rate):
                self._defect(phase.job, team, at)
        for i in range(rng.uniform_int(*cfg["offplan_count"])):
            phase = self._work(line, day, number, count + i + 1)
            minutes = Fraction(rng.stepped(*cfg["offplan_minutes"]))
            discretionary = rng.chance(cfg["p_offplan_oos_ppm"])
            extras.append(
                OffplanFact(
                    digest_id("EVT", (phase.id, "OFFPLAN")),
                    phase,
                    team,
                    shift.id,
                    minutes,
                    ("OUT_OF_SEQUENCE_BY_CHOICE",) if discretionary else (),
                    not discretionary,
                    from_minute(shift.end),
                    goal,
                )
            )
        frozen = FrozenGoal(
            goal,
            plan,
            team,
            shift.id,
            Interval(from_minute(shift.start), from_minute(shift.end)),
            None,
            tuple(units),
            sum(u.standard_person_minutes for u in units),
            content_sha256(tuple(u.id for u in units)),
            self.grading.policy_id,
        )
        self.out.add("FrozenGoal", frozen)
        target = code, week, day.isoweekday(), number
        coverage = ("ACTUALS_NOT_CERTIFIED",) if _matches(cfg["unscored"], *target) else ()
        correction = cfg["late_correction"]
        if _matches(correction, *target):
            # A late record restores one missing credit. Preserve both evaluations,
            # their unit outcomes and the original frozen membership unchanged.
            earlier = list(facts)
            missed = next(
                i
                for i, f in enumerate(facts)
                if f.status == "EARNED" and all(x.unit_id != f.unit_id for x in oos)
            )
            f = earlier[missed]
            earlier[missed] = UnitFact(goal, f.unit_id, "MISSED", f.standard_person_minutes, ())
            first = self._evaluate(shift, team, plan, frozen, earlier, extras, oos, coverage)
            at = week_end + timedelta(hours=self.lag + correction["lag_hours_after_cutoff"])
            self._evaluate(
                shift, team, plan, frozen, facts, extras, oos, coverage, previous=first, known_at=at
            )
        else:
            self._evaluate(shift, team, plan, frozen, facts, extras, oos, coverage)

    def generate(self):
        cfg, league = self.cfg, self.league
        franchises = league["franchises"]
        first = date.fromisoformat(league["start_iso_week"] + "-1")
        weeks = league["regular_weeks"] + {0: 0, 2: 1, 4: 2}[league["playoff_franchises"]]
        rates = {
            f["code"]: (
                self.rng.uniform_int(*cfg["p_done_ppm"]),
                self.rng.uniform_int(*cfg["p_defect_ppm"]),
            )
            for f in franchises
        }
        for week in range(1, weeks + 1):
            monday = first + timedelta(weeks=week - 1)
            end = start_of_local_day(monday + timedelta(weeks=1), league["site_timezone"])
            key = f"gridiron_demo:{self.seed}:{monday}"
            stage_id = digest_id("STG", (self.scope, key))
            payload = {
                "fixture": "gridiron_demo",
                "week": week,
                "start": monday,
                "seed": self.seed,
                "league_sha": content_sha256(league),
                "planning_sha": self.planning.semantic_sha,
                "grading_sha": self.grading.semantic_sha,
            }
            plan = digest_id("PLN", (stage_id, content_sha256(payload), FIXTURE_KEY_ID))
            self.plans[week] = (plan, key, payload, FIXTURE_KEY_ID)
            for n, f in enumerate(franchises):
                code, team = f["code"], f["focus_team"]
                people = [p["person_id"] for p in league["people"] if active_franchise(p, week) == code]
                for person in people:
                    self.out.add(
                        "SnapshotTeamAuthority",
                        {"person_id": person, "week": week, "effective_team": team},
                    )
                if _matches(cfg["limited_crew"], code, week):
                    people = people[: cfg["limited_crew"]["people"]]
                for day in cfg["working_days"]:
                    for number in cfg["shifts"] + cfg["extra_shifts"].get(code, []):
                        shift = build_shift(
                            monday + timedelta(days=day - 1), number, self.calendar, cfg["site"]
                        )
                        self._shift(
                            week,
                            end,
                            plan,
                            team,
                            code,
                            cfg["first_line"] + n,
                            people,
                            shift,
                            rates[code],
                        )
        defects = sorted(self.defects, key=lambda row: (row.ingested_at, row.id))
        for row in defects:
            self.out.add("DefectEvidence", row)
        watermark = end + timedelta(hours=self.lag)
        self.out.add(
            "ObservationFeedReceipt",
            FeedReceipt(
                "defect_evidence",
                "ROWS" if defects else "CERTIFIED_EMPTY",
                True,
                len(defects),
                len(defects),
                0,
                0,
                watermark,
                content_sha256(defects),
            ),
        )
        self.out.add("EvaluateWatermark", {"evaluated_through_utc": watermark})
        return self.out.close()


def _check(directory, expected):
    names = {*expected, "manifest.json"}
    if {p.name for p in directory.iterdir()} != names:
        return False
    if (directory / "manifest.json").read_bytes() != canonical_bytes(expected) + b"\n":
        return False
    for name, digest in expected.items():
        with gzip.open(directory / name, "rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                return False
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--emit-sql-seed", action="store_true")
    parser.add_argument(
        "--through-week", type=int, help="seed only the first N weekly plans and evaluations"
    )
    parser.add_argument(
        "--before-correction", action="store_true", help="seed original Riveters evaluation"
    )
    args = parser.parse_args(argv)
    if not args.emit_sql_seed and (args.before_correction or args.through_week is not None):
        parser.error("SQL options require --emit-sql-seed")
    if args.emit_sql_seed:
        from tools.gridiron_seed import disposable_settings, seed_disposable

        disposable_settings()
    if os.environ.get("FOCUS_MODE", "fixture").lower() != "fixture":
        parser.error("only FOCUS_MODE=fixture is supported")
    league = strict_loads((FIXTURE / "demo_league.json").read_bytes())
    seed = args.seed if args.seed is not None else league["generator"]["seed"]
    demo = Demo(league, seed, args.emit_sql_seed)
    expected = demo.generate()
    directory = FIXTURE / "demo_history"
    if args.check or args.emit_sql_seed:
        try:
            valid = _check(directory, expected)
        except (OSError, EOFError, zlib.error):
            valid = False
        if not valid:
            print("GRIDIRON_HISTORY_DRIFT", file=sys.stderr)
            return 1
        if args.emit_sql_seed:
            seed_disposable(
                demo, expected, through_week=args.through_week, corrected=not args.before_correction
            )
    else:
        directory.mkdir(exist_ok=True)
        for name, buffer in demo.out.buffers.items():
            (directory / (name + ".jsonl.gz")).write_bytes(buffer.getvalue())
        (directory / "manifest.json").write_bytes(canonical_bytes(expected) + b"\n")
    print(json.dumps(expected, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
