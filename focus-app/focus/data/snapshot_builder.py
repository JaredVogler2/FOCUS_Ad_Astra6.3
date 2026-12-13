"""Deterministic admission from stored captures and canonical, content-addressed snapshots."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, is_dataclass, replace
from datetime import datetime
from hashlib import sha256
from io import BytesIO
from time import perf_counter_ns
from types import MappingProxyType
from typing import ClassVar, Protocol

from focus.calendar import site_timezone
from focus.codec import CodecError, canonical_chunks, require_hashes, strict_loads
from focus.config import Settings, load_settings
from focus.contracts.runs import SourceRun
from focus.data import dense_snapshot
from focus.data.datasets import CaptureResult
from focus.data.freshness import freshness_gaps, skew_gap
from focus.data.payloads import Payload, encode_payload
from focus.data.readiness import (
    DispositionBook,
    Gap,
    dataset_status_gaps,
    open_decision_gaps,
    row_invalid_gaps,
    sequence,
)
from focus.data.scope import (
    Census,
    Reconciliation,
    ScopeConfig,
    build_census,
    read_scope_receipt,
    reconcile,
)
from focus.data.source_store import SourceRunRepository, _rebuild_reader
from focus.data.sourcetime import ConversionCounter, SourceTimeError, TimezonePolicy
from focus.ids import digest_id, require_id
from focus.policy import Policy, PolicySet, load_policy_set
from focus.timebase import as_utc, ceil_minute, from_minute


class AdmissionError(ValueError):
    def __init__(self, code: str, detail: object = None):
        self.code = code
        self.detail = detail
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class JobFacts:
    description: str | None
    ordinals: tuple[int, ...]
    earliest: datetime | None
    actual_start: datetime | None
    actual_complete: datetime | None


@dataclass(slots=True)
class AdmissionContext:
    run: SourceRun
    captures: Mapping[str, CaptureResult]
    policy: Policy
    policy_set: PolicySet
    settings: Settings
    tz: TimezonePolicy
    cutoff: datetime
    mode: str
    admission_revision: int = 10
    incumbent_references: Mapping[str, str | None] = field(
        default_factory=lambda: {"EXECUTABLE": None, "FORECAST": None}
    )
    dense: bool | None = None
    shared_digests: bool = False
    scope: ScopeConfig = field(init=False)
    census: Census = field(init=False, repr=False)
    book: DispositionBook = field(init=False, repr=False)
    job_facts: Mapping[str, JobFacts] = field(init=False, repr=False)
    gaps: list[Gap] = field(default_factory=list, init=False)
    sections: dict[str, object] = field(default_factory=dict, init=False, repr=False)
    projection_hints: dict[str, object] = field(default_factory=dict, init=False, repr=False)


@dataclass(frozen=True, slots=True)
class StepResult:
    sections: Mapping[str, object]
    gaps: Sequence[Gap] = ()
    projection_hints: Mapping[str, object] = field(default_factory=dict)


class AdmissionStep(Protocol):
    name: str
    order: int
    requires: tuple[str, ...]

    def apply(self, ctx: AdmissionContext) -> StepResult: ...


REGISTERED_STEPS: dict[str, AdmissionStep] = {}


def register_step(step: AdmissionStep) -> None:
    if step.name in REGISTERED_STEPS or any(s.order == step.order for s in REGISTERED_STEPS.values()):
        raise AdmissionError("DUPLICATE_ADMISSION_STEP", step.name)
    REGISTERED_STEPS[step.name] = step


def _checked_heads(heads: object) -> Mapping[str, str | None]:
    if not isinstance(heads, Mapping) or heads.keys() != {"EXECUTABLE", "FORECAST"}:
        raise AdmissionError("INCUMBENT_REFERENCES_INVALID")
    try:
        return MappingProxyType(
            {
                purpose: require_id(pid, "PLN") if pid is not None else None
                for purpose, pid in heads.items()
            }
        )
    except ValueError:
        raise AdmissionError("INCUMBENT_REFERENCES_INVALID") from None


def restore_admission_inputs(ctx: AdmissionContext, manifest: Mapping) -> None:
    """Recover facts at the original cut, independently of today's accepted heads."""
    ctx.admission_revision = manifest.get("admission_revision", 1)
    try:
        marker = dense_snapshot.encoding(manifest.get("snapshot", {}))
        ctx.dense = marker is not None
        ctx.shared_digests = marker == dense_snapshot.SHARED
    except (CodecError, TypeError):
        raise AdmissionError("SNAPSHOT_REBUILD_MISMATCH") from None
    if ctx.admission_revision in (9, 10):
        ctx.incumbent_references = _checked_heads(manifest.get("incumbent"))


class IncumbentStep:
    name = "incumbent"
    order = 16
    requires = ()

    def apply(self, ctx: AdmissionContext) -> StepResult:
        return StepResult({"incumbent": _checked_heads(ctx.incumbent_references)})


def _build_steps(ctx):
    # Replay early inventories without retroactively adding facts to their snapshots.
    if type(ctx.admission_revision) is not int or not 1 <= ctx.admission_revision <= 10:
        raise AdmissionError("SNAPSHOT_REBUILD_MISMATCH")
    steps = dict(REGISTERED_STEPS)
    inference = ctx.captures.get("team_inference")
    if inference is not None and (inference.error_code != "NO_PRODUCER" or inference.captured):
        from focus.data.workforce import WorkforceStep

        steps.setdefault("workforce", WorkforceStep())
        if ctx.admission_revision >= 2 and "soi_cert_requirements" in ctx.captures:
            from focus.data.qualifications import QualificationsStep

            steps.setdefault("qualifications", QualificationsStep())
        if ctx.admission_revision >= 3 and "qualifications" in steps and "flow_budget" in ctx.captures:
            from focus.data.durations import DurationsStep

            steps.setdefault("durations", DurationsStep())
        if (
            ctx.admission_revision >= 4
            and "durations" in steps
            and {"cs_windows", "cday_op_plan"} <= ctx.captures.keys()
        ):
            from focus.data.calendar_admission import CalendarsStep

            steps.setdefault("calendars_cs", CalendarsStep())
        if {"qualifications", "calendars_cs"} <= steps.keys():
            from focus.data.pools import PoolsStep

            steps.setdefault("pools", PoolsStep())
        if ctx.admission_revision >= 5 and "pools" in steps:
            from focus.data.graph_admission import INPUTS, GraphPartsStep

            if set(INPUTS) <= ctx.captures.keys():
                steps.setdefault("graph_parts", GraphPartsStep())
                if ctx.admission_revision >= 6:
                    from focus.data.quality import QualityStep

                    steps.setdefault("quality", QualityStep())
    if ctx.admission_revision >= 7 and "calendars_cs" in steps:
        from focus.economics.admission import EconomicsStep

        steps.setdefault("economics", EconomicsStep())
    if ctx.admission_revision >= 9:
        steps.setdefault("incumbent", IncumbentStep())
    return tuple(steps.values())


@dataclass(frozen=True, slots=True)
class _ReadbackReceipt:
    """Evidence still required by _lineage and _manifest_header after the final row use."""

    dataset: str
    status: str
    content_sha: str
    count: int
    captured_at_utc: datetime | None
    conversions: Mapping

    @property
    def rows(self):
        # A new consumer must extend the lifetime, never silently see an empty feed.
        raise AdmissionError("ADMISSION_DEPENDENCY_MISSING", self.dataset)


class _OwnedReadback(dict):
    """Private outer copy of one newly decoded journal. Never mutate a capture or its rows."""

    # Only built-in step order is known. In particular the qualification and
    # duration steps both read rework classification before graph admission.
    _last_use: ClassVar = {
        "master_facts": ("master_task_list", "scope_receipt"),
        "workforce": (
            "team_inference",
            "shift_roster",
            "person_team_map",
            "attendance_shift",
            "availability_exceptions",
            "ot_authorizations",
            "carry_in",
            "mech_team_inferred",
        ),
        "qualifications": (
            "soi_cert_requirements",
            "requirement_alternatives",
            "requirement_census",
            "holding_events",
            "mechanic_certs",
            "cert_course_map",
            "cert_eligibility_matrix",
        ),
        "durations": ("flow_budget", "work_progress", "duration_episodes"),
        "calendars_cs": ("cs_windows", "cday_op_plan"),
    }

    def release(self, step):
        if step == "graph_parts":
            from focus.data.graph_admission import INPUTS as names
        elif step == "quality":
            from focus.data.quality import INPUTS as names
        else:
            names = self.keys() if step == "reconcile" else self._last_use.get(step, ())
        for name in names:
            capture = self.get(name)
            if type(capture) is CaptureResult:
                self[name] = _ReadbackReceipt(
                    capture.dataset,
                    capture.status,
                    capture.content_sha,
                    len(capture.rows),
                    capture.captured_at_utc,
                    _freeze(capture.conversions),
                )


def _steps(ctx: AdmissionContext, steps: Sequence[AdmissionStep], completed):
    done = set()
    orders = set()
    for step in sorted(steps, key=lambda step: step.order):
        if step.name in done or step.order in orders:
            raise AdmissionError("DUPLICATE_ADMISSION_STEP", step.name)
        if not set(step.requires) <= done:
            raise AdmissionError("ADMISSION_DEPENDENCY_MISSING", step.name)
        result = step.apply(ctx)
        repeated = ctx.sections.keys() & result.sections.keys()
        # P02-14. Quality adds the materialized edges to the topology built by graph_parts.
        if repeated and not (
            step.name == "quality" and repeated == {"graph"} and "graph_parts" in done
        ):
            raise AdmissionError("DUPLICATE_SNAPSHOT_SECTION", step.name)
        ctx.sections.update(result.sections)
        ctx.gaps.extend(result.gaps)
        ctx.projection_hints[step.name] = result.projection_hints
        done.add(step.name)
        orders.add(step.order)
        completed(step.name)


@dataclass(frozen=True, slots=True)
class Admission:
    ctx: AdmissionContext = field(repr=False)
    reconciliation: Reconciliation
    gaps: tuple[Gap, ...]
    gaps_summary: Mapping[str, int]
    sections: Mapping[str, object] = field(repr=False)

    @property
    def census(self) -> Census:
        return self.ctx.census

    @property
    def book(self) -> DispositionBook:
        return self.ctx.book


@dataclass(frozen=True, slots=True)
class Snapshot:
    source_run_id: str
    policy_id: str
    namespace: str
    scope: str
    site: str
    program: str
    cutoff: datetime
    payload: Payload = field(repr=False)
    census: Census = field(repr=False)
    job_facts: Mapping[str, JobFacts] = field(repr=False)
    customer_by_line: Mapping[int, str] = field(repr=False)
    dispositions: Mapping[str, str] = field(repr=False)
    sections: Mapping[str, object] = field(repr=False)
    gaps: tuple[Gap, ...] = field(repr=False)
    gaps_summary: Mapping[str, int]
    counts: Mapping[str, int]
    policy: Policy | None = field(default=None, repr=False, compare=False)
    # The sealed manifest contains this snapshot's SHA. Bind it only on verified
    # readback, outside the bytes it authenticates, to avoid a circular digest.
    source_manifest_sha: str | None = field(default=None, repr=False, compare=False)
    # Publication binds this runtime grading revision separately from the planning cut.
    grading_policy: Policy | None = field(default=None, repr=False, compare=False)

    @property
    def id(self) -> str:
        return "SNP-" + self.payload.content_sha

    @property
    def content_sha(self) -> str:
        return self.payload.content_sha

    @property
    def master_dataset_id(self) -> str:
        return digest_id("DS", (self.source_run_id, "master_task_list"))


def _freeze(value):
    if isinstance(value, Mapping):
        return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(v) for v in value)
    if is_dataclass(value) and not value.__dataclass_params__.frozen:
        raise AdmissionError("MUTABLE_SNAPSHOT_FACT")
    return value


def _master_facts(ctx):
    master = ctx.captures["master_task_list"]
    tz = ctx.tz
    if name := master.receipt.get("source_timezone"):
        local = TimezonePolicy.from_settings(None, tz.site_zone.key, name)
        tz = replace(tz, fixture_zone=local.fixture_zone)
    # Stage 05 intentionally leaves no winning ordinal on unusable or repeated keys.
    evidence = defaultdict(list)
    if any(job.ordinal is None for job in ctx.census.by_id.values()):
        for ordinal, row in enumerate(master.rows):
            ident = ctx.census.job_index.get((row["LINE_NUMBER"], row["SHOP_ORDER_IDENTIFIER"]))
            if ident is not None and ctx.census.by_id[ident].ordinal is None:
                evidence[ident].append(ordinal)
    facts = {}
    for ident, job in ctx.census.by_id.items():
        if job.ordinal is None:
            facts[ident] = JobFacts(None, tuple(evidence[ident]), None, None, None)
            continue
        row = master.rows[job.ordinal]
        try:
            earliest = (
                tz.instant("master_task_list", "FIRST_AVAILABLE", job.earliest)
                if job.earliest is not None
                else None
            )
            start = (
                tz.instant("master_task_list", "ACT_START", job.actual_start)
                if job.actual_start is not None
                else None
            )
            complete = (
                tz.instant("master_task_list", "ACT_COMP", job.actual_complete)
                if job.actual_complete is not None
                else None
            )
            if earliest is not None:
                earliest = from_minute(ceil_minute(earliest))
        except SourceTimeError as exc:
            ctx.book.add(ident, "QUARANTINED", exc.code)
            earliest = start = complete = None
        facts[ident] = JobFacts(
            row.get("SHOP_ORDER_DESCRIPTION"), (job.ordinal,), earliest, start, complete
        )
    return MappingProxyType(facts)


def _lineage(run, captures):
    lineage = {}
    for name, capture in captures.items():
        if name != capture.dataset:
            raise AdmissionError("DATASET_READBACK_INVALID", name)
        require_hashes(capture.content_sha)
        lineage[name] = {
            "dataset_id": digest_id("DS", (run.id, name)),
            "content_sha": capture.content_sha,
            "status": capture.status,
        }
    if run.datasets:
        if set(lineage) != {ds.name for ds in run.datasets}:
            raise AdmissionError("DATASET_READBACK_MISSING")
        for ds in run.datasets:
            if lineage[ds.name] != {
                "dataset_id": ds.id,
                "content_sha": ds.content_sha,
                "status": ds.receipt_status,
            } or ds.rows_captured != _capture_count(captures[ds.name]):
                raise AdmissionError("DATASET_HASH_MISMATCH", ds.name)
    return lineage


def _capture_count(capture):
    return capture.count if type(capture) is _ReadbackReceipt else len(capture.rows)


def admit(ctx: AdmissionContext, *, steps: Sequence[AdmissionStep] | None = None) -> Admission:
    """Isolate mutable step state and conversion counters for each admission."""
    return _admit(ctx, steps, None)


def _admit_readback(ctx: AdmissionContext, observer=None) -> Admission:
    """Only the acquisition and replay paths transfer ownership of a journal copy."""
    if type(ctx.captures) is not _OwnedReadback:
        raise TypeError("Admission requires a private readback")
    return _admit(ctx, None, ctx.captures, observer)


def _admit(
    ctx: AdmissionContext,
    steps: Sequence[AdmissionStep] | None,
    owned: _OwnedReadback | None,
    observer: Callable[[str, int], None] | None = None,
) -> Admission:
    mark = perf_counter_ns() if observer is not None else 0

    def completed(name):
        nonlocal mark
        if owned is not None:
            owned.release(name)
        if observer is not None:
            now = perf_counter_ns()
            observer(name, (now - mark) // 1_000_000)
            mark = perf_counter_ns()

    run = ctx.run
    if ctx.mode.upper() != run.mode or as_utc(ctx.cutoff) != run.cutoff or run.status == "REJECTED":
        raise AdmissionError("SOURCE_RUN_MISMATCH")
    if ctx.policy.policy_id != ctx.policy_set.planning.policy_id:
        raise AdmissionError("POLICY_MISMATCH")
    # Public callers, registered extensions and historical admissions retain
    # the original full row contract. Only this private built-in pass may release.
    if ctx.admission_revision != 10:
        owned = None
    ctx = replace(
        ctx,
        mode=run.mode,
        cutoff=run.cutoff,
        captures=MappingProxyType(owned if owned is not None else dict(ctx.captures)),
        tz=replace(ctx.tz, counter=ConversionCounter()),
    )
    ctx.scope, scope_gaps = read_scope_receipt(ctx.captures.get("scope_receipt"), ctx.settings)
    ctx.census = build_census(ctx.captures["master_task_list"], ctx.scope, ctx.policy)
    ctx.book = DispositionBook.from_census(ctx.census)
    completed("census")
    ctx.gaps.extend(ctx.census.gaps)
    # The status and invalid-column passes already account for failed scope captures.
    ctx.gaps.extend(
        g
        for g in scope_gaps
        if g.code != "DATASET_NOT_PROBED"
        and not (g.code == "SOURCE_ROW_INVALID" and g.detail.startswith("Unusable scope receipt row "))
    )
    ctx.gaps.extend(dataset_status_gaps(ctx.captures, ctx.policy))
    ctx.gaps.extend(row_invalid_gaps(ctx.captures))
    ctx.gaps.extend(freshness_gaps(ctx.captures, ctx.cutoff, ctx.policy, ctx.tz))
    ctx.gaps.extend(skew_gap(ctx.captures, ctx.policy))
    ctx.gaps.extend(open_decision_gaps(ctx.policy_set, ctx.mode))
    completed("freshness")
    ctx.job_facts = _master_facts(ctx)
    active = _build_steps(ctx) if steps is None else steps
    if REGISTERED_STEPS:
        owned = None
    completed("master_facts")
    _steps(ctx, active, completed)
    ctx.book.seal()
    ctx.gaps.extend(ctx.book.job_gaps())
    gaps = tuple(sequence(ctx.gaps))
    result = Admission(
        ctx,
        reconcile(ctx.census, ctx.book),
        gaps,
        MappingProxyType(dict(Counter(g.code for g in gaps))),
        _freeze(ctx.sections),
    )
    completed("reconcile")
    if owned is not None:
        # Sever even the private journal alias before build_snapshot validates
        # exact counts, names, status and SHA against the bound SourceRun.
        ctx.captures = MappingProxyType(dict(owned))
    return result


def _section_documents(sections):
    result = dict(sections)
    # The index is a pure view of the frozen start and release nodes.
    result.pop("phase_index", None)
    if "economics" in result:
        by_line = result["economics"]
        result["economics"] = [by_line[line] for line in sorted(by_line)]
    if "inspections" in result:
        result["quality"] = {key: result.pop(key) for key in ("phases", "inspections", "role_demands")}
    if "workforce" in result:
        from focus.data.workforce_wire import workforce_document

        result["workforce"] = workforce_document(result["workforce"])
    if "qualifications" in result:
        from focus.data.workforce_wire import qualifications_document

        result["qualifications"] = qualifications_document(result["qualifications"])
    if "durations" in result:
        from dataclasses import fields

        facts = result["durations"]
        doc = {f.name: getattr(facts, f.name) for f in fields(facts)}
        for name in ("flow", "flow_conflicts", "progress"):
            doc[name] = [(line, soi, value) for (line, soi), value in sorted(doc[name].items())]
        result["durations"] = doc
    if "parts" in result and hasattr(result["parts"], "line_unresolved"):
        from focus.data.graph_admission import parts_document

        result["parts"] = parts_document(result["parts"])
    for key in ("calendars", "cs_facts", "graph"):
        if hasattr(result.get(key), "document"):
            result[key] = result[key].document()
    return result


_STREAM_JOBS = 4_000
_DENSE_JOBS = 20_000
_SHARED_JOBS = 100_000


def _snapshot_payload(
    document,
    *,
    max_bytes: int | None = None,
    expected_raw: bytes | None = None,
    dense: bool = False,
    shared: bool = False,
) -> Payload:
    """Write large snapshots in batches so normalized phase and edge rows can be released."""
    if dense:
        try:
            return Payload(
                dense_snapshot.encode(document, limit=max_bytes, expected=expected_raw, shared=shared)
            )
        except CodecError as exc:
            raise AdmissionError(exc.code) from None
    if expected_raw is not None:
        # Check the independently rebuilt *entire* V1 stream including EOF. Reuse
        # the immutable bytes only on exact equality, never on a hash match.
        from focus.data.snapshot_store import _canonical_matches

        if max_bytes is not None and len(expected_raw) > max_bytes:
            raise AdmissionError("PAYLOAD_TOO_LARGE")
        if type(expected_raw) is not bytes or not _canonical_matches(document, expected_raw):
            raise AdmissionError("SNAPSHOT_REBUILD_MISMATCH")
        return Payload(expected_raw)
    if len(document["census"]["jobs"]) < _STREAM_JOBS:
        payload = encode_payload(document)
        if max_bytes is not None and len(payload.raw) > max_bytes:
            raise AdmissionError("PAYLOAD_TOO_LARGE")
        return payload
    with BytesIO() as buffer:
        for chunk in canonical_chunks(document):
            if max_bytes is not None and buffer.tell() + len(chunk) > max_bytes:
                raise AdmissionError("PAYLOAD_TOO_LARGE")
            buffer.write(chunk)
        return Payload(buffer.getvalue())


def _census_document(census, book, job_facts, revision):
    jobs = []
    for job in sorted(census.jobs.values(), key=lambda job: job.key_bytes):
        ident = job.job_id
        row = {
            "job_id": ident,
            "line": job.key.line,
            "soi": job.key.native_id,
            "disposition": book.final(ident),
            "reasons": book.reasons(ident),
            "executable_only": book.reasons(ident, "executable_only"),
            "conditional": book.reasons(ident, "conditional"),
        }
        if revision >= 10:
            # R02-06. Bind the master facts needed for independent stage readback.
            # The stager has no access to the source datasets or their projections.
            facts = job_facts[ident]
            row.update(
                team=job.team,
                station=job.station,
                earliest=facts.earliest,
                actual_start=facts.actual_start,
                actual_complete=facts.actual_complete,
            )
        jobs.append(row)
    return {"lines": census.lines, "jobs": jobs}


def build_snapshot(
    admission: Admission, *, max_bytes: int | None = None, expected_raw: bytes | None = None
) -> Snapshot:
    if not admission.reconciliation.ok:
        raise AdmissionError("CENSUS_NOT_RECONCILED", admission.reconciliation.detail)
    ctx = admission.ctx
    census = ctx.census
    book = ctx.book
    customers = {}
    for key, job in census.jobs.items():
        if job.customer is not None:
            customers.setdefault(key.line, job.customer)
    payload = _snapshot_payload(
        {
            "schema_version": 1,
            "namespace": ctx.mode,
            "source_run_id": ctx.run.id,
            "policy_id": ctx.policy.policy_id,
            "cutoff_utc": ctx.cutoff,
            "site": ctx.scope.site,
            "program": ctx.scope.program,
            "datasets": _lineage(ctx.run, ctx.captures),
            "census": _census_document(census, book, ctx.job_facts, ctx.admission_revision),
            "sections": _section_documents(admission.sections),
            "gaps_summary": admission.gaps_summary,
        },
        max_bytes=max_bytes,
        expected_raw=expected_raw,
        shared=ctx.shared_digests if ctx.dense is not None else len(census.jobs) >= _SHARED_JOBS,
        dense=ctx.dense
        if ctx.dense is not None
        else (ctx.admission_revision == 10 and len(census.jobs) >= _DENSE_JOBS),
    )
    d = admission.reconciliation.counts
    counts = {
        "CensusAircraft": len(census.lines),
        "CensusJobs": len(census.jobs),
        "AdmittedJobs": d.get("ADMITTED", 0) + d.get("VERIFIED_COMPLETE", 0),
        "BlockedJobs": d.get("BLOCKED", 0),
        "QuarantinedJobs": d.get("QUARANTINED", 0),
        "ExcludedJobs": d.get("EXCLUDED", 0),
    }
    return Snapshot(
        ctx.run.id,
        ctx.policy.policy_id,
        ctx.mode,
        ctx.run.scope,
        ctx.scope.site,
        ctx.scope.program,
        ctx.cutoff,
        payload,
        census,
        ctx.job_facts,
        MappingProxyType(customers),
        book,
        admission.sections,
        admission.gaps,
        admission.gaps_summary,
        MappingProxyType(counts),
        ctx.policy,
        grading_policy=ctx.policy_set.grading,
    )


def rebuild_from_run(
    run_id: str,
    repo: SourceRunRepository,
    policy: Policy,
    code_ref: str,
    *,
    settings: Settings | None = None,
    policy_set: PolicySet | None = None,
    tz: TimezonePolicy | None = None,
    expected_run: SourceRun | None = None,
    expected_raw: bytes | None = None,
    admission_observer: Callable[[str, int], None] | None = None,
) -> Snapshot:
    """Reconstruct from sealed source bytes, then compare against the original manifest."""
    from focus.data.acquisition import readback

    repo = _rebuild_reader(repo, run_id)
    run = repo.read_run(run_id)
    evidence = repo.read_evidence(run_id)
    if (
        run.status != "COMPLETE"
        or (expected_run is not None and run != expected_run)
        or evidence.manifest is None
        or evidence.code_ref != code_ref
        or evidence.policy_id != policy.policy_id
        or sha256(evidence.manifest).hexdigest() != run.manifest_sha
    ):
        raise AdmissionError("SNAPSHOT_REBUILD_MISMATCH")
    captures = _OwnedReadback(readback(run, repo))
    del repo
    settings = settings or load_settings()
    policies = policy_set or load_policy_set(settings)
    if tz is None:
        zones = {d.name: d.source_timezone for d in run.datasets if d.source_timezone is not None}
        tz = TimezonePolicy.from_settings(zones, site_timezone(policy))
    ctx = AdmissionContext(run, captures, policy, policies, settings, tz, run.cutoff, run.mode)
    manifest = strict_loads(evidence.manifest)
    restore_admission_inputs(ctx, manifest)
    snapshot = build_snapshot(_admit_readback(ctx, admission_observer), expected_raw=expected_raw)
    expected = manifest["snapshot"]["content_sha"]
    if snapshot.content_sha != expected:
        raise AdmissionError("SNAPSHOT_REBUILD_MISMATCH")
    return replace(snapshot, source_manifest_sha=run.manifest_sha)
