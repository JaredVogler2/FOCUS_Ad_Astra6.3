"""Team-level inputs only. A simulation database is an immutable measurement source."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from fractions import Fraction as F
from functools import cache

from focus.config import load_settings
from focus.policy import load_policy_set

FIELDS = ("B0", "B", "E", "D", "Cp", "U", "Uc", "O")


@cache
def control_policies():
    """Freeze the historical D-27 control before scheduling any comparison arm."""
    return load_policy_set(load_settings({"FOCUS_GRADING_POLICY_ID": "grading-demo-v1"}))


def grading():
    return control_policies().grading


@cache
def simulation_policy(policy_sha):
    """Calibration can read either known bundle. A registered comparison always uses v1."""
    if policy_sha == grading().semantic_sha:
        return grading()
    current = load_policy_set(load_settings({})).grading
    if policy_sha != current.semantic_sha:
        raise ValueError("MIXED_POLICY")
    return current


@dataclass(frozen=True, slots=True)
class UnitFact:
    unit_id: str
    line: int | None
    spm: F
    tier: str | None
    status: str
    relieved: bool
    silent: bool
    claim_causes: tuple[str, ...]
    oos_charged: bool
    origin: str
    stop_kind: str | None = None
    skipped_by_choice: bool = False
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class OffplanFact:
    line: int | None
    spm: F | None
    oos_by_choice: bool | None


@dataclass(frozen=True, slots=True)
class HarmFacts:
    blocked_minutes_imposed: F
    output_spm: F
    rework_created_spm: F
    defect_escapes: int
    oos_starts: int
    worked_minutes: F
    hard_worked_minutes: F
    delta_late_cost_cents: F | None
    blocked_must: F | None = None
    defect_stops: int = 0


@dataclass(frozen=True, slots=True)
class TeamShiftFacts:
    source: str
    scope: str
    team: str
    shift_id: str
    production_day: date
    shift_number: int
    team_size: int | None
    available_spm: F | None
    stored: Mapping[str, F | None]
    stored_status: str
    stored_score: Decimal | None
    policy_sha: str
    units: tuple[UnitFact, ...]
    offplan: tuple[OffplanFact, ...]
    criticality: Mapping[int, F] = field(default_factory=dict)
    archetype: str | None = None
    harm: HarmFacts | None = None
    late_plan: bool | None = None
    planned_cut_lead: int | None = None


def number(value):
    if value is None:
        return None
    if isinstance(value, dict):
        return F(value["num"], value["den"])
    return F(value)


def _time(value):
    from datetime import datetime

    return datetime.fromisoformat(value) if value else None


def read_sim(path, *, calibration=False):
    """Only read a complete synthetic simulation. Keep one shift's rows at a time."""
    import sqlite3
    from contextlib import closing
    from pathlib import Path

    from focus.sim.db import SCHEMA_VERSION
    from tools.scoring_lab.audit import check_measurements

    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        if db.execute("pragma user_version").fetchone()[0] != SCHEMA_VERSION:
            raise ValueError("SIMULATION_SCHEMA_OUTDATED")
        runs = list(db.execute("select * from sim_run"))
        if (
            len(runs) != 1
            or runs[0]["synthetic"] != 1
            or runs[0]["status"] != "COMPLETE"
            or runs[0]["schema_version"] != SCHEMA_VERSION
        ):
            raise ValueError("SIMULATION_INCOMPLETE")
        run_sha = runs[0]["policy_sha"]
        policy = simulation_policy(run_sha) if calibration else grading()
        if (
            run_sha != policy.semantic_sha
            or db.execute(
                "SELECT 1 FROM perf_team_shift WHERE policy_sha IS NOT ? LIMIT 1", (run_sha,)
            ).fetchone()
        ):
            raise ValueError("MIXED_POLICY")
        if db.execute(
            "SELECT 1 FROM plan_goal WHERE grading_policy_id IS NOT ? LIMIT 1", (policy.policy_id,)
        ).fetchone():
            raise ValueError("MIXED_POLICY")
        if db.execute("""select count(*) from perf_team_shift t
            left join sim_shift s on t.shift_id=s.shift_id
            where s.shift_id is null or t.production_day!=s.production_day or t.shift_number!=s.shift_number""").fetchone()[
            0
        ]:
            raise ValueError("UNBOUND_SHIFT")
        check_measurements(db, runs[0], policy_sha=control_policies().planning.semantic_sha)
        yield from _team_rows(db, runs[0]["scope"], policy)


def _team_rows(db, scope, policy):
    from focus.codec import strict_loads
    from tools.scoring_lab.components import extended

    must_wait = {
        (r["blocking_team"], r["shift_id"]): F(r["minutes"])
        for r in db.execute("""
        select w.blocking_team,w.shift_id,sum(w.person_minutes) as minutes
        from exec_wait w
        where w.root_cause='TEAM' and w.blocking_team<>w.team
          and exists (select 1 from perf_unit u where u.team=w.blocking_team and u.shift_id=w.shift_id
               and u.phase_id=w.blocking_phase and u.tier='MUST')
        group by w.blocking_team,w.shift_id""")
    }
    for row in db.execute("""select t.*,s.start,s.cutoff,p.finalized_at from perf_team_shift t
        join sim_shift s on s.shift_id=t.shift_id left join plan_run p on p.plan_id=t.plan_id
        order by t.production_day,t.shift_number,t.team"""):
        key = (row["team"], row["shift_id"])
        stops = {
            u["phase_id"]: u["evidence_ref"]
            for u in db.execute(
                "select * from exec_defect where team=? and shift_id=? and kind='STOPPED'", key
            )
        }
        units = tuple(
            UnitFact(
                u["unit_id"],
                u["line"],
                F(u["spm"]),
                u["tier"],
                u["status"],
                bool(u["relieved"]),
                bool(u["silent"]),
                tuple(strict_loads(u["claim_causes"] or "[]")),
                bool(u["oos_charged"]),
                u["origin"],
                u["stop_kind"],
                bool(u["skipped_by_choice"]),
                (stops[u["phase_id"]],) if stops.get(u["phase_id"]) else (),
            )
            for u in db.execute(
                "select * from perf_unit where team=? and shift_id=? order by unit_id", key
            )
        )
        off = tuple(
            OffplanFact(
                u["line"],
                number(u["spm"]),
                None if u["oos_by_choice"] is None else bool(u["oos_by_choice"]),
            )
            for u in db.execute(
                "select * from perf_offplan where team=? and shift_id=? order by phase_id", key
            )
        )
        raw = strict_loads(row["stored"])
        harm = HarmFacts(
            number(row["blocked_minutes_imposed"]),
            number(row["output_spm"]),
            number(row["rework_created_spm"]),
            row["defect_escapes"],
            row["oos_starts"],
            number(row["worked_minutes"]),
            number(row["hard_worked_minutes"]),
            number(row["delta_late_cost_cents"]),
            must_wait.get(key, F()),
            len(stops),
        )
        start, cut, final = map(_time, (row["start"], row["cutoff"], row["finalized_at"]))
        facts = TeamShiftFacts(
            "sim",
            scope,
            *key,
            date.fromisoformat(row["production_day"]),
            row["shift_number"],
            row["team_size"],
            number(row["available_spm"]),
            {k: number(raw[k]) for k in FIELDS},
            row["stored_status"],
            Decimal(row["stored_score"]) if row["stored_score"] is not None else None,
            row["policy_sha"],
            units,
            off,
            {
                int(k): number(v)
                for k, v in strict_loads(row["criticality"] or "{}").items()
                if v is not None
            },
            row["archetype"],
            harm,
            final > start if final and start else None,
            int((start - cut).total_seconds() / 60) if start and cut else None,
        )
        extended(facts, policy)
        yield facts
