"""One scoped cold load of the sealed snapshot for a stager's READBACK validation.

The stager cannot query captured rows or snapshot projections. The source run's
verified manifest supplies the dataset identities, the admitted snapshot supplies
all scheduling facts and the current incumbent is read separately by the caller.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from types import MappingProxyType as frozen

from focus.calendar import LineCalendar, ShiftPolicy
from focus.codec import _convert, canonical_bytes, content_sha256, strict_loads
from focus.contracts.runs import (
    DurationEstimate,
    Edge,
    Phase,
    ReleaseMilestone,
    RequirementBundle,
    ReworkLink,
    Shift,
    SourceDataset,
    SourceRun,
    Unavailable,
)
from focus.data.cs_windows import CSFact
from focus.data.durations import WorkProgress
from focus.data.fixture_store import FixtureStore
from focus.data.holdings import Holding
from focus.data.inspections import InspectionTrigger
from focus.data.parts import Shortage
from focus.data.payloads import Payload
from focus.data.pools import PoolBook
from focus.data.qualifications import JobRequirement
from focus.data.registry import REGISTRY, planning_datasets
from focus.data.snapshot_builder import _checked_heads
from focus.data.snapshot_store import (
    _COUNTS,
    _REBUILD,
    Snapshots,
    StoredSnapshot,
    _Seal,
    _validate,
)
from focus.data.source_store import _instant
from focus.data.sql import SqlError
from focus.data.workforce import LockedDuty, Person
from focus.economics.types import AircraftEconomics
from focus.ids import JobKey, require_id
from focus.policy import Policy
from focus.runtime import Services
from focus.simulation.pools import VirtualSupport


@dataclass(frozen=True, slots=True)
class _Job:
    key: JobKey
    job_id: str
    disposition: str
    reasons: tuple[str, ...]
    executable_only: tuple[str, ...]
    conditional: tuple[str, ...]
    team: str | None
    station: str | None
    earliest: datetime | None
    actual_start: datetime | None
    actual_complete: datetime | None


@dataclass(frozen=True, slots=True)
class _Census:
    lines: tuple[int, ...]
    by_id: Mapping[str, _Job]
    job_index: Mapping[tuple[int, str], str]
    verified_complete: frozenset[str]


@dataclass(frozen=True, slots=True)
class _Dispositions(Mapping[str, str]):
    jobs: Mapping[str, _Job]

    def __getitem__(self, job):
        return self.jobs[job].disposition

    def __iter__(self):
        return iter(self.jobs)

    def __len__(self):
        return len(self.jobs)

    def executable_only_any(self, job):
        return bool(self.jobs[job].executable_only)

    def conditional_any(self, job):
        return bool(self.jobs[job].conditional)

    def reasons(self, job, kind=None):
        row = self.jobs[job]
        if kind == "executable_only":
            return row.executable_only
        if kind == "conditional":
            return row.conditional
        # Admission stores all reasons in precedence order, strongest first.
        return row.reasons if kind is None or kind == row.disposition else ()


@dataclass(frozen=True, slots=True)
class _Graph:
    edges: tuple[Edge, ...]
    release_milestones: tuple[ReleaseMilestone, ...]
    rework_links: tuple[ReworkLink, ...]


@dataclass(frozen=True, slots=True)
class _Parts:
    shortages: tuple[Shortage, ...]


@dataclass(frozen=True, slots=True)
class _Workforce:
    people: Mapping[str, Person]
    locked_duty: tuple[LockedDuty, ...]


@dataclass(frozen=True, slots=True)
class _Pools:
    book: PoolBook
    support: VirtualSupport


@dataclass(frozen=True, slots=True)
class _Qualifications:
    requirements: Mapping[str, JobRequirement]
    holdings: tuple[Holding, ...]
    inspector: RequirementBundle
    date_timezone: str


@dataclass(frozen=True, slots=True)
class _Durations:
    estimates: Mapping[str, DurationEstimate | Unavailable]
    progress: Mapping[tuple[int, str], WorkProgress]


@dataclass(frozen=True, slots=True)
class _Inspections:
    triggers: Mapping[str, InspectionTrigger]
    buyoff_minutes: Mapping[str, int]


@dataclass(frozen=True, slots=True)
class _Calendars:
    calendars: Mapping[int, LineCalendar]
    shifts: tuple[Shift, ...]
    timezone: str
    shift_policy: ShiftPolicy


@dataclass(frozen=True, slots=True)
class _Stations:
    cs_facts: Mapping[tuple[int, str], CSFact]
    raw_cs_rows: tuple[Mapping[str, object], ...]


@dataclass(frozen=True, slots=True)
class StagingSnapshot(StoredSnapshot):
    """Subset for validation, intentionally insufficient for a new solve."""

    site: str
    program: str
    source_manifest_sha: str
    census: _Census = field(repr=False)
    dispositions: _Dispositions = field(repr=False)
    sections: Mapping[str, object] = field(repr=False)
    gaps_summary: Mapping[str, int]
    policy: Policy = field(repr=False)
    grading_policy: Policy = field(repr=False)

    @property
    def job_facts(self):
        return self.census.by_id


def _rows(repos, scope, sid):
    """Read just the permitted artifact and run header. The scope check precedes inflation."""
    plans = repos.plans
    store = plans.store
    reader = Snapshots(store, max_payload_bytes=plans.limit)
    if isinstance(store, FixtureStore):
        artifact = store.get("artifact:" + sid)
        if artifact.get("scope") != scope:
            raise SqlError("SNAPSHOT_NOT_FOUND")
        header = artifact["fields"]
        run_id = require_id(header["SourceRunId"], "RUN")
        source = store.get("source:" + run_id)
        if source["run"]["scope"] != scope:
            raise SqlError("SNAPSHOT_NOT_FOUND")
        run = _convert(source["run"], SourceRun, True)
        raw = reader._fixture_raw(artifact, sid[4:])
        return header, raw, run, source["policy_id"], canonical_bytes(source["manifest"])
    with store.transaction() as cur:
        row = reader._sql_read(cur, sid, scope_key=scope)
        if row is None:
            raise SqlError("SNAPSHOT_NOT_FOUND")
        header, raw = row
        cur.execute(
            "SELECT SourceRunId,ScopeKey,IdempotencyKey,Mode,Status,CutoffUtc,CaptureStartUtc,"
            "CaptureEndUtc,ManifestSha,PolicyId,ManifestPayload "
            f"FROM {store.resolve('focus.SourceRun')} WHERE SourceRunId=%s AND ScopeKey=%s",
            (header["SourceRunId"], scope),
        )
        row = cur.fetchone()
        if not row or row[1] != scope:
            raise SqlError("SNAPSHOT_NOT_FOUND")
    run = SourceRun(
        *row[:5], _instant(row[5]), _instant(row[6]), _instant(row[7]) if row[7] else None, (), row[8]
    )
    return header, raw, run, row[9], row[10]


def _dataset(run_id, row):
    """Reconstruct a typed receipt from the journal embedded in the sealed manifest."""
    spec = REGISTRY[row["name"]]
    if spec.source_object != row["object"]:
        raise SqlError(_REBUILD)
    return SourceDataset(
        row["dataset_id"],
        run_id,
        spec.name,
        spec.source_object,
        spec.required,
        row["status"],
        row["rows"],
        row["query_sha"],
        row["schema_sha"],
        row["content_sha"],
        _convert(row["captured_at_utc"], datetime, True),
        row["timezone"],
        Decimal(row["freshness_hours"]) if row["freshness_hours"] is not None else None,
    )


def _verified(services, sid):
    settings = services.settings
    header, raw, run, policy_id, encoded = _rows(services.repositories, settings.scope_key, sid)
    if run.status != "COMPLETE" or run.mode != settings.mode.upper() or not encoded:
        raise SqlError("SNAPSHOT_NOT_ADMITTED")
    if policy_id != services.policies.planning.policy_id:
        raise SqlError("POLICY_MISMATCH")
    if sha256(encoded).hexdigest() != run.manifest_sha:
        raise SqlError("MANIFEST_HASH_MISMATCH")
    manifest = strict_loads(encoded)
    if manifest.get("admission_revision") != 10:
        # Earlier cuts lack the master timestamps required to prove feasibility.
        raise SqlError("SNAPSHOT_READBACK_FACTS_UNAVAILABLE")
    if (
        canonical_bytes(manifest) != encoded
        or type(manifest["schema_version"]) is not int
        or manifest["schema_version"] != 1
        or manifest["run_id"] != run.id
        or manifest["scope_key"] != run.scope
        or manifest["mode"] != run.mode
        or manifest["policy_id"] != policy_id
        or _convert(manifest["cutoff_utc"], datetime, True) != run.cutoff
        or manifest["snapshot"]["projection_manifest_sha"]
        != content_sha256(manifest["projection_manifest"])
    ):
        raise SqlError(_REBUILD)
    datasets = tuple(_dataset(run.id, item) for item in manifest["datasets"])
    if {ds.name for ds in datasets} != {spec.name for spec in planning_datasets()}:
        raise SqlError(_REBUILD)
    seal = _Seal(
        replace(run, datasets=datasets),
        policy_id,
        manifest["snapshot"]["content_sha"],
        manifest["snapshot"]["projection_manifest_sha"],
    )
    snapshot = StoredSnapshot(
        sid,
        header["SourceRunId"],
        header["PolicyId"],
        header["Namespace"],
        run.scope,
        run.cutoff,
        Payload(raw),
        frozen({name: header[name] for name in _COUNTS}),
        header["ProjectionManifestSha"],
    )
    body = _validate(snapshot, seal, snapshot.projection_manifest_sha)
    if (
        body["sections"]["incumbent"] != manifest["incumbent"]
        or body["gaps_summary"] != manifest["gaps"]
        or len(body["census"]["lines"]) != manifest["census"]["lines"]
        or Counter(j["disposition"] for j in body["census"]["jobs"])
        != manifest["census"]["dispositions"]
    ):
        raise SqlError(_REBUILD)
    return snapshot, body, run.manifest_sha


def _census(body):
    data = body.pop("census")
    lines = _convert(data["lines"], tuple[int, ...], True)
    jobs, index, completed = {}, {}, set()
    for item in data["jobs"]:
        line, soi = item.pop("line"), item.pop("soi")
        key = JobKey(body["site"], body["program"], line, soi, None, None, None, None)
        if key.id != item["job_id"] or (line, soi) in index:
            raise SqlError(_REBUILD)
        row = _Job(
            key,
            item["job_id"],
            item["disposition"],
            _convert(item["reasons"], tuple[str, ...], True),
            _convert(item["executable_only"], tuple[str, ...], True),
            _convert(item["conditional"], tuple[str, ...], True),
            _convert(item["team"], str | None, True),
            _convert(item["station"], str | None, True),
            _convert(item["earliest"], datetime | None, True),
            _convert(item["actual_start"], datetime | None, True),
            _convert(item["actual_complete"], datetime | None, True),
        )
        jobs[row.job_id] = row
        index[line, soi] = row.job_id
        if row.disposition == "VERIFIED_COMPLETE":
            completed.add(row.job_id)
    return _Census(lines, frozen(jobs), frozen(index), frozenset(completed))


def _subset(source, schema):
    """Hydrate only validation fields and release the rest of this verified section."""
    return _convert({f.name: source[f.name] for f in fields(schema)}, schema, True)


def _indexed(items):
    result = {}
    for key, value in items:
        if key in result:
            raise SqlError(_REBUILD)
        result[key] = value
    return frozen(result)


def _calendars(data, policy):
    shift_policy = ShiftPolicy.from_policy(policy)
    calendars = _indexed(
        (int(k), _convert(v, LineCalendar, True)) for k, v in data["calendars"].items()
    )
    if shift_policy.timezone != data["timezone"] or any(
        line != cal.line for line, cal in calendars.items()
    ):
        raise SqlError(_REBUILD)
    shifts = _convert(data["shifts"], tuple[Shift, ...], True)
    return _Calendars(calendars, shifts, shift_policy.timezone, shift_policy)


def _stations(data):
    stations = _convert(data["cs_facts"], tuple[CSFact, ...], True)
    facts = _indexed(((cs.line, cs.station_text), cs) for cs in stations)
    rows = _convert(data["raw_cs_rows"], tuple[Mapping[str, object], ...], True)
    return _Stations(facts, rows)


def _durations(data):
    estimates = _convert(data["estimates"], Mapping[str, DurationEstimate | Unavailable], True)
    progress = _convert(data["progress"], tuple[tuple[int, str, WorkProgress], ...], True)
    return _Durations(estimates, _indexed(((line, soi), row) for line, soi, row in progress))


def _sections(data, policy):
    # Consume the largest sections first. Drop redundant admission indexes as we
    # go and build only the lookup structures used by the independent validator.
    graph = _subset(data.pop("graph"), _Graph)
    quality = data.pop("quality")
    phases = _convert(quality["phases"], tuple[Phase, ...], True)
    inspections = _subset(quality["inspections"], _Inspections)
    del quality
    economics = _convert(data.pop("economics"), tuple[AircraftEconomics, ...], True)
    return frozen(
        {
            "graph": graph,
            "phases": phases,
            "inspections": inspections,
            "durations": _durations(data.pop("durations")),
            "qualifications": _subset(data.pop("qualifications"), _Qualifications),
            "parts": _subset(data.pop("parts"), _Parts),
            "workforce": _subset(data.pop("workforce"), _Workforce),
            "pools": _subset(data.pop("pools"), _Pools),
            "calendars": _calendars(data.pop("calendars"), policy),
            "cs_facts": _stations(data.pop("cs_facts")),
            "economics": _indexed((item.line, item) for item in economics),
            "incumbent": _checked_heads(data.pop("incumbent")),
        }
    )


def load_staging_snapshot(services: Services, snapshot_id: str) -> StagingSnapshot:
    """Load an independently verified cut under the stager login, without source replay."""
    if services.settings.role != "stager":
        raise SqlError("STAGER_ROLE_REQUIRED")
    if not services.settings.scope_key:
        raise SqlError("SNAPSHOT_NOT_FOUND")
    require_id(snapshot_id, "SNP")
    try:
        stored, body, manifest_sha = _verified(services, snapshot_id)
        census = _census(body)
        sections = _sections(body["sections"], services.policies.planning)
        if set(census.lines) != sections["economics"].keys() or any(
            p.job not in census.by_id for p in sections["phases"]
        ):
            raise SqlError(_REBUILD)
        return StagingSnapshot(
            **{f.name: getattr(stored, f.name) for f in fields(stored)},
            site=body["site"],
            program=body["program"],
            source_manifest_sha=manifest_sha,
            census=census,
            dispositions=_Dispositions(census.by_id),
            sections=sections,
            gaps_summary=_convert(body["gaps_summary"], Mapping[str, int], True),
            policy=services.policies.planning,
            grading_policy=services.policies.grading,
        )
    except (AttributeError, ValueError, TypeError, KeyError, ArithmeticError, RecursionError):
        raise SqlError(_REBUILD) from None
