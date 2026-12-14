"""Strict CND wire boundary for stored candidates and signed plan envelopes.

A CND digest covers all fields except id and sha. A stored candidate consists of
just those bytes. The publication envelope embeds the complete record instead.
No field in these bytes chooses a schema, imports a module or supplies authority.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import fields
from datetime import date, datetime
from fractions import Fraction
from hashlib import sha256
from types import FunctionType, MappingProxyType
from typing import get_type_hints

from focus import plan_wire
from focus.codec import _convert, canonical_chunks, strict_loads
from focus.contracts.planning import (
    Assignment,
    CandidatePlan,
    CommitmentResult,
    Duty,
    ValidationViolation,
)
from focus.data.typed_batches import batch_readers
from focus.economics.types import Completion, CostSummary, LineCost, WeightRecord

# Same uncompressed boundary as Plans.read_candidate, including detached callers.
_MAX_BYTES = 512 * 1024 * 1024
_INVALID = "ARTIFACT_UNDECODABLE"


class CandidateDecodeError(ValueError):
    """Bounded public codes only, never include raw values or names in diagnostics."""

    def __init__(self, code: str, reason: str | None = None):
        super().__init__(code)
        self.code = code
        self.reason = reason or code


def _object(value, schema, optional=None):
    """Close the object fields that are deliberately opaque in CandidatePlan."""
    if type(value) is not dict:
        raise CandidateDecodeError(_INVALID, "TYPE_MISMATCH")
    if not schema.keys() <= value.keys():
        raise CandidateDecodeError(_INVALID, "MISSING_FIELD")
    extra = value.keys() - schema.keys()
    if extra and (not optional or not extra <= optional.keys()):
        raise CandidateDecodeError(_INVALID, "UNKNOWN_FIELD")
    result = {}
    for key, spec in schema.items():
        item = value[key]
        result[key] = item.take(key, spec) if type(item) is _TypedCollection else _read(item, spec)
    if extra:
        result.update({k: _read(value[k], optional[k]) for k in sorted(extra)})
    return result


def _read(value, spec):
    if type(spec) is dict:
        return _object(value, spec)
    if type(spec) is FunctionType:
        return spec(value)
    # Same domain conversion as decode_canonical. This JSON has already been
    # parsed once with strict_loads, including duplicate-key and float rejection.
    return _convert(value, spec, True)


def _rows(spec):
    def parse(value):
        if type(value) is not list:
            raise CandidateDecodeError(_INVALID, "TYPE_MISMATCH")
        return tuple(_read(row, spec) for row in value)

    return parse


def _assignment(value, read):
    try:
        return read(value)
    except ValueError as exc:
        # Assignment rejects both empty crews and duplicate people. Preserve
        # the more specific V5 reason without constructing an invalid record.
        if str(exc) == "CREW_SIZE_MISMATCH" and value["crew"]:
            raise CandidateDecodeError(_INVALID, "CREW_DUPLICATE_PERSON") from None
        raise


def _record_rows(schema):
    """Resolve nested field readers once per array or bounded wire batch.

    Each call owns its timestamp cache. No plan data crosses validation
    passes. The outer list and per-row domain checks still apply.
    """

    def parse(value):
        if type(value) is not list:
            if schema is Assignment:
                raise CandidateDecodeError(_INVALID, "TYPE_MISMATCH")
            return _convert(value, tuple[schema, ...], True)
        if not value:
            return ()
        read = batch_readers({"row": schema})["row"]
        if schema is Assignment:
            return tuple(_assignment(row, read) for row in value)
        return tuple(map(read, value))

    return parse


def _key(value):
    # Preserve the supplied order. Comparison against the independent result
    # belongs to E_ECONOMICS, not a reordering or normalization by this reader.
    fields = {
        "commitments_defended": int,
        "commitments_exact": int,
        "unknown_completion_aircraft": int,
        "controllable_known_cents": Fraction,
        "travel_plus_wait_minutes": int,
        "ot_minutes": int,
        "continuity_breaks": int,
        "deferred_phases": int,
        "signature": str,
    }
    if type(value) is not list or len(value) != len(fields):
        raise CandidateDecodeError(_INVALID, "INVALID_OBJECTIVE_KEY")
    items = []
    for pair in value:
        if (
            type(pair) is not list
            or len(pair) != 2
            or type(pair[0]) is not str
            or pair[0] not in fields
        ):
            raise CandidateDecodeError(_INVALID, "INVALID_OBJECTIVE_KEY")
        items.append((pair[0], _read(pair[1], fields.pop(pair[0]))))
    return tuple(items)


_COUNTS = Mapping[str, int]
_LINES = tuple[int, ...]
_REJECTION = {
    "path": str,
    "candidate_id": str,
    "required_skips": int,
    "violations": int,
    "sample": tuple[ValidationViolation, ...],
}
_DRIFT = {
    "repair_controllable_known_cents": Fraction,
    "full_controllable_known_cents": Fraction,
    "controllable_delta_cents": Fraction,
    "costs_comparable": bool,
    "repair_unknown_aircraft": _LINES,
    "full_unknown_aircraft": _LINES,
    "repair_deferred_phases": int,
    "full_deferred_phases": int,
    "aircraft_completion_moved": int,
    "max_completion_days_moved": Fraction,
    "repair_seconds": Fraction,
}


def _rejection(value):
    # A failed repair FINAL can also name a validation id. Rejected search
    # alternatives were never stored and have no such reference.
    return _object(value, _REJECTION, {"validation_id": str})


def _planning(value):
    return _object(
        value,
        {
            "mode": str,
            "requested": str,
            "ran": str,
            "reason": str,
            "hints": int,
            "kept": int,
            "rehomed": int,
            "deferred": int,
            "deferred_phases": int,
        },
        {
            "target_shift": {"date": date, "number": int, "start_utc": datetime},
            "drift": _DRIFT,
            "prior_attempt_ms": int,
            "repair_rejection": {"code": str, "rejections": _rows(_rejection), "elapsed_ms": int},
        },
    )


def _move(value):
    if type(value) is dict and value.get("kind") == "solver":
        return _object(value, {"kind": str, "probe": int})
    return _object(value, {"kind": str, "jobs": tuple[str, ...], "note": str})


_OBJECTIVE = {
    "plan": str,
    "cost_steering": str,
    "message": str,
    "aircraft": int,
    "cost_known": int,
    "rate_known": int,
    "aircraft_without_rate": _LINES,
    "due_date_known": int,
    "aircraft_without_due_date": _LINES,
    "past_due_when_planned": _LINES,
    "finish_known": int,
    "finish_conditional": int,
    "finish_unknown": int,
    "aircraft_without_finish": _LINES,
    "cost_unknown_by_reason": _COUNTS,
    "unplanned_open_jobs": int,
    "unplanned_open_jobs_by_reason": _COUNTS,
}
_COMMON = {
    "algorithm": str,
    "version": str,
    "proof": str,
    "global_optimality_proven": bool,
    "mode": str,
    "planning": _planning,
    "objective": _OBJECTIVE,
    "snapshot_id": str,
    "source_run_id": str,
    "scope": str,
    "policy_id": str,
    "policy_sha": str,
    "purpose": str,
    "assignment_commitments": Mapping[str, str],
    "decision_digest": str,
    "incumbent_id": str | None,
    "worker_run_id": str | None,
}
_PATH = {**_COMMON, "path": str}
_FINAL = {
    **_COMMON,
    "created_at": datetime,
    "stop_reason": str,
    "repeatable": bool,
    "seed": int,
    "budget_seconds": int | str,
    "max_moves": int,
    "first_pass_budget_share": str,
    "first_pass_ms": int,
    "search_ms": int,
    "search_share": str,
    "warnings": tuple[str, ...],
    "stages": _rows({"name": str, "ms": int, "candidates": int, "accepted": int, "note": str}),
    "moves": int,
    "accepted_moves": _rows({"path": str, "move": _move, "level": str | None, "number": int}),
    "validated": int,
    "validator_rejections": _rows(_REJECTION),
    "path_validations": _rows({"candidate_id": str, "validation_id": str, "checks": _COUNTS}),
    "paths_used": tuple[str, ...],
    "solver": {"status": str, "reason": str, "proof_scope": str},
    "engine": {"requested": str, "available": bool, "used": str, "reason": str | None},
    "baseline_comparison": {
        "baseline_key": _key,
        "final_key": _key,
        "improved_level": str | None,
        "baseline_costs": CostSummary,
        "final_costs": CostSummary,
        "planning": _planning,
    },
    "weights": Mapping[str, WeightRecord],
    "model_rate_estimates": _rows(
        {
            "line": int,
            "customer": str | None,
            "operator": str | None,
            "minor_model": int | None,
            "daily_rate_cents": Fraction | None,
            "source": str | None,
        }
    ),
    "readiness_gaps": _COUNTS,
    "criticality": {
        "aircraft": int,
        "known": int,
        "unknown": int,
        "states": _COUNTS,
        "highest_cost_per_day_usd": Fraction | None,
        "lines": _rows(
            {"line": int, "state": str, "cost_per_day_usd": Fraction | None, "weight": Fraction | None}
        ),
    },
    "commitment_outcomes": Mapping[str, str],
    "disposition_counts": _COUNTS,
    "deferred_by_reason": _COUNTS,
    "jobs": int,
    "phases": int,
}
_INCUMBENT = {
    "status": str,
    "detail": str,
    "head_at_admission": str | None,
    "head_at_schedule": str | None,
    "head_moved": bool,
    "horizon_calendar_days": int,
    "assignments_considered": int,
    "outcomes": _COUNTS,
}


def _receipt(value):
    # The optional declared cap and synthetic marker are diagnostics only.
    # They never supply the V8 denominator or establish a real person's origin.
    optional = {"cap": int, "mock_data": bool, "candidate_encoding": str}
    if type(value) is dict and "path" in value:
        return _object(value, _PATH, optional)
    return _object(value, _FINAL, {**optional, "incumbent": _INCUMBENT})


def _schema():
    hints = get_type_hints(CandidatePlan)
    specs = {field.name: hints[field.name] for field in fields(CandidatePlan) if field.init}
    return {
        **specs,
        "assignments": _record_rows(Assignment),
        "duties": _record_rows(Duty),
        "dispositions": _rows(
            {
                "job": str,
                "disposition": str,
                "reason": str | None,
                "release_minute": int | None,
                "deferred": tuple[tuple[str, str], ...],
            }
        ),
        "aircraft_outcomes": _rows({"line": int, "completion": Completion, "cost": LineCost}),
        "commitment_results": tuple[CommitmentResult, ...],
        "objective_key": _key,
        "receipt": _receipt,
    }


_FULL = _schema()
_UNSIGNED = {k: v for k, v in _FULL.items() if k not in CandidatePlan.__hash_exclude__}


_BATCH_SPECS = {
    (key,): _FULL[key] for key in ("assignments", "duties", "dispositions", "commitment_results")
}
_BATCH_SPECS.update(
    {("receipt", key): _FINAL[key] for key in ("assignment_commitments", "commitment_outcomes")}
)


class _TypedCollection:
    """One checked field. A JSON object, list or tuple cannot claim this fast path."""

    __slots__ = ("_key", "_spec", "_value")

    def __init__(self, key, spec, value):
        self._key = key
        self._spec = spec
        self._value = value

    def take(self, key, spec):
        # The two receipt maps have the same schema. Bind both schema and field.
        if self._key != key or self._spec is not spec:
            raise CandidateDecodeError(_INVALID, "TYPE_MISMATCH")
        self._spec = None
        return self._value


def candidate_crews(candidate):
    """Preserve the specific stale-crew diagnostic after a failed CND rehash."""
    rows = candidate["assignments"]
    if type(rows) is _TypedCollection and rows._key == "assignments":
        return tuple(row.crew for row in rows._value)
    return tuple(row["crew"] for row in rows)


def _decode_error(exc):
    if str(exc) == "CANDIDATE_HASH_MISMATCH":
        return CandidateDecodeError("PLAN_HASH_MISMATCH")
    reason = getattr(exc, "code", None)
    if str(exc) in {
        "CREW_SIZE_MISMATCH",
        "SEGMENT_INVALID",
        "NEGATIVE_DUTY_MINUTES",
        "INVALID_TRAVEL_LINES",
    }:
        reason = str(exc)
    return CandidateDecodeError(_INVALID, reason)


class PlanBatches:
    """Type ordered plan sections as the bounded reader emits complete JSON rows.

    Each reader owns one instance. Its backing reader checks canonical spelling
    and field order, including object keys crossing batch boundaries. The caller
    must exhaust the document and verify the normalized candidate before use.
    """

    def __init__(self, prefix=()):
        if prefix not in ((), ("plan",)):
            raise ValueError("INVALID_PLAN_PREFIX")
        self._specs = {prefix + field: spec for field, spec in _BATCH_SPECS.items()}
        self.paths = frozenset(self._specs)
        self._pending = {}

    def __call__(self, path, container):
        kind = dict if path[-2:-1] == ("receipt",) else list
        if path not in self._specs or type(container) is not kind:
            raise CandidateDecodeError(_INVALID, "TYPE_MISMATCH")
        try:
            group = _read(container, self._specs[path])
        except CandidateDecodeError:
            raise
        except (ValueError, TypeError, OverflowError, RecursionError) as exc:
            raise _decode_error(exc) from None
        items = self._pending.setdefault(path, kind())
        if kind is dict:
            if items and group and next(iter(group)) <= next(reversed(items)):
                raise CandidateDecodeError("NON_CANONICAL")
            items.update(group)
        else:
            items.extend(group)

    def finish_collection(self, path, empty):
        items = self._pending.pop(path, None)
        if items is None or type(empty) is not type(items) or empty:
            raise CandidateDecodeError(_INVALID, "TYPE_MISMATCH")
        value = tuple(items) if type(items) is list else MappingProxyType(items)
        return _TypedCollection(path[-1], self._specs.pop(path), value)


def _check_encoding(doc, raw):
    # bytes.startswith compares in place and rejects a partial final chunk.
    pos = 0
    for chunk in canonical_chunks(doc):
        if not raw.startswith(chunk, pos):
            raise CandidateDecodeError("NON_CANONICAL")
        pos += len(chunk)
    if pos != len(raw):
        raise CandidateDecodeError("NON_CANONICAL")


def _decode(*, raw, value, candidate_id):
    try:
        if raw is not None:
            if type(raw) is not bytes or len(raw) > _MAX_BYTES:
                raise CandidateDecodeError(_INVALID, "PAYLOAD_SIZE_OR_TYPE")
            framed = raw.startswith(plan_wire.CANDIDATE_START)
            value = plan_wire.read_framed(raw, batch=PlanBatches()) if framed else strict_loads(raw)
        if type(value) is not dict:
            raise CandidateDecodeError("ARTIFACT_TYPE")
        full = raw is None or "id" in value or "sha" in value
        data = _object(value, _FULL if full else _UNSIGNED)
        del value
        if raw is not None:
            if framed:
                # CND hashes the unsigned envelope. The constructor re-encodes
                # every normalized field and checks the exact digest below.
                if full or not plan_wire.is_dense(data["receipt"]):
                    raise CandidateDecodeError("NON_CANONICAL")
            else:
                if not full and plan_wire.is_dense(data["receipt"]):
                    raise CandidateDecodeError("NON_CANONICAL")
                _check_encoding(data, raw)
        if not full:
            digest = sha256(raw).hexdigest()
            data.update(id="CND-" + digest, sha=digest)
        if data["id"] != "CND-" + data["sha"] or (
            candidate_id is not None and (type(candidate_id) is not str or candidate_id != data["id"])
        ):
            raise CandidateDecodeError("PLAN_HASH_MISMATCH")
        # The domain constructor freezes all collections and independently
        # rehashes the unsigned fields, including every nested declaration.
        return CandidatePlan(**data)
    except CandidateDecodeError:
        raise
    except (ValueError, TypeError, OverflowError, RecursionError) as exc:
        raise _decode_error(exc) from None


def decode_candidate(raw: bytes, *, candidate_id: str | None = None) -> CandidatePlan:
    """Accept canonical full or unsigned CND bytes and verify an optional external id."""
    if raw is None:
        raise CandidateDecodeError(_INVALID, "PAYLOAD_SIZE_OR_TYPE")
    return _decode(raw=raw, value=None, candidate_id=candidate_id)


def decode_candidate_object(value: dict, *, candidate_id: str | None = None) -> CandidatePlan:
    """Read a full record nested inside a strict, separately canonical-checked envelope."""
    return _decode(raw=None, value=value, candidate_id=candidate_id)
