"""Stage 06 admission checks on the captured evidence, never on live source tables."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction

from focus.data import pnet_generation
from focus.data.datasets import REGISTRY, CaptureResult, DatasetSpec, planning_datasets
from focus.data.readiness import dataset_effect
from focus.data.source_store import ReadinessGap
from focus.data.source_values import SourceValueError, canonical_value
from focus.data.sourcetime import (
    ConversionCounter,
    SourceTimeError,
    SourceTimezonePolicyInvalid,
    TimezonePolicy,
    parse_datetime,
    utc_column,
)
from focus.policy import Policy
from focus.timebase import as_utc

type Captures = Mapping[str, CaptureResult]
type Stage = Mapping[str, object]

_HOUR = timedelta(hours=1)
_MINUTE = timedelta(minutes=1)
_ALL_PLANS = {"master_task_list", "cday_op_plan", "cs_windows"}
_READBACK = (
    "DATASET_READBACK_MISSING",
    "DATASET_READBACK_INVALID",
    "DATASET_FOREIGN_RUN",
    "DATASET_HASH_MISMATCH",
)


@dataclass(frozen=True, slots=True)
class Freshness:
    max_clock_utc: datetime | None
    hours: Decimal | None
    gap: ReadinessGap | None


@dataclass(frozen=True, slots=True)
class Rejection:
    code: str
    detail: str


def _hundredths(delta: timedelta, unit: timedelta) -> Decimal:
    """Round only for storage, half-even, independent of the decimal context."""
    scaled = round(Fraction(delta // timedelta.resolution, unit // timedelta.resolution) * 100)
    whole, part = divmod(abs(scaled), 100)
    return Decimal(f"{'-' if scaled < 0 else ''}{whole}.{part:02d}")


def _clock_policy(capture: CaptureResult, tz: TimezonePolicy) -> TimezonePolicy:
    """The settings map outranks a per-file zone, then the scenario default."""
    return _zone_policy(capture.receipt, tz)


def _zone_policy(receipt, tz):
    name = receipt.get("source_timezone")
    if name is None:
        return tz
    local = TimezonePolicy.from_settings(None, tz.site_zone.key, name)
    return replace(tz, fixture_zone=local.fixture_zone)


def source_zone(capture: CaptureResult, tz: TimezonePolicy) -> str | None:
    """The dataset's effective wall-clock zone for its persisted source record."""
    zone = _clock_policy(capture, tz).zone_for(capture.dataset)
    return zone.key if zone is not None else None


def row_clock(spec: DatasetSpec, capture: CaptureResult, tz: TimezonePolicy) -> datetime | None:
    """Newest readable source clock, or a landing producer's certified watermark."""
    if capture.status != "ROWS" or not capture.rows:
        return None
    clock = _RowClock(spec, capture.receipt, tz)
    if not clock.watermark and spec.row_clock_column:
        for row in capture.rows:
            clock.add(row)
    return clock.latest


class _RowClock:
    """A landing watermark and a source row maximum are different evidence."""

    def __init__(self, spec, receipt, tz):
        self.spec = spec
        self.latest = None
        self.watermark = spec.layer in ("LANDING", "FEED")
        if self.watermark:
            try:
                self.latest = tz.instant(
                    spec.name, "CoveredThroughUtc", receipt.get("covered_through_utc")
                )
            except SourceTimeError:
                pass
        elif spec.row_clock_column:
            self.tz = _zone_policy(receipt, tz)

    def add(self, row):
        column = self.spec.row_clock_column
        if self.watermark or not column or (value := row.get(column)) is None:
            return
        try:
            instant = self.tz.instant(self.spec.name, column, value)
        except SourceTimeError:
            return
        if self.latest is None or instant > self.latest:
            self.latest = instant


def pnet_max_age_hours(policy: Policy):
    """Apply the same source-age rule to the exchange and its staged readback."""
    return policy.map("admission.max_source_age_hours").get("pnet_dag")


def dataset_freshness(
    spec: DatasetSpec, capture: CaptureResult, cutoff: datetime, policy: Policy, tz: TimezonePolicy
) -> Freshness:
    """Freshness applies only to nonempty datasets with a configured age limit."""
    return _freshness(
        spec,
        cutoff,
        policy,
        row_clock(spec, capture, tz),
        capture.status == "ROWS" and bool(capture.rows),
    )


def _freshness(spec, cutoff, policy, newest, has_rows):
    cut = as_utc(cutoff)
    limits = policy.map("admission.max_source_age_hours")
    checked = has_rows and spec.name in limits
    if newest is None:
        gap = None
        if checked:
            gap = ReadinessGap(
                "SOURCE_CLOCK_UNKNOWN",
                "DATASET",
                dataset_effect(spec.name, policy),
                "No readable source clock or producer coverage watermark",
                spec.name,
            )
        return Freshness(None, None, gap)
    age = cut - newest
    hours = _hundredths(age, _HOUR)
    gap = None
    if checked and age > timedelta(hours=limits[spec.name]):
        gap = ReadinessGap(
            "SOURCE_STALE",
            "DATASET",
            dataset_effect(spec.name, policy),
            f"age_hours={hours} limit_hours={limits[spec.name]} newest={newest.isoformat()}",
            spec.name,
        )
    return Freshness(newest, hours, gap)


def _capture_span(captures: Captures) -> timedelta:
    stamps = [
        as_utc(c.captured_at_utc)
        for c in captures.values()
        if c.status != "FAILED" and c.captured_at_utc is not None
    ]
    return max(stamps) - min(stamps) if stamps else timedelta()


def capture_skew_minutes(captures: Captures) -> Decimal:
    return _hundredths(_capture_span(captures), _MINUTE)


def skew_gap(captures: Captures, policy: Policy) -> list[ReadinessGap]:
    from focus.data.acquisition import admission_limits

    span = _capture_span(captures)
    limit, _ = admission_limits(policy)
    maximum = timedelta(minutes=limit)
    if span <= maximum:
        return []
    # Keep the measured span for audit. Resolve the effect against the
    # remaining feeds only if attendance is the sole possible outlier.
    detail = f"skew_minutes={_hundredths(span, _MINUTE)} limit_minutes={limit}"
    effect = "BLOCKS_EXECUTABLE"
    if "attendance_shift" in captures and dataset_effect("attendance_shift", policy) == "INFO":
        others = {key: item for key, item in captures.items() if key != "attendance_shift"}
        if _capture_span(others) <= maximum:
            effect = "INFO"
            detail += " outlier=attendance_shift"
    return [ReadinessGap("CAPTURE_SKEW", "RUN", effect, detail)]


def _missing_zone(spec: DatasetSpec, capture: CaptureResult, tz: TimezonePolicy) -> str | None:
    if capture.status != "ROWS" or _clock_policy(capture, tz).zone_for(spec.name) is not None:
        return None
    for column, kind in spec.types.items():
        # 09 §§4.8, 5.3. Workforce reads LOCAL_TIME_ZONE (NULL means site)
        # for these two fields only. Leave ignores the wall times entirely.
        if spec.name == "availability_exceptions" and column in ("START_LOCAL", "END_LOCAL"):
            continue
        if utc_column(column) or not kind.startswith("datetime") or kind.startswith("datetimeoffset"):
            continue
        for row in capture.rows:
            value = row.get(column)
            if value is None:
                continue
            try:
                if parse_datetime(value).utcoffset() is None:
                    return column
            except SourceTimeError:
                continue
    return None


def freshness_gaps(
    captures: Captures, cutoff: datetime, policy: Policy, tz: TimezonePolicy
) -> list[ReadinessGap]:
    # Rechecking the stored clocks must not double-count DST resolutions.
    check = replace(tz, counter=ConversionCounter())
    gaps = []
    for spec in planning_datasets():
        capture = captures.get(spec.name)
        if capture is None:
            continue
        column = _missing_zone(spec, capture, check)
        if column:
            effect = (
                "BLOCKS_ALL_PLANS" if spec.name in _ALL_PLANS else dataset_effect(spec.name, policy)
            )
            gaps.append(
                ReadinessGap(
                    "SOURCE_TIMEZONE_POLICY_MISSING",
                    "DATASET",
                    effect,
                    f"{column} requires a source timezone",
                    spec.name,
                )
            )
        freshness = dataset_freshness(spec, capture, cutoff, policy, check)
        if freshness.gap:
            gaps.append(freshness.gap)
    return gaps


def stage_entries(stage: Stage | None) -> dict[str, Mapping]:
    """Index §5.1 entries without silently choosing among duplicate declarations."""
    if stage is None:
        return {}
    entries = stage.get("datasets") if isinstance(stage, Mapping) else None
    if not isinstance(entries, (list, tuple)):
        raise TypeError("STAGE_RECEIPT_MISSING")
    result = {}
    for entry in entries:
        name = entry.get("dataset") if isinstance(entry, Mapping) else None
        if type(name) is not str or not name or name in result:
            raise ValueError("STAGE_RECEIPT_MISSING")
        result[name] = entry
    return result


def stage_rejection(
    cutoff: datetime, policy: Policy, stage: Stage | None = None, mode: str = "fixture"
) -> Rejection | None:
    """Reject unreadable or inconsistent staging evidence before source capture."""
    from focus.data.acquisition import admission_limits

    if stage is None:
        _, needs_receipt = admission_limits(policy)
        if mode.upper() == "LIVE" and needs_receipt:
            return Rejection("STAGE_RECEIPT_MISSING", "No stage receipt")
        return None
    cut = as_utc(cutoff)
    try:
        entries = stage_entries(stage)
        staged = as_utc(parse_datetime(stage.get("extraction_instant_utc")))
        if staged != cut:
            return Rejection("CUTOFF_MISMATCH", "stage extraction instant differs from cutoff")
        for name, entry in entries.items():
            if as_utc(parse_datetime(entry.get("extraction_instant_utc"))) != cut:
                return Rejection("CUTOFF_MISMATCH", f"{name}: extraction instant differs from cutoff")
    except (TypeError, ValueError, OverflowError):
        return Rejection("STAGE_RECEIPT_MISSING", "Unreadable stage receipt")
    return None


def _failure(capture: CaptureResult, code: str) -> Rejection:
    detail = ": ".join(v for v in (capture.dataset, capture.error_code, capture.error_detail) if v)
    return Rejection(code, detail)


def _invalid_key(spec: DatasetSpec, capture: CaptureResult) -> Rejection | None:
    if capture.error_code == "SOURCE_VALUE_INVALID":
        return _failure(capture, "SOURCE_VALUE_INVALID")
    for issue in capture.errors:
        if issue["column"] in spec.key_columns:
            return Rejection(
                "SOURCE_VALUE_INVALID", f"{spec.name}: {issue['ordinal']}: {issue['column']}"
            )
    for ordinal, row in enumerate(capture.rows):
        for key in spec.key_columns:
            try:
                canonical_value(spec.types[key], row.get(key), False, column=key)
            except SourceValueError:
                return Rejection("SOURCE_VALUE_INVALID", f"{spec.name}: {ordinal}: {key}")
    return None


def _generation_rejection(captures: Captures, stage: Stage, mode: str) -> Rejection | None:
    entries = stage_entries(stage)
    for name in ("cs_windows", "cday_op_plan"):
        if name not in entries and mode.upper() != "LIVE":
            continue
        declared = entries.get(name, {}).get("active_loads")
        for row in captures[name].rows:
            line = row["LINE_NUMBER"]
            expected = declared.get(str(line)) if isinstance(declared, Mapping) else None
            if type(expected) is not int or expected != row["LOAD_ID"]:
                return Rejection(
                    "CS_GENERATION_MISMATCH", f"{name}: line {line} does not match staged LOAD_ID"
                )
    return None


def _pnet_rejection(captures, stage, scope, cutoff, policy, tz) -> Rejection | None:
    entries = stage_entries(stage)
    entry = entries.get("pnet_dag", {})
    invalid = Rejection(
        "PNET_GENERATION_MISMATCH", "pnet_dag: unconfirmed or inconsistent staged generation"
    )
    if "pnet_generation" in stage or any(
        "pnet_generation" in e for name, e in entries.items() if name != "pnet_dag"
    ):
        return invalid
    if "pnet_generation" not in entry:
        return None
    captured = captures["pnet_dag"]
    if (
        entry.get("status") != "PUBLISHED"
        or type(entry.get("rows")) is not int
        or entry["rows"] <= 0
        or entry["rows"] != len(captured.rows)
        or captured.errors
        or captured.status != "ROWS"
    ):
        return invalid
    # Independent clock check must not double-count DST resolutions.
    latest = row_clock(REGISTRY["pnet_dag"], captured, replace(tz, counter=ConversionCounter()))
    if not pnet_generation.matches(
        entry["pnet_generation"],
        scope=scope,
        source_timezone=source_zone(captured, tz),
        content_sha=captured.content_sha,
        latest=latest,
        cutoff=as_utc(cutoff),
        max_hours=pnet_max_age_hours(policy),
    ):
        return invalid
    return None


def run_rejection(
    captures: Captures,
    cutoff: datetime,
    policy: Policy,
    tz: TimezonePolicy,
    stage: Stage | None = None,
    mode: str = "fixture",
    *,
    scope: str | None = None,
) -> Rejection | None:
    """First pre-admission failure, in §6.3 order. Reconciliation follows admission.

    The acquisition layer verifies stored bytes and lineage before this check.
    A readback error is an integrity failure even for optional source data.
    """
    specs = planning_datasets()
    present = [(s, captures[s.name]) for s in specs if s.name in captures]
    required = [(s, c) for s, c in present if s.required]
    for spec, capture in present:
        if capture.error_code == "SOURCE_TIMEZONE_POLICY_INVALID":
            return _failure(capture, "SOURCE_TIMEZONE_POLICY_INVALID")
        try:
            _clock_policy(capture, tz)
        except SourceTimezonePolicyInvalid:
            return Rejection("SOURCE_TIMEZONE_POLICY_INVALID", spec.name)
    if invalid := stage_rejection(cutoff, policy, stage, mode):
        return invalid
    for _, capture in present:
        if capture.error_code == "CAPTURE_RESUME_MISMATCH":
            return _failure(capture, "CAPTURE_RESUME_MISMATCH")
    for _, capture in required:
        if capture.status == "FAILED" and capture.error_code not in (
            *_READBACK,
            "SOURCE_VALUE_INVALID",
        ):
            return _failure(capture, "MANDATORY_DATASET_FAILED")
    for spec, capture in required:
        if capture.status == "EMPTY_UNCERTIFIED":
            return Rejection("MANDATORY_DATASET_EMPTY", spec.name)
    master = captures.get("master_task_list")
    if (
        master is None
        or (not master.captured and master.error_code not in (*_READBACK, "SOURCE_VALUE_INVALID"))
        or (master.status == "ROWS" and not master.rows)
    ):
        return Rejection("CENSUS_UNAVAILABLE", "master_task_list")
    for spec in specs:
        if spec.name not in captures:
            return Rejection("DATASET_READBACK_MISSING", spec.name)
        capture = captures[spec.name]
        if capture.dataset != spec.name:
            return Rejection("DATASET_READBACK_INVALID", spec.name)
        if capture.error_code in _READBACK:
            return _failure(capture, capture.error_code)
    for spec, capture in required:
        if invalid := _invalid_key(spec, capture):
            return invalid
    if stage is not None:
        if invalid := _generation_rejection(captures, stage, mode):
            return invalid
        if invalid := _pnet_rejection(captures, stage, scope, cutoff, policy, tz):
            return invalid
    for spec, capture in required:
        if not capture.captured:
            return Rejection("MANDATORY_DATASET_NOT_CAPTURED", spec.name)
    return None
