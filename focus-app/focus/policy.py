"""Immutable PolicyFile v2 bundles. See registry §2 and owner ruling A-04.

The content digest names the exact merged document for audit. The semantic
digest binds behavior across revisions, including corrections to references.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from ._policy_schema import SCHEMA, decimal_text, text
from .codec import canonical_bytes, content_sha256, strict_loads

if TYPE_CHECKING:
    from .config import Settings

AUTHORITIES = frozenset(
    {
        "user_requirement",
        "owner_decision",
        "manual_specified",
        "fixture_default",
        "demo_default",
        "open_decision",
    }
)
TOGGLEABLE_KEYS = frozenset({"duration.default_statistic"})
REQUIRED_KEYS: dict[str, frozenset[str]] = {name: frozenset(keys) for name, keys in SCHEMA.items()}
_PURPOSES = {
    "rebuild-v1": "ALL",
    "grading-demo-v1": "GRADING",
    "grading-demo-v2": "GRADING",
    "gridiron-v1": "GRIDIRON",
}
_HEADER = {
    "type",
    "schema_version",
    "policy_key",
    "revision",
    "scope",
    "mode",
    "purpose",
    "effective_from_utc",
    "effective_to_utc",
    "includes",
    "note",
    "values",
}
_EFFECTS = {"INFO", "CONDITIONAL", "BLOCKS_EXECUTABLE", "BLOCKS_ALL_PLANS", "BLOCKS_RUN"}


class PolicyError(Exception):
    """Stable reason code and a diagnostic independent of the source file path."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(f"{code}: {message}")


def _require(valid: bool, field_name: str, code: str = "POLICY_INVALID") -> None:
    if not valid:
        raise PolicyError(code, field_name)


def _freeze(value: Any) -> Any:
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(map(_freeze, value))
    return value


def semantic_document(merged: Mapping[str, Any]) -> dict[str, Any]:
    """Project the A-04 compatibility fields from a merged document."""
    return {
        **{k: merged[k] for k in ("policy_key", "scope", "mode", "purpose")},
        "values": {
            name: {k: row[k] for k in ("value", "unit", "authority")}
            for name, row in merged["values"].items()
        },
    }


def policy_hashes(merged: Mapping[str, Any]) -> tuple[str, str]:
    """Return semantic and content SHA-256 digests, respectively."""
    return (
        content_sha256(semantic_document(merged)),
        content_sha256(merged),
    )


@dataclass(frozen=True, slots=True)
class PolicyValue:
    value: Any
    unit: str
    authority: str
    ref: str


@dataclass(frozen=True, slots=True)
class OpenDecision:
    id: str
    topic: str
    keys: tuple[str, ...]
    fixture_choice: Any
    live_effect: str


@dataclass(frozen=True, slots=True)
class DecidedDecision:
    id: str
    decision: str
    decided_by: str
    decided_on: str
    policy_key: str


@dataclass(frozen=True, slots=True)
class ReadinessGapSpec:
    code: str
    effect: str
    detail: str
    scope: str = "POLICY"

    @property
    def decision_ref(self) -> str:
        return self.code


def _gap(decision: OpenDecision) -> ReadinessGapSpec:
    # P01-04. Only the leading qualifier denotes a class. Words later in
    # the explanation (e.g. a description of job-level effects) do not.
    match = re.match(r"Gap (\S+) \((?:scope POLICY(?:, )?)?([A-Z_]*)\)", decision.live_effect)
    effect = "BLOCKS_EXECUTABLE"
    if match:
        _require(match[1] == decision.id, f"{decision.id}.live_effect")
        effect = match[2] or effect
        _require(effect in _EFFECTS, f"{decision.id}.live_effect")
    return ReadinessGapSpec(decision.id, effect, decision.live_effect)


@dataclass(frozen=True, slots=True)
class Policy:
    policy_key: str
    revision: int
    scope: str
    mode: str
    purpose: str
    values: Mapping[str, PolicyValue] = field(repr=False)
    open_decisions: tuple[OpenDecision, ...] = field(repr=False)
    decided_decisions: tuple[DecidedDecision, ...] = field(repr=False)
    semantic_sha: str
    content_sha: str
    content_document: Mapping[str, Any] = field(repr=False)

    @property
    def policy_id(self) -> str:
        return "POL-" + self.content_sha

    @property
    def semantic_document(self) -> Mapping[str, Any]:
        return _freeze(semantic_document(self.content_document))

    def raw(self, key: str) -> PolicyValue:
        if key not in self.values:
            raise PolicyError("POLICY_UNKNOWN_KEY", key)
        return self.values[key]

    def _typed(self, key: str, expected: type) -> Any:
        value = self.raw(key).value
        if type(value) is not expected:  # bool is a subclass of int
            raise PolicyError("POLICY_TYPE_MISMATCH", f"{key} requires {expected.__name__}")
        return value

    def int(self, key: str) -> int:
        return self._typed(key, int)

    def decimal(self, key: str) -> Decimal:
        value = self.raw(key).value
        _require(decimal_text(value), key, "POLICY_TYPE_MISMATCH")
        return Decimal(value)

    def str(self, key: str) -> str:
        return self._typed(key, str)

    def bool(self, key: str) -> bool:
        return self._typed(key, bool)

    def seq(self, key: str) -> tuple:
        return self._typed(key, tuple)

    def map(self, key: str) -> Mapping[str, Any]:
        return self._typed(key, MappingProxyType)

    def with_overrides(self, overrides: Mapping[str, Any]) -> Policy:
        _require(isinstance(overrides, Mapping), "overrides")
        changes = dict(overrides)
        if not changes:
            return self
        for key, value in changes.items():
            _require(key in TOGGLEABLE_KEYS and key in self.values, key, "POLICY_NOT_TOGGLEABLE")
            _require(text(value), key)

        # Work on a private copy of this exact revision, even if the original
        # files have been replaced. Re-run all checks before issuing a new id.
        merged = strict_loads(canonical_bytes(self.content_document))
        merged["revision"] += 1
        for key, value in changes.items():
            merged["values"][key]["value"] = value
        return _build_policy(merged)

    def live_gaps(self) -> list[ReadinessGapSpec]:
        return [_gap(decision) for decision in self.open_decisions]


@dataclass(frozen=True, slots=True)
class PolicySet:
    planning: Policy
    grading: Policy
    gridiron: Policy

    def live_gaps(self) -> list[ReadinessGapSpec]:
        """SO-07. DEC-31 has one gap with grading then Gridiron detail."""
        by_code: dict[str, ReadinessGapSpec] = {}
        for bundle in (self.planning, self.grading, self.gridiron):
            for gap in bundle.live_gaps():
                if prior := by_code.get(gap.code):
                    _require(prior.effect == gap.effect, f"conflicting effects for {gap.code}")
                    gap = replace(gap, detail=f"{prior.detail}\n{gap.detail}")
                by_code[gap.code] = gap
        return list(by_code.values())


def _instant(value: Any, name: str) -> datetime:
    _require(
        text(value)
        and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
            r"(?:\.[0-9]+)?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
            value,
        )
        is not None,
        name,
    )
    try:
        return datetime.fromisoformat(value.upper())
    except ValueError:
        raise PolicyError("POLICY_INVALID", name) from None


def _read_document(directory: Path, filename: str, key: str, *, part: bool) -> dict[str, Any]:
    # An include is a single local filename, never a path or further include tree.
    _require(
        text(filename) and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*\.json", filename)), "includes"
    )
    path = directory / filename
    try:
        _require(not path.is_symlink() and path.is_file(), f"unavailable {filename}")
        doc = strict_loads(path.read_bytes())
    except (OSError, ValueError, RecursionError):
        raise PolicyError("POLICY_INVALID", f"cannot read {filename} as strict JSON") from None
    _require(isinstance(doc, dict), filename)
    if part:
        required = _HEADER | {"part"}
        optional = set()
        _require(doc.get("part") == path.stem, "part")
    else:
        required = _HEADER | {"open_decisions"}
        # The grading and Gridiron roots omit the legend. Gridiron has no
        # decided_decisions member. Never synthesize headers for hashing.
        optional = set()
        if key == "rebuild-v1":
            required.add("authority_legend")
        else:
            optional.add("authority_legend")
        if key == "gridiron-v1":
            optional.add("decided_decisions")
        else:
            required.add("decided_decisions")
    _require(required <= doc.keys() <= (required | optional), f"{filename} fields")
    _require(doc["type"] == "PolicyFile" and doc["schema_version"] == 2, "PolicyFile version")
    _require(doc["policy_key"] == key and doc["purpose"] == _PURPOSES[key], "bundle identity")
    _require(type(doc["revision"]) is int and doc["revision"] >= 1, "revision")
    _require(doc["mode"] in ("fixture", "live"), "mode")
    _require(text(doc["scope"]) and (doc["mode"] == "live" or doc["scope"] == "DEMO"), "scope")
    start = _instant(doc["effective_from_utc"], "effective_from_utc")
    if (end := doc["effective_to_utc"]) is not None:
        _require(_instant(end, "effective_to_utc") > start, "effective_to_utc")
    _require(isinstance(doc["note"], str), "note")
    _require(isinstance(doc["values"], dict), "values")
    includes = doc["includes"]
    _require(isinstance(includes, list) and all(map(text, includes)), "includes")
    _require(len(set(includes)) == len(includes) and not (part and includes), "includes")
    if "authority_legend" in doc:
        legend = doc["authority_legend"]
        _require(
            isinstance(legend, dict)
            and legend.keys() == AUTHORITIES
            and all(map(text, legend.values())),
            "authority_legend",
        )
    return doc


def _validate_values(key: str, rows: dict[str, Any]) -> None:
    schema = SCHEMA[key]
    if unknown := rows.keys() - schema.keys():
        raise PolicyError("POLICY_UNKNOWN_KEY", min(unknown))
    if missing := schema.keys() - rows.keys():
        raise PolicyError("POLICY_INCOMPLETE", ", ".join(sorted(missing)))
    for name, row in rows.items():
        _require(isinstance(row, dict) and row.keys() == {"value", "unit", "authority", "ref"}, name)
        _require(text(row["authority"]) and row["authority"] in AUTHORITIES, f"{name}.authority")
        _require(text(row["ref"]), f"{name}.ref")
        unit, check = schema[name]
        _require(row["unit"] == unit, f"{name}.unit")
        code = "SCOPE_LINE_CAP_FORBIDDEN" if name == "scope.fixed_line_cap" else "POLICY_INVALID"
        if name == "qa.inspector_cert_groups":
            _require(row["value"] is not None, name, "QA_BUNDLE_EMPTY")
        _require(check(row["value"]), f"{name}.value", code)


def _validate_planning(values: Mapping[str, PolicyValue]) -> None:
    """Enforce rule-fixed choices at load, before a consumer can use them."""
    for name, required in {"scope.default_basis": "ALL_WIP", "scope.all_wip": True}.items():
        _require(values[name].value == required, name, "SCOPE_LINE_CAP_FORBIDDEN")

    fixed = {
        "activation.minimum_one_exception": False,
        "economics.monetary_tolerance_cents": 0,
        "economics.cod_decay_table": "ROUND_EXP_MINUS_I_OVER_4_MILLIONTHS_I_0_TO_58",
        "workforce.assignment_overrides_inference": True,
        "workforce.inference_tie_break": "TEAM_NAME_ASCENDING",
        "qualifications.full_bundle_every_member": True,
        "qualifications.group_by_critical_process": False,
        "support.virtual_cert_union": True,
        "parts.timestamp_floor": "CEIL_MINUTE",
        "parts.date_only_floor": "END_OF_LOCAL_DATE",
        "parts.executable_requires_confirmed_receipt": True,
        "qa.ip_allocation": "SOURCED_HOLD_ALLOCATIONS",
        "qa.unknown_hold_location": "BLOCK",
    }
    for name, required in fixed.items():
        _require(values[name].value == required, name, "POLICY_VALUE_FORBIDDEN")
    for name in (
        "qa.total_ip_minutes",
        "qa.final_minutes",
        "qa.other_buyoff_minutes",
        "duration.max_segment_minutes",
    ):
        _require(values[name].value > 0, name, "POLICY_VALUE_FORBIDDEN")
    groups = values["qa.inspector_cert_groups"].value
    _require(bool(groups) and all(groups), "qa.inspector_cert_groups", "QA_BUNDLE_EMPTY")
    for name, choices in {
        "qa.crew_during_ip": ("WAIT", "RELEASE"),
        "rework.started_root_hold": ("CONTINUATION", "CLOSURE"),
    }.items():
        _require(values[name].value in choices, name, "POLICY_VALUE_FORBIDDEN")

    # P09-07. The allowed statistics are constrained by the SQL CHECK and
    # the selected value must also be present in this revision's list.
    available = values["duration.available_statistics"].value
    _require(
        set(available) == {"P50", "P55", "MEAN", "P75", "P90"}
        and len(available) == len(set(available)),
        "duration.available_statistics",
        "POLICY_VALUE_FORBIDDEN",
    )
    _require(
        values["duration.default_statistic"].value in available,
        "duration.default_statistic",
        "POLICY_VALUE_FORBIDDEN",
    )
    validate_objective_order(values["objective.order"].value)


def validate_objective_order(order) -> None:
    # R-09. A lower backlog count must never bypass the unknown-set veto.
    _require(
        len(order) == 6
        and tuple(order[:3]) == ("FEASIBILITY", "COMMITMENT_DEFENSE", "CONTROLLABLE_COST")
        and all(isinstance(k, str) for k in order)
        and set(order[3:]) == {"NVA_MINUTES", "OT_AND_CHURN", "SCARCITY_AFFINITY_GATE"},
        "objective.order",
        "OBJECTIVE_ORDER_INVALID",
    )


def _validate_decisions(doc: Mapping[str, Any]) -> None:
    opened = doc["open_decisions"]
    decided = doc.get("decided_decisions", [])
    _require(isinstance(opened, list) and isinstance(decided, list), "decision lists")
    ids: set[str] = set()
    for entry in (*opened, *decided):
        _require(isinstance(entry, dict) and text(entry.get("id")), "decision id")
        code = entry["id"]
        _require(bool(re.fullmatch(r"(?:D|OD|DEC)-[0-9]+", code)) and code not in ids, "decision id")
        ids.add(code)

    values = doc["values"]
    expected = {name for name, row in values.items() if row["authority"] == "open_decision"}
    # P01-01. The Gridiron switch is a fixture default until the owner
    # decides OD-20. Keep its real label in both documents.
    switch = "gridiron.enabled"
    if switch in values and values[switch]["authority"] == "fixture_default":
        expected.add(switch)
    covered: set[str] = set()
    for entry in opened:
        code = entry["id"]
        _require(entry.keys() == {"id", "topic", "keys", "fixture_choice", "live_effect"}, code)
        _require(text(entry["topic"]) and text(entry["live_effect"]), code)
        keys = entry["keys"]
        _require(isinstance(keys, list) and bool(keys) and all(map(text, keys)), f"{code}.keys")
        for name in keys:
            _require(name in expected and name not in covered, f"{code}.keys: {name}")
            if name == switch:
                _require(code == "OD-20" and values[name]["authority"] == "fixture_default", code)
            covered.add(name)
    _require(covered == expected, "unlisted open decision key")

    for entry in decided:
        code = entry["id"]
        _require(entry.keys() == {"id", "decision", "decided_by", "decided_on", "policy_key"}, code)
        _require(all(map(text, entry.values())) and entry["policy_key"] in values, code)
        try:
            day = date.fromisoformat(entry["decided_on"])
        except ValueError:
            raise PolicyError("POLICY_INVALID", f"{code}.decided_on") from None
        _require(day.isoformat() == entry["decided_on"], f"{code}.decided_on")


def _build_policy(merged: dict[str, Any]) -> Policy:
    _validate_values(merged["policy_key"], merged["values"])
    _validate_decisions(merged)
    try:
        doc = _freeze(merged)
        semantic, content = policy_hashes(doc)
    except (ValueError, RecursionError):
        raise PolicyError("POLICY_INVALID", "invalid canonical document") from None

    values = MappingProxyType({name: PolicyValue(**row) for name, row in doc["values"].items()})
    if doc["purpose"] == "ALL":
        _validate_planning(values)
    elif doc["purpose"] == "GRADING":
        _require(
            values["criticality.weights_scores"].value is False,
            "criticality.weights_scores",
            "POLICY_VALUE_FORBIDDEN",
        )
    policy = Policy(
        policy_key=doc["policy_key"],
        revision=doc["revision"],
        scope=doc["scope"],
        mode=doc["mode"],
        purpose=doc["purpose"],
        values=values,
        open_decisions=tuple(OpenDecision(**row) for row in doc["open_decisions"]),
        decided_decisions=tuple(DecidedDecision(**row) for row in doc.get("decided_decisions", ())),
        semantic_sha=semantic,
        content_sha=content,
        content_document=doc,
    )
    policy.live_gaps()  # Validate effect classes before exposing the bundle.
    return policy


def load_policy(app_root: Path, policy_id: str) -> Policy:
    """Resolve a bundle name (e.g. rebuild-v1), not a stored POL-… revision id."""
    _require(text(policy_id) and policy_id in _PURPOSES, "unknown policy bundle")
    directory = Path(app_root) / "fixtures" / "policies"
    _require(not directory.is_symlink() and not directory.parent.is_symlink(), "policy directory")
    root = _read_document(directory, policy_id + ".json", policy_id, part=False)
    parts = []
    for filename in root["includes"]:
        part = _read_document(directory, filename, policy_id, part=True)
        _require(part["mode"] == root["mode"] and part["scope"] == root["scope"], "part scope or mode")
        rows = part.pop("values")
        if overlap := rows.keys() & root["values"].keys():
            raise PolicyError("POLICY_INVALID", f"duplicate key {min(overlap)}")
        root["values"].update(rows)
        parts.append(part)
    return _build_policy({**root, "parts": parts})


def load_policy_set(settings: Settings) -> PolicySet:
    """Validate each configured bundle in its own role before using the set."""
    policies = PolicySet(
        load_policy(settings.app_root, settings.policy_id),
        load_policy(settings.app_root, settings.grading_policy_id),
        load_policy(settings.app_root, settings.gridiron_policy_id),
    )
    for policy, purpose in (
        (policies.planning, "ALL"),
        (policies.grading, "GRADING"),
        (policies.gridiron, "GRIDIRON"),
    ):
        _require(policy.purpose == purpose, f"expected {purpose} policy")
        _require(policy.mode == settings.mode, policy.policy_key, "POLICY_MODE_MISMATCH")
        if settings.mode == "live":
            for name, row in policy.values.items():
                _require(
                    row.authority not in {"fixture_default", "demo_default"},
                    name,
                    "POLICY_MODE_MISMATCH",
                )
    policies.live_gaps()
    return policies
