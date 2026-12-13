"""Synthetic floor studies. Read the configured research database in a single read transaction."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from fractions import Fraction

from focus.codec import content_sha256, strict_loads
from focus.sim.db import SCHEMA_VERSION
from focus.web.envelope import ApiError, envelope, reason
from focus.web.operations import ALL_READERS, REGISTRY, page_limits
from focus.web.pagination import decode_cursor, encode_cursor
from focus.web.security import require_grants

_REQUIRED_TABLES = frozenset(
    model for op in REGISTRY if op.path.startswith("/sim/") for model in op.read_models
)
_LABELS = {"synthetic": True, "status_label": "DEMONSTRATION"}
_BUILD = "python -m focus.sim.runner --aircraft 50 --days 14 --db runtime/sim/fleet.db"
_TIMEOUT = "The simulation file is temporarily unavailable."
_SHIFT = "shift_id, production_day, shift_number, cutoff, start, end, plan_status"
_VALID = "p.valid=1 AND p.violations=0 AND p.required_skips=0"
# Only fixed query text appears here. Neither a file path nor a column name
# can be passed through a request. Each last sort key is a unique rowid.
_DISPATCH = (
    """SELECT a.assignment_id,a.line,a.soi,a.phase_kind,a.team,a.rank,a.start,a.end,
              a.crew,a.tier,a.spm,e.status,e.cause,e.start AS actual_start,e.end AS actual_end,
              e.worked_minutes FROM plan_assignment a
       JOIN plan_run p ON p.plan_id=a.plan_id AND p.shift_id=a.shift_id
       LEFT JOIN exec_work e ON e.shift_id=a.shift_id AND e.assignment_id=a.assignment_id
                         AND e.phase_id=a.phase_id
       WHERE a.shift_id=:shift_id AND p.purpose='EXECUTABLE' AND """
    + _VALID
    + " AND (:team IS NULL OR a.team=:team) AND (:line IS NULL OR a.line=:line)",
    ("a.rank", "a.rowid"),
)
_QUERIES = {
    "overview": (
        """SELECT s.shift_id,s.production_day,s.shift_number,s.plan_status,s.source_upserts,
                  s.source_removals,p.purpose,p.mode,p.valid,p.violations,p.required_skips,
                  p.assignments,p.unplaced,p.finalized_at,p.stop_reason
           FROM sim_shift s LEFT JOIN plan_run p ON p.shift_id=s.shift_id AND p.purpose=:purpose
           WHERE 1""",
        ("-s.rowid",),
    ),
    "aircraft": (
        """SELECT a.line,a.customer,a.model,a.due,a.finish,a.late_minutes,
                  CASE WHEN :costs THEN a.late_cost_cents END AS late_cost_cents,a.reason
           FROM plan_aircraft a JOIN plan_run p ON p.plan_id=a.plan_id
           WHERE p.shift_id=:shift_id AND p.purpose=:purpose AND """
        + _VALID
        + " AND (:line IS NULL OR a.line=:line)",
        ("a.line", "a.rowid"),
    ),
    "performance": (
        """SELECT team,team_size,stored_status,stored_score,stored,output_spm,available_spm,
                  worked_minutes,blocked_minutes_imposed,defect_escapes,rework_created_spm,
                  oos_starts,goal_id,policy_sha FROM perf_team_shift
           WHERE shift_id=:shift_id AND (:team IS NULL OR team=:team)""",
        ("team", "rowid"),
    ),
    "excusals": (
        """SELECT c.team,u.line,c.cause,c.approved,c.evidence_ref,c.unit_id,u.spm,u.status
           FROM perf_claim c LEFT JOIN perf_unit u ON u.shift_id=c.shift_id AND u.team=c.team
                AND u.unit_id=c.unit_id
           WHERE c.shift_id=:shift_id AND (:team IS NULL OR c.team=:team)
                 AND (:line IS NULL OR u.line=:line)""",
        ("c.team", "c.rowid"),
    ),
    "recognition": (
        """SELECT team,unit_id,line,base,bonus FROM perf_recognition
           WHERE shift_id=:shift_id AND (:team IS NULL OR team=:team)
                 AND (:line IS NULL OR line=:line)""",
        ("team", "rowid"),
    ),
    "dispatch": _DISPATCH,
    "gantt": _DISPATCH,
    "capacity": (
        """SELECT team,team_size,absences,available_spm,planned_spm FROM plan_capacity
           WHERE shift_id=:shift_id AND (:team IS NULL OR team=:team)""",
        ("team", "rowid"),
    ),
    "supply": (
        """SELECT line,job,part,kind,expected_at FROM exec_supply
           WHERE shift_id=:shift_id AND (:line IS NULL OR line=:line)""",
        ("line", "rowid"),
    ),
    "methods": (
        """SELECT dataset,upserts,removals FROM method_source WHERE shift_id=:shift_id""",
        ("dataset", "rowid"),
    ),
    "profile": (
        """SELECT team,archetype,traits,disruption FROM method_trait WHERE (:team IS NULL OR team=:team)""",
        ("team", "rowid"),
    ),
}
_AMOUNT = frozenset(
    {
        "late_cost_cents",
        "available_spm",
        "planned_spm",
        "spm",
        "worked_minutes",
        "output_spm",
        "blocked_minutes_imposed",
        "rework_created_spm",
        "base",
        "bonus",
    }
)


def require_all_teams(ctx):
    require_grants(ctx.identity, ALL_READERS)
    if not ctx.identity.scope.all_teams:
        raise ApiError("OUT_OF_SCOPE", "Simulation results require access to all teams.", 403)


def _unavailable(ctx, *, outdated=False):
    if outdated:
        notice = reason(
            "SIMULATION_SCHEMA_OUTDATED",
            "The simulation file is incompatible.",
            "Generate a new study with this release and configure FOCUS_SIM_DB to read it.",
        )
    else:
        notice = reason(
            "SIMULATION_NOT_RUN",
            "No floor simulation has been recorded.",
            "Run the simulator outside the dashboard to create the research file.",
        )
    return envelope(
        ctx,
        {**_LABELS, "build_command": _BUILD},
        status="blocked" if outdated else "unknown",
        reasons=[notice],
    )


_TRAIT_KEYS = [
    "name",
    "deviation",
    "skip_share",
    "skip_selector",
    "pull_ahead",
    "backfill",
    "oos_work",
    "oos_discretionary_share",
    "claim_behavior",
    "quality_stop",
    "efficiency",
    "completion_target",
]
_FLEET_KEYS = [
    "aircraft",
    "seed",
    "mode",
    "baseline_tasks",
    "rework_tasks",
    "horizon_days",
    "staffing",
    "first_line",
    "open_rework_percent",
    "late_part_percent",
    "utilization",
    "team_count",
]
_FLOOR_KEYS = [
    "duration_sigma",
    "planned_absence",
    "late_absence",
    "part_slip",
    "qa_reject",
    "new_undated",
    "dating",
    "oos_work",
    "oos_discretionary_share",
    "deviation",
    "pull_ahead",
    "idle_threshold_minutes",
    "pull_horizon_minutes",
    "unannounced_slip",
    "kit_shortage",
    "upstream_defect",
    "defect_found",
]


def _parameters(fields, allowed):
    return {
        k: fields[k] for k in allowed if k in fields and isinstance(fields[k], (str, int, type(None)))
    }


def _settings(value):
    # Simulator parameters may be fractional. Preserve decimal text without
    # introducing floating-point values in the canonical wire contract.
    payload = json.loads(value or "{}", parse_float=str)
    if not isinstance(payload, dict):
        raise TypeError("INVALID_SIMULATION_PROFILE")
    return payload


def _amount(raw):
    if raw is None:
        return None
    value = Fraction(raw)
    return {"num": str(value.numerator), "den": str(value.denominator)}


def _project(row):
    for field in _AMOUNT.intersection(row):
        row[field] = _amount(row[field])
    if "stored" in row:
        stored = strict_loads(row.pop("stored") or "{}")
        if not isinstance(stored, dict):
            raise TypeError("INVALID_SIMULATION_COMPONENTS")
        row["components"] = {
            field: _amount(stored.get(field)) for field in ("B0", "B", "E", "D", "Cp", "U", "Uc", "O")
        }
    if "crew" in row:
        people = strict_loads(row["crew"])
        if not isinstance(people, list) or not all(isinstance(p, str) for p in people):
            raise ValueError("INVALID_SIMULATION_CREW")
        row["crew"] = people
    if "traits" in row:
        # No trait override is persisted by the simulator as JSON null.
        row["traits"] = (
            {} if row["traits"] == "null" else _parameters(_settings(row["traits"]), _TRAIT_KEYS)
        )
    return row


def _page(db, ctx, op, params, revision, shift_id, costs):
    view = op.path.removeprefix("/sim/")
    query, order = _QUERIES[view]
    default, maximum = page_limits(ctx.services.policies.planning)
    limit = params.get("limit", default)
    if not 1 <= limit <= maximum:
        raise ApiError("INVALID_PARAMETER", "Choose a valid page size.", 400)
    filters = {k: v for k, v in params.items() if k not in {"cursor", "limit"}}
    args = {
        "purpose": "EXECUTABLE",
        "team": None,
        "line": None,
        **filters,
        "shift_id": shift_id,
        "costs": costs,
        "take": limit + 1,
    }
    keys = ",".join(order)
    if token := params.get("cursor"):
        after = decode_cursor(ctx, op, filters, token, revision=revision)
        marks = [f"key{i}" for i in range(len(order))]
        args.update(zip(marks, after, strict=True))
        query += f" AND ({keys}) > (:{',:'.join(marks)})"
    # Append private paging keys before FROM, and strip them before serialization.
    fields, _, source = query.partition(" FROM ")
    query = f"{fields}, {keys} FROM {source}"
    result = db.execute(query + f" ORDER BY {keys} LIMIT :take", args).fetchall()
    size = len(order)
    rows = [_project(dict(zip(r.keys()[:-size], r[:-size], strict=True))) for r in result[:limit]]
    marker = None
    if len(result) > limit:
        marker = encode_cursor(ctx, op, filters, revision, result[limit - 1][-size:])
    return rows, marker


def _read(ctx, op, params, db, stamp):
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA cache_size=-4096")
    db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1024 * 1024)
    db.execute("BEGIN")
    if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
        return _unavailable(ctx, outdated=True)
    # An incomplete copy cannot represent a consistent run. Refuse views in
    # place of required tables, even when the schema version was preserved.
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    if not _REQUIRED_TABLES <= tables:
        return _unavailable(ctx, outdated=True)
    run_rows = db.execute(
        """SELECT run_id,schema_version,seed,fleet_seed,planning,policy_sha,aircraft,days,status,
                  synthetic,status_label,timezone FROM sim_run LIMIT 2"""
    ).fetchall()
    if not run_rows:
        return _unavailable(ctx)
    run = dict(run_rows[0])
    if (
        len(run_rows) != 1
        or run.pop("schema_version") != SCHEMA_VERSION
        or run.pop("synthetic") != 1
        or run.pop("status_label") != "DEMONSTRATION"
    ):
        return _unavailable(ctx, outdated=True)

    # Keep the selector bounded even when a long experiment spans many shifts.
    shifts = [
        dict(row) for row in db.execute(f"SELECT {_SHIFT} FROM sim_shift ORDER BY start DESC LIMIT 501")
    ]
    teams = [row[0] for row in db.execute("SELECT team FROM method_trait ORDER BY team LIMIT 100")]
    selected = shifts[0] if shifts else None
    if "shift_id" in params:
        selected = db.execute(
            f"SELECT {_SHIFT} FROM sim_shift WHERE shift_id=?", (params["shift_id"],)
        ).fetchone()
        if selected is None:
            raise ApiError("NOT_FOUND", "No such simulation shift.", 404)
        selected = dict(selected)
    view = op.path.removeprefix("/sim/")
    costs = bool(ctx.identity.grants & {"manager", "scenario_planner"})
    revision = content_sha256((stamp, run, shifts[:1]))
    rows, marker = _page(db, ctx, op, params, revision, selected and selected["shift_id"], costs)
    data = {
        **_LABELS,
        "run": run,
        "shift": selected,
        "shifts": shifts[:500],
        "earlier_shifts": len(shifts) > 500,
        "teams": teams,
        "rows": rows,
    }
    messages = []
    if view == "overview":
        data["summary"] = dict(
            db.execute(
                """SELECT count(*) AS shifts, count(p.plan_id) AS plans,
               count(CASE WHEN p.valid=1 AND p.violations=0 AND p.required_skips=0 THEN 1 END) AS valid
               FROM sim_shift s LEFT JOIN plan_run p ON p.shift_id=s.shift_id AND p.purpose=?""",
                (params.get("purpose", "EXECUTABLE"),),
            ).fetchone()
        )
    if view == "profile":
        profile = _settings(db.execute("SELECT profile FROM sim_run").fetchone()[0])
        data["profile"] = {
            "fleet": _parameters(profile.get("fleet", {}), _FLEET_KEYS),
            "floor": _parameters(profile.get("floor", {}), _FLOOR_KEYS),
            **_parameters(profile, ("max_moves", "max_repairs", "traits_enabled")),
        }
    if view == "aircraft" and not costs:
        messages.append(
            reason(
                "ECONOMICS_RESTRICTED",
                "Aircraft costs are withheld.",
                "Ask a manager for economic details.",
            )
        )
    return envelope(
        ctx,
        data,
        status="ready" if rows or data.get("profile") else "empty",
        next_cursor=marker,
        reasons=messages,
    )


def read(ctx, op, params):
    require_all_teams(ctx)
    path = ctx.settings.sim_db
    try:
        if not path.is_file():
            return _unavailable(ctx)
        stat = path.stat()
        stamp = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
        uri = path.absolute().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=0.5)) as db:
            return _read(ctx, op, params, db, stamp)
    except sqlite3.OperationalError as exc:
        if getattr(exc, "sqlite_errorcode", None) in (
            sqlite3.SQLITE_BUSY,
            sqlite3.SQLITE_LOCKED,
            sqlite3.SQLITE_CANTOPEN,
        ):
            raise ApiError("SIMULATION_UNAVAILABLE", _TIMEOUT, 503) from None
        return _unavailable(ctx, outdated=True)
    except (sqlite3.DatabaseError, ValueError, TypeError, ArithmeticError, RecursionError):
        return _unavailable(ctx, outdated=True)
    except OSError:
        raise ApiError("SIMULATION_UNAVAILABLE", _TIMEOUT, 503) from None
