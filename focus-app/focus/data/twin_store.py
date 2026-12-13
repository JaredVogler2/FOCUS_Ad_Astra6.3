"""Append-only twin builds. A request reads a single, scoped projection, never a schedule."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from fractions import Fraction

from focus.calendar import parse_shift_id
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.fixture_store import FixtureStore
from focus.data.sql import SqlError, bulk_insert
from focus.data.twin_inputs import TwinIdentity, current_identity
from focus.money import display_decimal

LAYERS = ("OBSERVED", "PLANNED", "FORECAST", "UNKNOWN")


def _fraction(value):
    return Fraction(value["num"], value["den"]) if isinstance(value, dict) else Fraction(value)


def _wire(obj):
    return strict_loads(canonical_bytes(obj))


@dataclass(frozen=True, slots=True)
class TwinBuildResult:
    identity: TwinIdentity
    built_at: datetime
    checks: tuple
    display: dict

    @property
    def twin_key(self):
        return self.identity.key

    @property
    def ok(self):
        return bool(self.checks) and all(check["ok"] for check in self.checks)

    @property
    def cells(self):
        return self.display.get("cells", [])

    @property
    def proof(self):
        return {"checks": self.checks, "display_sha": content_sha256(self.display)}


def _cell_rows(result):
    digest = content_sha256(result.proof)
    for c in result.cells:
        _, day, number = parse_shift_id(c["shift_id"])
        yield {
            "TwinKey": result.twin_key,
            "Team": c["team"],
            "ShiftId": c["shift_id"],
            "ShiftDate": day,
            "ShiftNumber": number,
            "LineNumber": c["line"],
            "Layer": c["layer"],
            "PersonMinutesDisplay": display_decimal(_fraction(c["person_minutes"])),
            "DutyMinutes": c["duty_minutes"],
            "Jobs": c["jobs"],
            "ReconciliationSha": digest,
            "BuiltAtUtc": result.built_at,
        }


def _cell_signature(row):
    return (
        row["Team"],
        row["ShiftId"],
        str(row["ShiftDate"]),
        row["ShiftNumber"],
        row["LineNumber"],
        row["Layer"],
        str(row["PersonMinutesDisplay"]),
        row["DutyMinutes"],
        row["Jobs"],
        row["ReconciliationSha"],
    )


def _verified(key, identity, built_at, ok, proof, display, signatures):
    result = TwinBuildResult(identity, built_at, tuple(proof["checks"]), display)
    if (
        result.twin_key != key
        or result.ok != ok
        or proof["display_sha"] != content_sha256(display)
        or sorted(_cell_signature(r) for r in _cell_rows(result)) != sorted(signatures)
    ):
        return TwinBuildResult(identity, built_at, ({"code": "stored_projection", "ok": False},), {})
    return result


def load_twin(store, scope, key):
    if isinstance(store, FixtureStore):
        doc = store.get("twin:" + scope)
        head = doc.get("builds", {}).get(key)
        if not head:
            return None
        return _verified(
            key,
            TwinIdentity(**head["identity"]),
            datetime.fromisoformat(head["built_at"]),
            head["ok"],
            head["proof"],
            head["display"],
            (_cell_signature(r) for r in doc.get("cells", {}).values() if r["twin_key"] == key),
        )
    builds = store.resolve("focus.TwinBuild")
    cells = store.resolve("focus.TwinCell")
    source = store.resolve("focus.SourceRun")
    with store.transaction() as cur:
        cur.execute(
            f"""SELECT b.SourceRunId,b.ExecutablePlanId,b.ForecastPlanId,b.PolicyId,
                b.EvaluationSetSha,b.BuiltAtUtc,b.Ok,b.ChecksPayload,b.DisplayPayload
                FROM {builds} b JOIN {source} r ON r.SourceRunId=b.SourceRunId
                WHERE b.TwinKey=%s AND r.ScopeKey=%s AND CONVERT(varbinary(256),r.ScopeKey)=%s""",
            (key, scope, bytearray(scope.encode("utf-16le"))),
        )
        head = cur.fetchone()
        if not head:
            return None
        cur.execute(
            f"""SELECT Team,ShiftId,CONVERT(char(10),ShiftDate,23),ShiftNumber,LineNumber,
                    Layer,CONVERT(varchar(32),PersonMinutesDisplay),DutyMinutes,Jobs,ReconciliationSha
                    FROM {cells} WHERE TwinKey=%s""",
            (key,),
        )
        return _verified(
            key,
            TwinIdentity(*head[:5]),
            head[5].replace(tzinfo=UTC),
            bool(head[6]),
            strict_loads(head[7]),
            strict_loads(head[8]),
            cur.fetchall(),
        )


def store_twin(store, scope, result):
    key = result.twin_key
    if isinstance(store, FixtureStore):
        with store.transaction("twin:" + scope) as doc:
            builds = doc.setdefault("builds", {})
            if key not in builds:
                builds[key] = _wire(
                    {
                        "identity": asdict(result.identity),
                        "built_at": result.built_at,
                        "ok": result.ok,
                        "proof": result.proof,
                        "display": result.display,
                    }
                )
                cells = doc.setdefault("cells", {})
                for i, row in enumerate(_cell_rows(result)):
                    cells[key + ":" + str(i)] = _wire(dict(row, twin_key=key, built_at=result.built_at))
    else:
        table = store.resolve("focus.TwinBuild")
        source = store.resolve("focus.SourceRun")
        identity = result.identity
        with store.transaction() as cur:
            cur.execute(
                f"""SELECT 1 FROM {source} WHERE SourceRunId=%s AND ScopeKey=%s
              AND CONVERT(varbinary(256),ScopeKey)=%s AND PolicyId=%s""",
                (
                    identity.source_run_id,
                    scope,
                    bytearray(scope.encode("utf-16le")),
                    identity.policy_id,
                ),
            )
            if not cur.fetchone():
                raise SqlError("SCOPE_MISMATCH")
            # Serialize publication for a single content address. The evaluator
            # has SELECT/INSERT only, and never requires UPDATE rights.
            cur.execute(
                """DECLARE @lock int;
                EXEC @lock=sp_getapplock @Resource=%s,@LockMode='Exclusive',
                  @LockOwner='Transaction',@LockTimeout=10000;
                SELECT @lock""",
                ("focus.Twin:" + key,),
            )
            if cur.fetchone()[0] < 0:
                raise SqlError("TWIN_LOCK_UNAVAILABLE")
            cur.execute(f"SELECT 1 FROM {table} WHERE TwinKey=%s", (key,))
            if not cur.fetchone():
                cur.execute(
                    f"""INSERT INTO {table} (TwinKey,SourceRunId,ExecutablePlanId,ForecastPlanId,
                     PolicyId,EvaluationSetSha,Ok,ChecksPayload,DisplayPayload,BuiltAtUtc)
                     VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (
                        key,
                        identity.source_run_id,
                        identity.plan_id,
                        identity.forecast_plan_id,
                        identity.policy_id,
                        identity.evaluation_set_sha,
                        int(result.ok),
                        bytearray(canonical_bytes(result.proof)),
                        bytearray(canonical_bytes(result.display)),
                        result.built_at.replace(tzinfo=None).isoformat(timespec="microseconds"),
                    ),
                )
                bulk_insert(cur, store.catalog, "focus.TwinCell", _cell_rows(result))
    saved = load_twin(store, scope, key)
    if saved is None:
        raise SqlError("TWIN_READBACK_FAILED")
    return saved


def behind_station(gate, display_date):
    """Only this display quantity moves with the selected day. Frozen values never do."""
    stop = gate.get("stopped")
    effective = gate["effective_gate_date"]
    end = min(display_date, date.fromisoformat(stop)) if stop else display_date
    age = (end - date.fromisoformat(effective)).days if effective else None
    cap = gate["cap_days"]
    return {
        **{
            k: gate[k]
            for k in ("line", "station", "basis", "gate_date", "grace_days", "effective_gate_date")
        },
        "age_days": age,
        "factor": Fraction(min(cap, max(age, 0)), cap) if age is not None else None,
    }


def _totals(rows, present):
    amounts = {}
    for name in ("person_minutes", "duty_minutes", "ot_minutes", "virtual_duty_minutes", "b", "cp"):
        values = [row[name] for row in rows if name in row]
        amounts[name] = sum(map(_fraction, values)) if values else None
        if present and not values and name not in ("b", "cp"):
            amounts[name] = Fraction() if name == "person_minutes" else 0
        if amounts[name] is not None and name in ("duty_minutes", "ot_minutes", "virtual_duty_minutes"):
            amounts[name] = int(amounts[name])
    amounts["jobs"] = len({j for row in rows for j in row["_ids"]}) if present else None
    return amounts


def _display(result, teams, params, as_of):
    data = result.display
    query_team = params.get("team")
    day = params.get("date")
    shift = params.get("shift")
    selected_line = params.get("line")
    display_date = (
        date.fromisoformat(str(day)) if day else as_of.date() if isinstance(as_of, datetime) else as_of
    )

    def visible(row):
        if teams is not None and row["team"] not in teams or query_team and query_team != row["team"]:
            return False
        if "line" in row and selected_line is not None and int(selected_line) != row["line"]:
            return False
        if "shift_id" in row:
            _, d, s = parse_shift_id(row["shift_id"])
            return (not day or str(day) == d.isoformat()) and (not shift or int(shift) == s)
        return True

    rows = [r for r in data["cells"] if visible(r)]
    totals = {}
    lines = defaultdict(Counter)
    for row in data["inventory"]:
        if visible(row):
            lines[row["line"], row["layer"]].update(row["states"])
    for layer in LAYERS:
        group = [r for r in rows if r["layer"] == layer]
        totals[layer] = _totals(
            group, bool(group) or (layer == "UNKNOWN" and bool(lines) and not day and not shift)
        )
    efforts = defaultdict(Fraction)
    for r in rows:
        efforts[r["line"], r["layer"]] += _fraction(r["person_minutes"])
    inventory = [
        {
            "line": line,
            "layer": layer,
            "states": dict(states),
            "jobs": states.total(),
            "person_minutes": efforts[line, layer],
        }
        for (line, layer), states in sorted(lines.items())
    ]
    authorized = {r["line"] for r in inventory} | {r["line"] for r in rows}
    frozen = [r for r in data["frozen"] if visible(r)]
    total = {k: sum((_fraction(r[k]) for r in frozen), Fraction()) for k in ("base", "bonus")}
    return _wire(
        {
            "cells": [{k: v for k, v in r.items() if k != "_ids"} for r in rows],
            "totals": totals,
            "unknown": {"attendance": [r for r in data["attendance"] if visible(r)]},
            "inventory_by_line": inventory,
            "frozen_recognition": {"label": "FROZEN_AT_PUBLICATION", "total": total, "by_cell": frozen},
            "behind_station": {
                "display_date": display_date,
                "rows": [
                    behind_station(g, display_date) for g in data["gates"] if g["line"] in authorized
                ],
            },
        }
    )


def read_twin(store, scope, teams, binding, params, as_of):
    requested = params.get("twin_key")
    if not requested:
        identity = current_identity(store, scope, binding)
        if not identity:
            return None
        requested = identity.key
    result = load_twin(store, scope, requested)
    if result is None:
        return None
    report = {
        "twin_key": requested,
        "built_at": result.built_at.isoformat().replace("+00:00", "Z"),
        **asdict(result.identity),
        "reconciliation": {"ok": result.ok, "checks": list(result.checks)},
    }
    if result.ok:
        report.update(_display(result, teams, params, as_of))
    return report
