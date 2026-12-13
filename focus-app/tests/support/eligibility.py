"""Stored eligibility rehearsal with test shifts and work slots until stages 10 and 12.

The work slots exercise qualification matching alone. They neither estimate work
duration nor release a job to scheduling. Missing production crew facts stay
missing in the source captures and are identified separately in the test result.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from uuid import uuid4

from focus.calendar import site_timezone
from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes
from focus.config import Settings, load_settings
from focus.contracts.runs import Phase, RoleDemand, SourceRun
from focus.data import projections
from focus.data.capture_journal import persist, read_inputs
from focus.data.datasets import REGISTRY, FixtureDatasetReader
from focus.data.fixture_store import FixtureStore
from focus.data.pools import PoolsStep
from focus.data.repositories import Repositories
from focus.data.snapshot_builder import AdmissionContext, Snapshot, StepResult, admit, build_snapshot
from focus.data.sourcetime import TimezonePolicy
from focus.data.work_projection import census_aircraft, census_jobs
from focus.data.workforce import WorkforceStep
from focus.ids import PhaseKey, digest_id
from focus.policy import load_policy_set
from tests.support.shifts import FixtureShift, fixture_shift, shift_row

CUT = FIXTURE_CLOCK.now()
DAY = CUT.date()
ROOT_JOB = "1305/DEMO-1305-ROOT5"
SHIFTS = tuple(
    fixture_shift(DAY + timedelta(days=offset), n, ot_minutes=0 if n == 3 else 60)
    for offset in range(3)
    for n in (1, 2, 3)
) + (fixture_shift(DAY + timedelta(days=3), 1),)
_INPUTS = (
    "cs_windows",
    "master_task_list",
    "person_team_map",
    "shift_roster",
    "attendance_shift",
    "availability_exceptions",
    "carry_in",
    "ot_authorizations",
    "flow_budget",
    "soi_cert_requirements",
    "requirement_census",
    "requirement_alternatives",
    "mechanic_certs",
    "holding_events",
    "cert_eligibility_matrix",
    "cert_course_map",
    "rework_classification",
)


@dataclass(frozen=True)
class ProjectionCase:
    snapshot: Snapshot
    rows: dict[str, list[dict]]
    manifest: projections.ProjectionManifest
    jobs: tuple[str, ...]
    settings: Settings
    shifts: tuple[FixtureShift, ...]
    stub_crews: tuple[str, ...]


@dataclass(frozen=True)
class CalendarLine:
    max_date: date = SHIFTS[-1].start_date
    status: str = "ADMITTED"


class CalendarFixture:
    name = "calendars_cs"
    order = 10
    requires = ("workforce", "qualifications")

    def apply(self, ctx):
        return StepResult(
            {"shifts": SHIFTS, "calendars": {"calendars": (CalendarLine(),), "shifts": SHIFTS}}
        )


class SlotFixture:
    name = "test_role_slots"
    order = 12
    requires = ("pools",)

    def apply(self, ctx):
        from focus.data.qualifications import bundle_with_count

        flow = {
            (r["LINE_NUMBER"], r["JOB_NUMBER"]): r["TOTAL_MECHANICS"]
            for r in ctx.captures["flow_budget"].rows
        }
        phases = []
        stubs = []
        for key, job in ctx.census.jobs.items():
            if ctx.book.final(job.job_id) == "VERIFIED_COMPLETE":
                continue
            requested = flow.get((key.line, key.native_id))
            # Test-only slot, kept separate from real flow. A blocked job with a
            # zero demand stays blocked. No guessed work minutes are scheduled.
            if requested is None:
                stubs.append(f"{key.line}/{key.native_id}")
                requested = 1
            requirement = ctx.sections["qualifications"].requirements[job.job_id]
            bundle = bundle_with_count(requirement.bundle, requested) if requested else None
            demand = RoleDemand(job.team, "MECHANIC", requested, bundle)
            phase_key = PhaseKey(key, "WORK", 1)
            phases.append(
                Phase(
                    key=phase_key,
                    id=phase_key.transport_id,
                    job=job.job_id,
                    line=key.line,
                    kind="WORK",
                    ordinal=1,
                    sequence_in_job=1,
                    elapsed_minutes=0,
                    standard_person_minutes=0,
                    parent_elapsed_minutes=0,
                    role_demands=(demand,),
                    status="OPEN",
                    actual_start=None,
                    actual_end=None,
                    is_parallel_branch=False,
                    buyoff_kind=None,
                    hold_after_work_minutes=None,
                    hold_evidence=None,
                    retained_crew_from=None,
                    label="Qualification test slot",
                )
            )
        return StepResult({"phases": tuple(phases), "test_stub_crews": tuple(sorted(stubs))})


def _abc(capture):
    # 07 §11.4: a_only, b_only, abc. Also supply a fully certified person
    # outside the demand team. None of their certificates may be pooled.
    if capture.dataset == "mechanic_certs":
        holders = {
            "DEMO-A1-01": "A",
            "DEMO-A1-02": "B",
            "DEMO-A1-07": "ABC",
            "DEMO-B1-02": "ABC",
        }
        return tuple(
            {**capture.rows[0], "BEMS_ID": person, "CERT_CODE": cert}
            for person, codes in holders.items()
            for cert in codes
        )
    if capture.dataset == "holding_events":
        # A scheduled revocation and reinstatement known before the cut
        # split one admitted member's validity in the middle of a shift.
        return tuple(
            {
                **capture.rows[0],
                "BEMS_ID": "DEMO-A1-01",
                "CERT_CODE": "A",
                "EVENT": event,
                "EFFECTIVE_AT_UTC": f"2026-10-26T{hour}:00:00.000000",
                "EVIDENCE_REF": f"ABC-{event}",
                "HOLDING_EVENT_KEY": f"ABC-{event}",
            }
            for event, hour in (("REVOKED", 12), ("REINSTATED", 18))
        )
    if capture.dataset == "soi_cert_requirements":
        alterations = {"DEMO-1301-A1": "A ", "DEMO-1302-B1": "a", "DEMO-1302-B2": "X" * 25}
        exact_a = {**capture.rows[0], "SOI_ID": "DEMO-1301-FGI", "CERT_CODE": "A"}
        return (exact_a,) + tuple(
            {**row, "CERT_CODE": alterations.get(row["SOI_ID"], row["CERT_CODE"])}
            for row in capture.rows
            if not (row["SOI_ID"] == "DEMO-1302-B2" and row["CERT_CODE"] == "B")
        )
    if capture.dataset == "requirement_census":
        return tuple(row for row in capture.rows if row["SOI_ID"] != "DEMO-1301-FGI")
    return capture.rows


def _inputs(repo, run, policy, cfg, tz, variant):
    directory = cfg.app_root / "fixtures/inputs/manufacturing_demo"
    reader = FixtureDatasetReader(clock=FIXTURE_CLOCK)
    for name in _INPUTS:
        # Keep the incomplete flow used in the seven historical test roles.
        source = cfg.app_root / "evidence/08/inputs" if name == "flow_budget" else directory
        capture = reader.capture(REGISTRY[name], source, CUT)
        assert capture.captured, (name, capture.error_code)
        rows = _abc(capture) if variant == "abc" else capture.rows
        if rows is not capture.rows:
            raw = b"".join(canonical_bytes(row) + b"\n" for row in rows)
            capture = replace(capture, rows=rows, content_sha=sha256(raw).hexdigest())
        persist(repo, run, capture, policy, tz)
    return read_inputs(repo.read_run(run.id), repo, set(_INPUTS))


def _parents(snapshot, book, policy):
    # Only the missing S05 parents are test doubles. Workforce, credentials,
    # pool membership and every qualification use the application providers.
    jobs = []
    for (sid, ident), record in census_jobs(snapshot).items():
        state = book.final(ident)
        reasons = book.reasons(ident)
        jobs.append(
            {
                "SnapshotId": sid,
                "JobId": ident,
                **record,
                "Disposition": state,
                "FirstReasonCode": reasons[0].partition(":")[0] if reasons else None,
                "FinalQaRequired": False,
                "InProcessQaRequired": False,
                "ExecutableEligible": state == "ADMITTED" and not book.executable_only_any(ident),
            }
        )
    aircraft = []
    for (sid, line), record in census_aircraft(snapshot).items():
        counts = Counter(j["Disposition"] for j in jobs if j["LineNumber"] == line)
        aircraft.append(
            {
                "SnapshotId": sid,
                "LineNumber": line,
                **record,
                "AdmittedOpenJobs": counts["ADMITTED"],
                "VerifiedCompleteJobs": counts["VERIFIED_COMPLETE"],
                "BlockedJobs": counts["BLOCKED"],
                "QuarantinedJobs": counts["QUARANTINED"],
                "ExcludedJobs": counts["EXCLUDED"],
                "ExecutableOnlyJobs": sum(
                    j["Disposition"] == "ADMITTED" and not j["ExecutableEligible"]
                    for j in jobs
                    if j["LineNumber"] == line
                ),
                "ConditionalJobs": sum(
                    j["Disposition"] == "ADMITTED" and book.conditional_any(j["JobId"])
                    for j in jobs
                    if j["LineNumber"] == line
                ),
                "CalendarStatus": "MISSING",
                "CalendarHoles": 0,
                "CalendarConflictDays": 0,
                "DueState": "UNKNOWN",
                "DueUnknownReason": "DUE_UNKNOWN",
            }
        )
    phases = [
        {
            "SnapshotId": snapshot.id,
            "PhaseId": p.id,
            "JobId": p.job,
            "LineNumber": p.line,
            "PhaseKind": p.kind,
            "Ordinal": p.ordinal,
            "SequenceInJob": p.sequence_in_job,
            "IsParallelBranch": p.is_parallel_branch,
            "ElapsedMinutes": p.elapsed_minutes,
            "StandardPersonMinutes": p.standard_person_minutes,
            "ParentElapsedMinutes": p.parent_elapsed_minutes,
            "CrewDemand": p.role_demands[0].count,
            "RoleCode": p.role_demands[0].role,
            "DemandTeam": p.role_demands[0].team,
            "Status": p.status,
            "Label": p.label,
        }
        for p in snapshot.sections["phases"]
    ]
    return {
        "focus.SnapshotAircraft": aircraft,
        "focus.SnapshotJob": jobs,
        "focus.SnapshotPhase": phases,
        "focus.SnapshotShift": [shift_row(snapshot, shift, policy) for shift in SHIFTS],
    }


def build_projection(store, *, variant="demo") -> ProjectionCase:
    from focus.data.qualifications import QualificationsStep

    if variant not in {"demo", "abc"}:
        raise ValueError("INVALID_VARIANT")
    if isinstance(store, FixtureStore):
        settings = load_settings(
            {
                "FOCUS_RUNTIME_DIR": str(store.path.parent),
                "FOCUS_SCENARIO_ID": store.path.name,
                "FOCUS_ROLE": "source",
            }
        )
    else:
        settings = replace(store.factory.settings, role="source")
    policies = load_policy_set(settings)
    policy = policies.planning
    repos = Repositories.bind(store, clock=FIXTURE_CLOCK)
    repos.policies.register(policy)
    scope = settings.scope_key
    key = "eligibility-" + uuid4().hex
    run = SourceRun(
        digest_id("RUN", (scope, key)), scope, key, "FIXTURE", "CAPTURING", CUT, CUT, None, (), None
    )
    repos.sources.begin(run, policy_id=policy.policy_id, code_ref="eligibility-test", actor="test")
    zone = site_timezone(policy)
    tz = TimezonePolicy.from_settings(None, zone, zone)
    captures = _inputs(repos.sources, run, policy, settings, tz, variant)
    ctx = AdmissionContext(
        repos.sources.read_run(run.id), captures, policy, policies, settings, tz, CUT, run.mode
    )
    admission = admit(
        ctx,
        steps=(WorkforceStep(), QualificationsStep(), CalendarFixture(), PoolsStep(), SlotFixture()),
    )
    snapshot = build_snapshot(admission)
    rows = projections.projection_rows(snapshot)
    for name, values in _parents(snapshot, admission.book, policy).items():
        assert name not in rows, f"Remove obsolete stub for {name}"
        rows[name] = values
    manifest = projections.projection_manifest(rows)
    repos.sources.put_gaps(run.id, admission.gaps)
    repos.sources.complete(
        run.id,
        canonical_bytes(
            {
                "projection_manifest": manifest,
                "snapshot": {
                    "content_sha": snapshot.content_sha,
                    "projection_manifest_sha": manifest.sha256,
                },
            }
        ),
        Decimal(0),
    )
    sid = repos.snapshots.insert_with_projections(snapshot, rows, manifest)
    assert sid == snapshot.id
    repos.snapshots.verify(sid, manifest)
    jobs = tuple(sorted(f"{r['LineNumber']}/{r['Soi']}" for r in rows["focus.SnapshotJob"]))
    return ProjectionCase(
        snapshot, rows, manifest, jobs, settings, SHIFTS, snapshot.sections["test_stub_crews"]
    )


def authority(case):
    """Rebuild the check from source holdings, before reading any projected decision."""
    from focus.data.qualifications import synthetic_holdings
    from focus.eligibility import Eligibility, HoldingIndex

    snapshot = case.snapshot
    qualifications = snapshot.sections["qualifications"]
    support = snapshot.sections["pools"].support
    holdings = qualifications.holdings + synthetic_holdings(
        support, snapshot.source_run_id, qualifications.date_timezone
    )
    return Eligibility(
        snapshot.id, snapshot.policy_id[4:], HoldingIndex(holdings), qualifications.requirements, {}
    )


def projected_shifts(case):
    from focus.timebase import from_minute

    return tuple(
        s for s in case.shifts if from_minute(s.start) < case.snapshot.sections["pools"].eligibility_end
    )


def eligible_people(case):
    """Roster and qualification authority per job and shift, independent of projected decisions."""
    check = authority(case)
    snapshot = case.snapshot
    pools = snapshot.sections["pools"]
    persons = (*snapshot.sections["workforce"].people.values(), *pools.support.people)
    names = {p.id: p.bems_id for p in persons}
    roles = {phase.job: phase.role_demands[0] for phase in snapshot.sections["phases"]}
    jobs = {f"{key.line}/{key.native_id}": job.job_id for key, job in snapshot.census.jobs.items()}
    labels = {row["JobId"]: row for row in case.rows["focus.SnapshotJob"]}
    result = []
    for key, ident in sorted(jobs.items()):
        role = roles.get(ident)
        for shift in projected_shifts(case):
            executable, forecast = [], []
            if role and labels[ident]["Disposition"] == "ADMITTED" and role.bundle is not None:
                pool = pools.book.pool_for(role.team, shift)
                if pool:
                    end = shift.ot_windows[-1][1] if shift.ot_windows else shift.end
                    for person in pool.members:
                        if not check.bundle_intervals(person, role.bundle, (shift.start, end)):
                            continue
                        if (
                            labels[ident]["ExecutableEligible"]
                            and person in pool.purpose_members["EXECUTABLE"]
                        ):
                            executable.append(names[person])
                        if person in pool.purpose_members["FORECAST"]:
                            forecast.append(names[person])
            result.append(
                {
                    "job": key,
                    "day": shift.start_date.isoformat(),
                    "shift": shift.number,
                    "executable": sorted(executable),
                    "forecast": sorted(forecast),
                }
            )
    return result
