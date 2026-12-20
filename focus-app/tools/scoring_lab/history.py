"""Read-only cross-checks for the simulator's retained plans and execution history."""

from collections import Counter
from datetime import datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

from focus.codec import content_sha256, strict_loads
from focus.data.cs_windows import build_cs_facts
from focus.data.datasets import CaptureResult
from focus.data.fullscale_fixture import _population
from focus.data.registry import REGISTRY
from focus.data.scale_fixture import _mapping, build_scale_fixture
from focus.economics.evaluator import line_costs, summarize
from focus.economics.registry import EconomicsRegistry
from focus.economics.repository import resolve_economics
from focus.economics.types import Completion
from focus.engine.defense import horizon_days
from focus.performance.disruption import NOMINALLY_EXCUSABLE, automatic_relief_enabled
from focus.sim.engine import exact, utc
from focus.timebase import to_minute


def require(ok):
    if not ok:
        raise ValueError("UNVALIDATED_SIMULATION")


def _minute(stamp):
    minute = to_minute(datetime.fromisoformat(stamp))
    require(utc(minute) == stamp)
    return minute


def _rows(db, source):
    # Source identifiers come from the application registry, never from a study.
    require(source in REGISTRY)
    return tuple(
        strict_loads(payload)
        for (payload,) in db.execute(f"SELECT payload FROM src_{source} ORDER BY rowid")
    )


@lru_cache(maxsize=8)
def _economic_sources(fleet):
    """Bind even zero-delay and unpriced outcomes to the seeded fixture revision.

    Only static relations can be rebuilt this way. The simulated floor changes
    WIP, parts and attendance as the study advances.
    """
    base = {k: doc["rows"] for k, doc in build_scale_fixture(5, fleet.seed).datasets.items()}
    expected = {k: [] for k in base if k.startswith("econ_")}
    for name in ("econ_term", "econ_scenario", "econ_customer_operator", "econ_rate_table"):
        expected[name] = base[name]
    _mapping(expected, base, _population(fleet, base))
    return {name: content_sha256(rows) for name, rows in expected.items()}


class PlanHistory:
    """Replay from static fixture terms and CS windows, never final WIP or actual completion."""

    def __init__(self, db, run, planning, fleet):
        self.zone = ZoneInfo(run["timezone"])
        self.scope = run["scope"]
        self.horizon = horizon_days(planning)
        self.policy = planning
        self.captures = {}
        for name, digest in _economic_sources(fleet).items():
            rows = _rows(db, name)
            require(content_sha256(rows) == digest)
            self.captures[name] = CaptureResult(name, "ROWS" if rows else "CERTIFIED_EMPTY", rows)
        self.aircraft = {
            r["LineNumber"]: (r["CustomerCode"], str(r["MinorModel"]))
            for r in self.captures["econ_aircraft_mapping"].rows
        }
        lines = range(fleet.first_line, fleet.first_line + fleet.aircraft)
        require(self.aircraft.keys() == set(lines))
        self.stations = build_cs_facts(
            _rows(db, "cs_windows"),
            {(line, "744") for line in lines},
            None,
            planning,
            run["timezone"],
            {},
            "simulation",
        )

    def check(self, db, plan, shift, proof):
        cut = datetime.fromisoformat(shift["cutoff"])
        _commitments(db, plan, proof["E_COMMITMENT"]["items"], cut, self.zone, self.horizon)
        completions = _completions(db, plan)
        terms = resolve_economics(
            completions, self.captures, self.stations, cut, self.policy, scope=self.scope
        )
        costs = line_costs(EconomicsRegistry(terms, self.policy), completions, to_minute(cut))
        for row in db.execute("SELECT * FROM plan_aircraft WHERE plan_id=?", (plan["plan_id"],)):
            line = row["line"]
            cost = costs[line]
            require(
                (row["customer"], row["model"]) == self.aircraft[line]
                and row["due"] == utc(cost.due_minute)
                and row["finish"] == utc(completions[line].finish_minute)
                and row["late_minutes"] == cost.delay_minutes
                and row["late_cost_cents"] == exact(cost.penalty_cents)
                and row["reason"] == cost.reason
            )
        summary = summarize(costs)
        total = variable = None
        if not summary.unknown_lines:
            total = exact(sum(c.penalty_cents for c in costs.values()))
            variable = exact(summary.controllable_known_cents)
        require(plan["late_cost_cents"] == total and plan["controllable_late_cost_cents"] == variable)


def _completions(db, plan):
    """Independently reduce the recorded dispositions with line-sized scratch space."""
    last, blocked, conditional = {}, {}, set()
    unplaced = 0
    for row in db.execute("SELECT * FROM plan_job WHERE plan_id=?", (plan["plan_id"],)):
        line, job = row["line"], row["job"]
        last.setdefault(line, None)
        disposition = row["disposition"]
        reason = row["reason"]
        if disposition in {"SCHEDULED", "VERIFIED_COMPLETE"}:
            require(reason is None)
        else:
            require(isinstance(reason, str) and reason.strip())
        if disposition in {"BLOCKED", "QUARANTINED", "EXCLUDED", "DEFERRED"}:
            require(row["release"] is None)
            blocked.setdefault(line, (job, reason))
            unplaced += 1
            continue
        if disposition == "VERIFIED_COMPLETE":
            continue
        if disposition == "CONDITIONAL":
            require(plan["purpose"] == "FORECAST")
            conditional.add(line)
        else:
            require(disposition == "SCHEDULED")
        release = _minute(row["release"]), job
        if last[line] is None or last[line] < release:
            last[line] = release
    require(plan["unplaced"] == unplaced)
    results = {}
    for line, finish in last.items():
        if line in blocked:
            results[line] = Completion(line, "UNKNOWN", None, None, blocked[line])
        elif finish is None:
            results[line] = Completion(line, "NO_OPEN_WORK", None, None, None)
        else:
            state = "CONDITIONAL" if line in conditional else "KNOWN"
            results[line] = Completion(line, state, *finish, None)
    return results


def _commitments(db, plan, count, cut, zone, horizon):
    """Check coverage from the prior physical start date, including third shift and DST."""
    today = cut.astimezone(zone).date()
    key = plan["plan_id"]
    require(
        count
        == db.execute("SELECT count(*) FROM plan_commitment WHERE plan_id=?", (key,)).fetchone()[0]
    )
    seen = 0
    for row in db.execute(
        """SELECT a.job, a.start, a.crew, c.*, b.start AS new_start, b.crew AS new_crew,
                  b.job AS new_job, b.phase_id AS new_phase
           FROM plan_assignment a
           LEFT JOIN plan_commitment c ON c.plan_id=? AND c.prior_assignment_id=a.assignment_id
           LEFT JOIN plan_assignment b ON b.plan_id=c.plan_id AND b.assignment_id=c.assignment_id
           WHERE a.plan_id=?""",
        (key, plan["incumbent_id"]),
    ):
        offset = (datetime.fromisoformat(row["start"]).astimezone(zone).date() - today).days
        if offset < 0:
            require(row["prior_assignment_id"] is None)
            continue
        seen += 1
        outcome = row["outcome"]
        require(row["day_offset"] == offset and row["phase_id"] and row["reason"].strip())
        if outcome in {"KEPT", "CREW_CHANGED", "MOVED"}:
            require(
                offset < horizon
                and row["new_job"] == row["job"]
                and row["new_phase"] == row["phase_id"]
            )
            delta = _minute(row["new_start"]) - _minute(row["start"])
            if delta:
                require(outcome == "MOVED" and row["reason"].startswith(f"MOVED: {delta:+d} minutes"))
            else:
                same = sorted(strict_loads(row["crew"])) == sorted(strict_loads(row["new_crew"]))
                require(outcome == ("KEPT" if same else "CREW_CHANGED"))
        else:
            # Missing/complete phases are resolved before the horizon in the validator.
            require(
                row["assignment_id"] is None
                and (
                    outcome in {"COMPLETED", "PERFORMED", "UNSAFE"}
                    or outcome == "OUT_OF_HORIZON"
                    and offset >= horizon
                    or outcome in {"MERGED", "DEFERRED"}
                    and offset < horizon
                )
            )
    require(seen == count)


def _execution(row, shift):
    require(
        row["status"] in {"MISSED", "EARNED", "DONE_BEFORE_SHIFT"}
        and row["oos"] in (None, 0, 1)
        and row["offplan"] in (0, 1)
        and row["team"] == row["planned_team"]
        and row["line"] == row["planned_line"]
        and row["phase_id"] == row["planned_phase"]
        and row["offplan"] == (row["planned_shift"] != shift["shift_id"])
    )
    if row["offplan"]:
        require(row["status"] == "EARNED" and row["planned_start"] >= shift["end"])
    crew = strict_loads(row["crew"])
    if row["status"] == "EARNED":
        expected = strict_loads(row["planned_crew"])
        minutes = _minute(row["end"]) - _minute(row["start"])
        require(
            shift["start"] <= row["start"] < row["end"] <= shift["end"]
            and row["cause"] is None
            and 0 < row["worked_minutes"] <= minutes * len(crew)
            and len(crew) == len(set(crew)) == len(expected)
            and (row["offplan"] or sorted(crew) == sorted(expected))
        )
    else:
        require(
            row["start"] is row["end"] is row["oos"] is None
            and crew == []
            and row["worked_minutes"] == 0
            and (row["status"] == "DONE_BEFORE_SHIFT")
            == (row["cause"] == "VERIFIED_COMPLETE_BEFORE_SHIFT_START")
        )


class Execution:
    """Bind one team's measured work to the current executable, including earned pull-ahead."""

    def __init__(self, db, grade, shift, policy, trait):
        self.db = db
        self.automatic = automatic_relief_enabled(policy)
        self.behavior = trait.get("claim_behavior", "HONEST")
        key = (grade["team"], grade["shift_id"])
        self.work = {}
        offplan = Counter()
        worked = starts = 0
        for row in db.execute(
            """SELECT w.*, a.shift_id AS planned_shift, a.phase_id AS planned_phase,
                      a.line AS planned_line, a.team AS planned_team, a.crew AS planned_crew,
                      a.start AS planned_start, a.spm
                 FROM exec_work w LEFT JOIN plan_assignment a
                   ON a.assignment_id=w.assignment_id AND a.plan_id=?
                WHERE w.team=? AND w.shift_id=?""",
            (grade["plan_id"], *key),
        ):
            _execution(row, shift)
            worked += row["worked_minutes"]
            starts += row["oos"] == 1
            if row["offplan"]:
                offplan[row["line"], row["spm"], int(bool(row["oos"])), row["phase_id"]] += 1
            else:
                self.work[row["assignment_id"]] = row
        require(exact(worked) == grade["worked_minutes"] and starts == grade["oos_starts"])
        require(
            offplan
            == Counter(
                tuple(row)
                for row in db.execute(
                    """SELECT line,spm,oos_by_choice,phase_id FROM perf_offplan WHERE team=? AND shift_id=?""",
                    key,
                )
            )
        )
        self.units = {
            row["unit_id"]: row
            for row in db.execute("SELECT * FROM perf_unit WHERE team=? AND shift_id=?", key)
        }
        self.claims = {}
        for row in db.execute("SELECT * FROM perf_claim WHERE team=? AND shift_id=?", key):
            require(row["unit_id"] not in self.claims)
            self.claims[row["unit_id"]] = row

    def bind(self, unit, work):
        u = self.units.pop(unit["unit_id"])
        claim = self.claims.pop(unit["unit_id"], None)
        status, cause = work["status"], work["cause"]
        reasons = [cause] if cause else ["NO_REASON_ON_RECORD"] if status == "MISSED" else []
        approved = False
        if claim:
            require(status == "MISSED" and claim["approved"] in (0, 1))
            approved = bool(claim["approved"])
            if approved:
                require(
                    claim["evidence_ref"]
                    and claim["cause"] == cause
                    and cause in NOMINALLY_EXCUSABLE
                    and (not self.automatic or cause not in {"LATE_PART", "REWORK_INJECTION"})
                    and (self.automatic or self.behavior != "NEVER")
                    and self.db.execute(
                        """SELECT 1 FROM exec_disruption
                            WHERE shift_id=? AND team=? AND phase_id=? AND cause=? AND evidence_ref=?""",
                        (
                            work["shift_id"],
                            work["team"],
                            work["phase_id"],
                            cause,
                            claim["evidence_ref"],
                        ),
                    ).fetchone()
                )
            else:
                require(
                    not self.automatic
                    and self.behavior == "OVERCLAIM"
                    and claim["cause"] == "CAPACITY_SHORTAGE"
                    and claim["evidence_ref"] is None
                )
        require(
            u["origin"] == "planned"
            and u["status"] == status
            and strict_loads(u["reasons"]) == reasons
            and u["silent"] == ("NO_REASON_ON_RECORD" in reasons)
            and u["oos_charged"] == (work["oos"] == 1)
            and u["relieved"] == (approved or status == "DONE_BEFORE_SHIFT")
            and strict_loads(u["claim_causes"]) == ([claim["cause"]] if claim else [])
            and u["skipped_by_choice"] in (0, 1)
            and (not u["skipped_by_choice"] or u["silent"])
            and u["stop_kind"]
            == ("QUALITY_OR_SAFETY_STOP" if cause == "QUALITY_OR_SAFETY_STOP" else None)
        )

    def complete(self):
        require(not self.work and not self.claims and not self.units)


def check_orphans(db):
    require(
        not db.execute("""SELECT 1 FROM perf_team_shift t
        LEFT JOIN plan_capacity c USING(team,shift_id)
        WHERE t.team_size IS NOT c.team_size OR t.available_spm IS NOT c.available_spm
           OR c.team_size IS NULL OR c.available_spm IS NULL OR c.absences NOT BETWEEN 0 AND c.team_size
           OR c.absences IS NULL OR t.delta_late_cost_cents IS NOT NULL LIMIT 1""").fetchone()
    )
    for table in ("exec_work", "perf_offplan", "perf_claim", "plan_capacity"):
        require(
            not db.execute(f"""SELECT 1 FROM {table} x LEFT JOIN perf_team_shift t USING(team,shift_id)
                                      WHERE t.team IS NULL LIMIT 1""").fetchone()
        )
