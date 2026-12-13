"""Duration evidence, exact census joins and the post-seal parity gate (C08/C09)."""

from collections import defaultdict
from collections.abc import Mapping
from decimal import Decimal
from fractions import Fraction
from types import SimpleNamespace

from focus.codec import canonical_bytes, content_sha256
from focus.contracts.runs import DurationEstimate, Unavailable
from focus.data import projections
from focus.data.duration_gauge import continuous_quantile, display_minutes, group_keys
from focus.data.sql import SqlError
from focus.ids import digest_id, require_id

EPISODES = "focus.SnapshotDurationEpisode"
STATISTICS = "focus.SnapshotDurationStatistic"
_DRIFT = "DURATION_SQL_PARITY_DRIFT"
_KEY_ERROR = "PROJECTION_KEY_MISMATCH"


def _minutes(value):
    return None if value is None else display_minutes(value)


def _episodes(snapshot):
    dataset = digest_id("DS", (snapshot.source_run_id, "duration_episodes"))
    for ep in snapshot.sections["durations"].episodes:
        if ep.dataset_id != dataset or ep.ordinal < 0:
            raise SqlError(_KEY_ERROR)
        yield (
            (ep.ordinal,),
            {
                "EpisodeKey": ep.key,
                "ReworkClass": ep.cls,
                "Team": ep.team,
                "MinorModel": ep.model,
                "Crew": ep.crew,
                "ActiveElapsedMinutesDisplay": _minutes(ep.elapsed),
                "PersonEffortMinutesDisplay": _minutes(ep.person_effort),
                "CycleMinutesDisplay": _minutes(ep.cycle),
                "SourceStatus": ep.status,
                "CompletedAtUtc": ep.completed_at,
                "Admitted": ep.reason is None,
                "ExclusionReason": ep.reason,
                "SourceEvidenceRef": f"{dataset}#{ep.ordinal}",
            },
        )


def _confidence(value):
    thousandths = Fraction(value) * 1000
    if thousandths.denominator != 1 or not 0 < thousandths < 1000:
        raise SqlError("DECIMAL_OUT_OF_RANGE")
    return Decimal((0, Decimal(thousandths.numerator).as_tuple().digits, -3))


def _statistics(snapshot):
    for s in snapshot.sections["durations"].statistics:
        key = (s.group_level, s.cls, s.team, s.model, s.crew)
        if (
            s.policy_id != snapshot.policy_id
            or s.id != digest_id("DUR", (s.policy_id, *key))
            or s.group_key_sha != content_sha256(key)
            or s.raw_count != s.admitted_count + s.excluded_count
            or sum(s.exclusions.values()) != s.excluded_count
        ):
            raise SqlError(_KEY_ERROR)
        yield (
            (s.id,),
            {
                "PolicyId": s.policy_id,
                "GroupLevel": s.group_level,
                "ReworkClass": s.cls,
                "Team": s.team,
                "MinorModel": s.model,
                "Crew": s.crew,
                "GroupKeySha": s.group_key_sha,
                "MeasurementBasis": s.measurement_basis,
                "RawCount": s.raw_count,
                "AdmittedCount": s.admitted_count,
                "ExcludedCount": s.excluded_count,
                "ExclusionsJson": canonical_bytes(s.exclusions).decode(),
                "MeanMinutes": _minutes(s.mean),
                "P50Minutes": _minutes(s.p50),
                "P55Minutes": _minutes(s.p55),
                "P75Minutes": _minutes(s.p75),
                "P90Minutes": _minutes(s.p90),
                "P75LowerMinutes": _minutes(s.p75_lower),
                "P75UpperMinutes": _minutes(s.p75_upper),
                "ConfidenceLevel": _confidence(s.confidence_level),
                "SampleStartUtc": s.sample_start,
                "SampleEndUtc": s.sample_end,
                "Sufficient": s.sufficient,
                "Stale": s.stale,
                "Usable": s.usable,
                "SelectedStatistic": s.selected_statistic,
                "SelectedMinutes": _minutes(s.selected_minutes),
                "ScheduledTicks": s.scheduled_ticks if s.usable else None,
                "SourceSha": s.source_sha,
                "MethodSha": s.method_sha,
            },
        )


def _duration_job_columns_rows(snapshot, ids=None):
    """Return only stage 09 columns. The full job row awaits phases and dispositions."""
    facts = snapshot.sections["durations"]
    census = snapshot.census
    if facts.estimates.keys() != census.by_id.keys() - census.verified_complete:
        raise SqlError(_KEY_ERROR)
    work = defaultdict(int)
    for phase in snapshot.sections.get("phases", ()):
        if phase.kind == "WORK":
            work[phase.job] += phase.standard_person_minutes
    sid = snapshot.id
    for job in census.by_id if ids is None else ids:
        item = census.by_id[job]
        key = item.key.line, item.key.native_id
        flow = facts.flow.get(key)
        progress = facts.progress.get(key)
        # Invalid raw progress stays in the payload and disposition reasons.
        # CK_SnapshotJob_Progress admits only physically usable measurements.
        performed = progress.performed_elapsed_minutes if progress else None
        remaining = progress.remaining_elapsed_minutes if progress else None
        duration = facts.estimates.get(job)
        if job not in census.verified_complete and not isinstance(
            duration, (DurationEstimate, Unavailable)
        ):
            raise SqlError(_KEY_ERROR)
        available = duration if isinstance(duration, DurationEstimate) else None
        crew = duration.crew_size if duration is not None else None
        total = flow.total_mechanics if flow else None
        expected_crew = total if total is not None and total > 0 else None
        if duration is not None and (duration.job_id != job or crew != expected_crew):
            raise SqlError(_KEY_ERROR)
        if available and available.policy_id != snapshot.policy_id:
            raise SqlError(_KEY_ERROR)
        yield (
            (sid, job),
            {
                "PerformedElapsedMinutes": performed
                if performed is not None and performed >= 0
                else None,
                "RemainingElapsedMinutes": remaining
                if remaining is not None and remaining > 0
                else None,
                "CriticalFlowMinutes": flow.critical_flow_minutes if flow else None,
                "TotalMechanics": total,
                "PrimaryMechanicCount": flow.primary_mechanic_count if flow else None,
                "AssistCount": flow.assist_count if flow else None,
                "TotalLaborMinutes": flow.total_labor_minutes if flow else None,
                "CrewDemand": crew,
                "DurationBasis": available.basis if available else None,
                "ScheduledElapsedMinutes": available.elapsed_minutes if available else None,
                # P12-04: a QA carve-out may reduce production effort.
                "StandardPersonMinutes": work.get(job, available.standard_person_minutes)
                if available
                else None,
                "DurationStatisticId": available.statistic_id if available else None,
                "DurationGroupLevel": available.group_level if available else None,
            },
        )


def duration_job_columns(snapshot):
    return dict(_duration_job_columns_rows(snapshot))


duration_job_columns.iter_rows = _duration_job_columns_rows


duration_job_columns.columns = (
    "PerformedElapsedMinutes",
    "RemainingElapsedMinutes",
    "CriticalFlowMinutes",
    "TotalMechanics",
    "PrimaryMechanicCount",
    "AssistCount",
    "TotalLaborMinutes",
    "CrewDemand",
    "DurationBasis",
    "ScheduledElapsedMinutes",
    "StandardPersonMinutes",
    "DurationStatisticId",
    "DurationGroupLevel",
)
duration_job_columns.requires = ("durations",)


def register_duration_projections() -> None:
    for table, records in ((EPISODES, _episodes), (STATISTICS, _statistics)):
        projections.register_complete_projection(table, records, ("durations",))
    table = "focus.SnapshotJob"
    writer = projections._writers()[table]
    if duration_job_columns not in writer.column_providers:
        projections.register_columns(table, duration_job_columns)


def _fixture_parity(rows, snapshot_id):
    """Recompute the five descriptive statistics from persisted 6-dp episode values."""
    groups = defaultdict(list)
    for r in rows[EPISODES]:
        if r["SnapshotId"] != snapshot_id:
            raise SqlError(_DRIFT)
        if r["Admitted"]:
            value = Fraction(r["ActiveElapsedMinutesDisplay"])
            ep = SimpleNamespace(
                cls=r["ReworkClass"], team=r["Team"], model=r["MinorModel"], crew=r["Crew"]
            )
            for key in group_keys(ep):
                groups[key].append(value)
    seen = set()
    for r in rows[STATISTICS]:
        key = (r["GroupLevel"], r["ReworkClass"], r["Team"], r["MinorModel"], r["Crew"])
        values = groups.pop(key, ())
        if r["SnapshotId"] != snapshot_id or key in seen or r["AdmittedCount"] != len(values):
            raise SqlError(_DRIFT)
        seen.add(key)
        if not values:
            continue
        values.sort()
        estimates = {"MeanMinutes": sum(values) / len(values)}
        for pct in (50, 55, 75, 90):
            estimates[f"P{pct}Minutes"] = continuous_quantile(values, Fraction(pct, 100))
        for name, exact in estimates.items():
            if r[name] is None or abs(display_minutes(exact) - Decimal(r[name])) > Decimal("0.000001"):
                raise SqlError(_DRIFT)
    if groups:
        raise SqlError(_DRIFT)


def verify_duration_parity(cur_or_rows, snapshot_id, catalog=None) -> str:
    """P09-01/02. Stop promotion on drift without changing the sealed source run."""
    require_id(snapshot_id, "SNP")
    if isinstance(cur_or_rows, Mapping):
        try:
            _fixture_parity(cur_or_rows, snapshot_id)
        except (ArithmeticError, ValueError, TypeError, KeyError):
            raise SqlError(_DRIFT) from None
    else:
        procedure = (catalog or projections._catalog()).resolve("focus.usp_CheckDurationParity")
        cur_or_rows.execute(f"EXEC {procedure} @SnapshotId=%s", (snapshot_id,))
        if cur_or_rows.fetchone() is not None:
            raise SqlError(_DRIFT)
    return "ok"
