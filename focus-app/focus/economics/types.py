"""Exact, immutable economic inputs and outcomes. Monetary values are rational cents."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from typing import Literal

from focus.codec import Record


@dataclass(frozen=True, slots=True)
class AircraftEconomics(Record):
    line: int
    status: Literal["KNOWN", "ZERO", "UNKNOWN", "UNSUPPORTED"]
    authority: Literal["ASSUMED", "ACTUAL", "UNKNOWN", "SCENARIO_ASSUMED"]
    customer_code: str | None
    minor_model: int | None
    selector: Literal["AIRCRAFT_OVERRIDE", "CONTRACT", "CUSTOMER_MODEL"] | None
    term_id: str | None
    term_version: int | None
    contract_key: str | None
    daily_rate_text: str | None
    daily_rate_cents: Fraction | None
    curve: str
    cap_cents: Fraction | None
    accrued_floor_cents: Fraction | None
    cs744_unload: date | None
    due_proxy_date: date | None
    due_minute: int | None
    reasons: tuple[str, ...]
    mapping_revision_id: str | None = None
    scenario_revision_id: str | None = None
    assignment_id: str | None = None
    currency: str | None = None
    original_sale_cents: Fraction | None = None
    rate_source_reference: str | None = None
    rate_table_id: str | None = None
    operator_name: str | None = None
    rate_table_rate_text: str | None = None
    rate_table_sha: str | None = None
    cap_policy: str | None = None
    due_basis: str | None = None
    cutoff_minute: int | None = None
    active_rate_table_id: str | None = None


@dataclass(frozen=True, slots=True)
class Completion(Record):
    line: int
    state: Literal["KNOWN", "CONDITIONAL", "UNKNOWN", "NO_OPEN_WORK"]
    finish_minute: int | None
    last_job: str | None
    first_unplaced: tuple[str, str] | None


@dataclass(frozen=True, slots=True)
class LineCost(Record):
    line: int
    status: Literal["KNOWN", "CONDITIONAL", "UNKNOWN", "UNSUPPORTED"]
    delay_minutes: int | None
    penalty_cents: Fraction | None
    unavoidable_cents: Fraction | None
    controllable_cents: Fraction | None
    reason: str | None
    daily_rate_cents: Fraction | None = None
    due_minute: int | None = None


@dataclass(frozen=True, slots=True)
class CostSummary(Record):
    controllable_known_cents: Fraction
    unavoidable_known_cents: Fraction
    known_lines: frozenset[int]
    conditional_lines: frozenset[int]
    unknown_lines: frozenset[int]
    unknown_by_reason: Mapping[str, int]


@dataclass(frozen=True, slots=True)
class ObjectiveKey(Record):
    fields: tuple[tuple[str, int | Fraction | str], ...]
    unknown: frozenset[int]
    commitment_outcomes: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class WeightRecord(Record):
    line: int
    status: Literal["WEIGHTED", "UNKNOWN", "UNSUPPORTED"]
    raw_rate_cents: Fraction | None
    at_minute: int | None
    marginal_cents: Fraction | None
    normalized: Fraction | None
    basis: str
