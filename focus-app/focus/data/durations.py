"""Resolve simultaneous crew, elapsed scheduling time and standard person effort."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from fractions import Fraction
from math import ceil
from types import MappingProxyType

from focus.codec import content_sha256
from focus.contracts.runs import DurationEstimate, EvidenceRef, Unavailable
from focus.data.datasets import CaptureResult
from focus.data.duration_gauge import (
    Comparable,
    DurationStatistic,
    Episode,
    ExcludedEpisode,
    GroupKey,
    admit_episodes,
    compute_statistics,
    statistic_for,
)
from focus.data.freshness import source_zone
from focus.data.readiness import Gap
from focus.data.scope import Census, CensusJob, StatusClass
from focus.data.snapshot_builder import AdmissionContext, StepResult
from focus.data.sourcetime import SourceTimeError, TimezonePolicy
from focus.data.workforce import Note
from focus.ids import digest_id
from focus.policy import Policy, PolicyError


def standard_effort_basis(policy: Policy) -> str:
    return policy.str("duration.standard_effort_basis")


def default_statistic(policy: Policy) -> str:
    return policy.str("duration.default_statistic")


def stale_after_days(policy: Policy) -> int:
    return policy.int("duration.stale_after_days")


def rework_classes(policy: Policy) -> tuple[str, ...]:
    return policy.seq("duration.rework_classes")


def group_fallback(policy: Policy) -> tuple[str, ...]:
    return policy.seq("duration.group_fallback")


def elapsed_episode_source(policy: Policy) -> str:
    return policy.str("duration.elapsed_episode_source")


def duration_tick(policy: Policy) -> str:
    return policy.str("duration.tick")


Key = tuple[int, str]


@dataclass(frozen=True, slots=True)
class FlowStandard:
    line: int
    job_number: str
    critical_flow_minutes: int | None
    total_mechanics: int | None
    primary_mechanic_count: int | None
    primary_mechanic_duration: int | None
    assist_count: int | None
    assist_labor_minutes: int | None
    total_labor_minutes: int | None
    duration_source: str | None
    load_timestamp: str
    evidence: EvidenceRef


@dataclass(frozen=True, slots=True)
class WorkProgress:
    performed_elapsed_minutes: int | None
    remaining_elapsed_minutes: int | None
    as_of_utc: datetime
    evidence: EvidenceRef


@dataclass(frozen=True, slots=True)
class Classification:
    rework_class: str | None
    evidence: EvidenceRef


@dataclass(frozen=True, slots=True)
class SnapshotInputs:
    """Indexes constructed once per cut and shared by every aircraft."""

    flow: Mapping[Key, FlowStandard]
    flow_conflicts: Mapping[Key, str] = field(default_factory=dict)
    progress: Mapping[Key, WorkProgress] = field(default_factory=dict)
    classifications: Mapping[Key, Classification] = field(default_factory=dict)
    statistics: Mapping[GroupKey, DurationStatistic] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class DurationFacts:
    estimates: Mapping[str, DurationEstimate | Unavailable]
    statistics: tuple[DurationStatistic, ...]
    episodes: tuple[Episode | ExcludedEpisode, ...]
    flow_conflicts: Mapping[Key, str]
    flow: Mapping[Key, FlowStandard]
    progress: Mapping[Key, WorkProgress]
    notes: tuple[Note, ...]


def _evidence(capture, run_id, zone):
    dataset_id = digest_id("DS", (run_id, capture.dataset))

    def ref(ordinal, clock=None):
        return EvidenceRef(
            dataset_id,
            ordinal,
            None,
            capture.query_sha,
            capture.schema_sha,
            capture.content_sha,
            clock,
            zone,
            run_id,
        )

    return ref


_FIELDS = (
    "critical_flow_minutes",
    "total_mechanics",
    "primary_mechanic_count",
    "primary_mechanic_duration",
    "assist_count",
    "assist_labor_minutes",
    "total_labor_minutes",
    "duration_source",
)


def _number(value):
    return value if type(value) is int else None


def _flow_rows(capture, run_id, tz):
    if capture.status != "ROWS":
        return
    zone = source_zone(capture, tz) if tz else capture.receipt.get("source_timezone")
    reader = TimezonePolicy.from_settings(None, "UTC", zone)
    ref = _evidence(capture, run_id, zone)
    for ordinal, row in enumerate(capture.rows):
        load = row.get("LOAD_TIMESTAMP")
        try:
            clock = reader.instant(capture.dataset, "LOAD_TIMESTAMP", load)
        except SourceTimeError:
            # The independent dataset readiness check owns unconvertible clocks.
            clock = None
        source = row.get("DURATION_SOURCE")
        yield FlowStandard(
            row["LINE_NUMBER"],
            row["JOB_NUMBER"],
            *(_number(row.get(name.upper())) for name in _FIELDS[:-1]),
            source if type(source) is str else None,
            load.isoformat() if isinstance(load, datetime) else str(load or ""),
            ref(ordinal, clock),
        )


def _newer(current: FlowStandard, previous: FlowStandard) -> bool:
    left, right = current.evidence.source_clock, previous.evidence.source_clock
    if left is not None or right is not None:
        return right is None or (left is not None and left > right)
    # Even without a source timezone, naive wall clocks in one feed are comparable.
    return current.load_timestamp > previous.load_timestamp


def flow_index(
    rows, *, run_id: str | None = None, tz: TimezonePolicy | None = None
) -> tuple[dict[Key, FlowStandard], dict[Key, str]]:
    """Collapse only exact repeated standards, including comparison-only fields."""
    if isinstance(rows, CaptureResult):
        if run_id is None:
            raise ValueError("MISSING_SOURCE_RUN_ID")
        rows = _flow_rows(rows, run_id, tz)
    result = {}
    differences = {}
    for row in rows:
        key = (row.line, row.job_number)
        old = result.get(key)
        if old is None:
            result[key] = row
            continue
        for name in _FIELDS:
            if getattr(old, name) != getattr(row, name):
                differences.setdefault(key, set()).add(name)
        if _newer(row, old):
            result[key] = row

    conflicts = {}
    for key, names in differences.items():
        del result[key]
        conflicts[key] = (
            f"FLOW_CONFLICT: rows for {key[1]}@{key[0]} disagree on {', '.join(sorted(names))}"
        )
    return result, conflicts


def _classifications(ctx):
    capture = ctx.captures.get("rework_classification")
    if capture is None or capture.status != "ROWS":
        return {}
    result = {}
    ref = _evidence(capture, ctx.run.id, None)
    invalid = {issue["ordinal"] for issue in capture.errors}
    for ordinal, row in enumerate(capture.rows):
        key = row["LINE_NUMBER"], row["CHILD_SOI"]
        cls = row.get("REWORK_CLASS")
        if (
            ordinal in invalid
            or not isinstance(cls, str)
            or (key in result and result[key].rework_class != cls)
        ):
            cls = None
        result[key] = Classification(cls, ref(ordinal))
    return result


def _progress(ctx, notes):
    capture = ctx.captures.get("work_progress")
    if capture is None or capture.status != "ROWS":
        return {}
    result = {}
    ref = _evidence(capture, ctx.run.id, "UTC")
    invalid = {issue["ordinal"] for issue in capture.errors}
    for ordinal, row in enumerate(capture.rows):
        key = row["LINE_NUMBER"], row["SOI"]
        try:
            as_of = ctx.tz.instant("work_progress", "AS_OF_UTC", row.get("AS_OF_UTC"))
        except SourceTimeError:
            continue
        if as_of > ctx.cutoff:
            continue
        job = ctx.census.job_index.get(key)
        if job is None:
            continue
        if ctx.census.status_class[job] != StatusClass.IN_PROGRESS:
            notes.append(
                Note(
                    "work_progress",
                    "WORK_PROGRESS_NOT_IN_WORK",
                    job,
                    "Ignored progress outside IN WORK",
                )
            )
            continue
        old = result.get(key)
        if old and as_of < old.as_of_utc:
            continue
        performed = _number(row.get("PERFORMED_ELAPSED_MINUTES"))
        remaining = _number(row.get("REMAINING_ELAPSED_MINUTES"))
        if ordinal in invalid or (
            old
            and as_of == old.as_of_utc
            and (old.performed_elapsed_minutes, old.remaining_elapsed_minutes) != (performed, remaining)
        ):
            # Conflicting measurements at the same instant cannot establish remaining work.
            performed = remaining = None
        result[key] = WorkProgress(performed, remaining, as_of, ref(ordinal, as_of))
    return result


def resolve(job: CensusJob, policy: Policy, snapshot: SnapshotInputs) -> DurationEstimate | Unavailable:
    """Keep crew independent from the elapsed source, and round elapsed just once."""
    key = job.key.line, job.key.native_id
    flow = snapshot.flow.get(key)
    reasons = []
    if key in snapshot.flow_conflicts:
        reasons.append(snapshot.flow_conflicts[key])
    elif flow is None:
        reasons.append(f"STANDARD_MISSING: no FOCUS_FLOW_BUDGET row for {key[1]}@{key[0]}")
    semantics = policy.str("duration.total_mechanics_semantics")
    if semantics != "SIMULTANEOUS":
        reasons.append(f"FLOW_SEMANTICS_{semantics}")
    crew = flow.total_mechanics if flow else None
    if flow and (crew is None or crew <= 0):
        reasons.append(f"FLOW_CREW_INVALID: TOTAL_MECHANICS={crew} (no default or clamp to 1)")
        crew = None
    # P09-08(a) requires a valid control standard even when it won't supply elapsed.
    critical = flow.critical_flow_minutes if flow else None
    if flow and (critical is None or critical <= 0):
        reasons.append(f"STANDARD_INVALID: CRITICAL_FLOW_MINUTES={critical}")

    classification = snapshot.classifications.get(key)
    cls = classification.rework_class if classification else None
    if (job.is_rework is True or classification is not None) and cls not in rework_classes(policy):
        reasons.append("REWORK_CLASS_UNKNOWN: missing or unsupported rework classification")
        cls = None

    progress = None
    stat = None
    if job.status_class == StatusClass.IN_PROGRESS:
        basis = "REMAINING_ELAPSED"
        progress = snapshot.progress.get(key)
        elapsed = progress.remaining_elapsed_minutes if progress else None
        if elapsed is None:
            reasons.append("REMAINING_UNKNOWN: no usable remaining elapsed minutes")
        elif elapsed <= 0:
            reasons.append(f"REMAINING_NONPOSITIVE: REMAINING_ELAPSED_MINUTES={elapsed}")
    elif cls is not None:
        basis = "ELAPSED_ACTIVE_EPISODES"
        stat = statistic_for(Comparable(cls, job.team, job.model, crew), snapshot.statistics, policy)
        elapsed = stat.selected_minutes if stat else None
        if elapsed is None:
            reasons.append(
                f"DURATION_UNAVAILABLE: no sufficient, current comparable {cls} cohort (no flat default)"
            )
    else:
        basis = "FLOW_CRITICAL_MINUTES"
        elapsed = critical

    effort_basis = standard_effort_basis(policy)
    if effort_basis != "ELAPSED_TIMES_CREW" and (
        effort_basis != "TOTAL_LABOR_MINUTES"
        or flow is None
        or flow.total_labor_minutes is None
        or flow.total_labor_minutes <= 0
    ):
        reasons.append(f"STANDARD_EFFORT_UNAVAILABLE: basis {effort_basis}")
    if reasons:
        return Unavailable(job.job_id, tuple(reasons), crew)
    precise = Fraction(elapsed)
    ticks = ceil(precise)
    effort = ticks * crew if effort_basis == "ELAPSED_TIMES_CREW" else flow.total_labor_minutes
    # A cohort's exact episode inputs are hashed once in the statistic. The statistic
    # id links to those ordinals without repeating thousands of evidence rows per job.
    cohort = (stat.id, stat.source_sha, stat.method_sha) if stat else None
    source_hash = content_sha256(
        (
            job.job_id,
            job.status_class,
            job.is_rework,
            job.team,
            job.model,
            flow,
            classification,
            progress,
            cohort,
            policy.policy_id,
            basis,
            precise,
            effort,
        )
    )
    evidence = tuple(item.evidence for item in (flow, classification, progress) if item)
    return DurationEstimate(
        job.job_id,
        ticks,
        precise,
        crew,
        effort,
        basis,
        stat.selected_statistic if stat else None,
        stat.id if stat else None,
        stat.group_level if stat else None,
        policy.policy_id,
        source_hash,
        evidence,
    )


def resolve_all(
    census: Census, policy: Policy, snapshot: SnapshotInputs
) -> dict[str, DurationEstimate | Unavailable]:
    return {
        ident: resolve(job, policy, snapshot)
        for ident, job in census.by_id.items()
        if ident not in census.verified_complete
    }


class DurationsStep:
    name = "durations"
    order = 9
    requires = ("qualifications",)

    def apply(self, ctx: AdmissionContext) -> StepResult:
        policy = ctx.policy
        if elapsed_episode_source(policy) != "DURATION_EPISODES_FEED":
            raise PolicyError("POLICY_VALUE_FORBIDDEN", "unapproved duration episode source")
        capture = ctx.captures.get("duration_episodes")
        episodes, excluded = admit_episodes(
            capture.rows if capture and capture.status == "ROWS" else (),
            policy,
            ctx.cutoff,
            dataset_id=digest_id("DS", (ctx.run.id, "duration_episodes")),
        )
        stats = compute_statistics(episodes, excluded, policy, ctx.cutoff, policy.policy_id)
        flow, conflicts = flow_index(ctx.captures.get("flow_budget", ()), run_id=ctx.run.id, tz=ctx.tz)
        notes = []
        progress = _progress(ctx, notes)
        inputs = SnapshotInputs(
            flow, conflicts, progress, _classifications(ctx), {s.key: s for s in stats}
        )
        estimates = resolve_all(ctx.census, policy, inputs)
        for ident, result in estimates.items():
            if isinstance(result, Unavailable):
                for reason in result.reasons:
                    ctx.book.add(ident, "BLOCKED", reason)
        facts = DurationFacts(
            MappingProxyType(estimates),
            tuple(stats),
            (*episodes, *excluded),
            MappingProxyType(conflicts),
            MappingProxyType(flow),
            MappingProxyType(progress),
            tuple(notes),
        )
        gaps = tuple(
            Gap(
                note.code,
                "JOB",
                "INFO",
                note.detail,
                dataset=note.dataset,
                line=ctx.census.by_id[note.entity_key].key.line,
                entity_key=note.entity_key,
            )
            for note in notes
        )
        return StepResult({"durations": facts}, gaps)
