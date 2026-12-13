"""Isolated synthetic research database. Never a planning, evidence or grade authority."""

import sqlite3
from pathlib import Path

SCHEMA_VERSION = 2
_SCHEMA = """
CREATE TABLE sim_run (
 run_id TEXT PRIMARY KEY, schema_version INTEGER NOT NULL, seed INTEGER, fleet_seed INTEGER,
 twin_pair_id TEXT, planning TEXT, purposes TEXT, policy_id TEXT, policy_sha TEXT,
 profile TEXT, aircraft INTEGER, days INTEGER, status TEXT, synthetic INTEGER CHECK (synthetic=1),
 status_label TEXT, scope TEXT, timezone TEXT
);
CREATE TABLE sim_shift (
 shift_id TEXT PRIMARY KEY, production_day TEXT, shift_number INTEGER, cutoff TEXT,
 start TEXT, end TEXT, plan_status TEXT, source_upserts INTEGER, source_removals INTEGER
);
CREATE TABLE plan_run (
 plan_id TEXT PRIMARY KEY, shift_id TEXT, purpose TEXT, decision_digest TEXT, valid INTEGER,
 mode TEXT, violations INTEGER, required_skips INTEGER, assignments INTEGER, unplaced INTEGER,
 late_cost_cents TEXT, incumbent_id TEXT, finalized_at TEXT, validation_id TEXT, controllable_late_cost_cents TEXT, stop_reason TEXT
);
CREATE TABLE plan_validation (
 validation_id TEXT PRIMARY KEY, plan_id TEXT UNIQUE, snapshot_sha TEXT, policy_sha TEXT,
 validator_version TEXT, coverage TEXT, repeatable INTEGER
);
CREATE TABLE plan_goal (
 goal_id TEXT PRIMARY KEY, plan_id TEXT, team TEXT, shift_id TEXT, b0 TEXT,
 membership_sha TEXT, grading_policy_id TEXT
);
CREATE TABLE plan_goal_unit (
 goal_id TEXT, unit_id TEXT, phase_id TEXT, segment INTEGER, line INTEGER, spm TEXT,
 tier TEXT, tier_reason TEXT, recognition TEXT, PRIMARY KEY(goal_id,unit_id)
) WITHOUT ROWID;
CREATE TABLE plan_job (
 plan_id TEXT, job TEXT, line INTEGER, soi TEXT, disposition TEXT, reason TEXT, release TEXT,
 PRIMARY KEY(plan_id,job)
) WITHOUT ROWID;
CREATE TABLE plan_commitment (
 plan_id TEXT, prior_assignment_id TEXT, assignment_id TEXT, phase_id TEXT, day_offset INTEGER,
 outcome TEXT, reason TEXT, PRIMARY KEY(plan_id,prior_assignment_id)
) WITHOUT ROWID;
CREATE TABLE plan_aircraft (
 plan_id TEXT, line INTEGER, customer TEXT, model TEXT, due TEXT, finish TEXT, late_minutes INTEGER,
 late_cost_cents TEXT, reason TEXT, PRIMARY KEY(plan_id,line)
);
CREATE TABLE plan_assignment (
 plan_id TEXT, assignment_id TEXT, shift_id TEXT, team TEXT, phase_id TEXT, job TEXT, soi TEXT,
 line INTEGER, start TEXT, end TEXT, crew TEXT, rank INTEGER, tier TEXT, spm TEXT, phase_kind TEXT,
 PRIMARY KEY(plan_id,assignment_id)
);
CREATE INDEX assignee ON plan_assignment(shift_id,team);
CREATE TABLE plan_capacity (
 shift_id TEXT, team TEXT, team_size INTEGER, available_spm TEXT, planned_spm TEXT,
 absences INTEGER, PRIMARY KEY(shift_id,team)
);
CREATE TABLE exec_work (
 shift_id TEXT, team TEXT, phase_id TEXT, assignment_id TEXT, line INTEGER, start TEXT, end TEXT,
 crew TEXT, status TEXT, cause TEXT, oos INTEGER, offplan INTEGER, worked_minutes INTEGER,
 PRIMARY KEY(shift_id,assignment_id)
);
CREATE TABLE exec_wait (
 team TEXT, shift_id TEXT, start TEXT, end TEXT, person_minutes INTEGER, blocking_phase TEXT,
 blocking_team TEXT, root_cause TEXT, phase_id TEXT
);
CREATE TABLE exec_defect (
 team TEXT, shift_id TEXT, phase_id TEXT, kind TEXT, origin_team TEXT, rework_spm INTEGER,
 evidence_ref TEXT
);
CREATE TABLE exec_disruption (
 shift_id TEXT, team TEXT, phase_id TEXT, cause TEXT, evidence_ref TEXT,
 PRIMARY KEY(shift_id,team,phase_id,cause)
) WITHOUT ROWID;
CREATE TABLE exec_supply (
 shift_id TEXT, line INTEGER, job TEXT, part TEXT, kind TEXT, expected_at TEXT
);
CREATE TABLE perf_team_shift (
 team TEXT, shift_id TEXT, production_day TEXT, shift_number INTEGER, team_size INTEGER,
 available_spm TEXT, stored TEXT, stored_status TEXT, stored_score TEXT, policy_sha TEXT,
 criticality TEXT, archetype TEXT, blocked_minutes_imposed TEXT, output_spm TEXT,
 rework_created_spm TEXT, defect_escapes INTEGER, oos_starts INTEGER, worked_minutes TEXT,
 hard_worked_minutes TEXT, delta_late_cost_cents TEXT, goal_id TEXT, plan_id TEXT,
 PRIMARY KEY(team,shift_id)
);
CREATE TABLE perf_unit (
 team TEXT, shift_id TEXT, unit_id TEXT, line INTEGER, spm TEXT, tier TEXT,
 status TEXT, relieved INTEGER, silent INTEGER, claim_causes TEXT, oos_charged INTEGER,
 origin TEXT, stop_kind TEXT, skipped_by_choice INTEGER, phase_id TEXT, reasons TEXT, goal_id TEXT,
 PRIMARY KEY(team,shift_id,unit_id)
);
CREATE TABLE perf_offplan (
 team TEXT, shift_id TEXT, line INTEGER, spm TEXT, oos_by_choice INTEGER, phase_id TEXT
);
CREATE TABLE perf_claim (
 team TEXT, shift_id TEXT, unit_id TEXT, cause TEXT, approved INTEGER, evidence_ref TEXT
);
CREATE TABLE perf_recognition (
 team TEXT, shift_id TEXT, unit_id TEXT, line INTEGER, base TEXT, bonus TEXT
);
CREATE INDEX event_wait ON exec_wait (shift_id,blocking_team);
CREATE INDEX event_defect ON exec_defect (shift_id,kind);
CREATE INDEX event_offplan ON perf_offplan (team,shift_id);
CREATE INDEX event_claim ON perf_claim (team,shift_id);
CREATE INDEX graded_phase ON perf_unit(shift_id,team,phase_id);
CREATE TABLE method_trait (
 team TEXT PRIMARY KEY, archetype TEXT, traits TEXT, disruption TEXT
);
CREATE TABLE method_source (
 shift_id TEXT, dataset TEXT, upserts INTEGER, removals INTEGER, PRIMARY KEY(shift_id,dataset)
);
"""


def open_db(path: Path) -> sqlite3.Connection:
    """Create a fresh study. Refuse to reuse or truncate an existing file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=False, mode=0o600)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.executescript(_SCHEMA)
    connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
    return connection
