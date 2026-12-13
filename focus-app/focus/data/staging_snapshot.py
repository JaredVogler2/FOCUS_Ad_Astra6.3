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
from functools import partial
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
from focus.data import dense_snapshot
from focus.data.cs_windows import CSFact
from focus.data.durations import WorkProgress
from focus.data.fixture_store import FixtureStore
from focus.data.holdings import Holding
from focus.data.inspections import InspectionTrigger
from focus.data.parts import Shortage
from focus.data.payloads import Payload
from focus.data.pools import Pool, PoolBook, PoolMember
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
from focus.data.typed_batches import batch_readers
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
class _CensusRow:
    """Compact wire facts before the later site and program fields bind the job key."""

    line: int
    soi: str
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

    def __getitem__(self, name):
        # Keep the shared snapshot header and manifest census checks intact.
        if name in ("line", "job_id", "disposition"):
            return getattr(self, name)
        raise KeyError(name)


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
        dense_snapshot.encoding(manifest["snapshot"]),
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
    batches = _StagerBatches() if dense_snapshot.wire_encoding(raw) is not None else None
    body = _validate(snapshot, seal, snapshot.projection_manifest_sha, dense_batch=batches)
    if (
        body["sections"]["incumbent"] != manifest["incumbent"]
        or body["gaps_summary"] != manifest["gaps"]
        or len(body["census"]["lines"]) != manifest["census"]["lines"]
        or Counter(j["disposition"] for j in body["census"]["jobs"])
        != manifest["census"]["dispositions"]
    ):
        raise SqlError(_REBUILD)
    return snapshot, body, run.manifest_sha, batches


def _census(body, batches=None):
    data = body.pop("census")
    lines = _convert(data["lines"], tuple[int, ...], True)
    jobs, index, completed = {}, {}, set()
    for index_in_cut, item in enumerate(data["jobs"]):
        if batches is not None:
            if type(item) is not _CensusRow:
                raise SqlError(_REBUILD)
            data["jobs"][index_in_cut] = None
        else:
            item = _convert(item, _CensusRow, True)
        line, soi = item.line, item.soi
        key = JobKey(body["site"], body["program"], line, soi, None, None, None, None)
        if key.id != item.job_id or (line, soi) in index:
            raise SqlError(_REBUILD)
        row = _Job(
            key,
            item.job_id,
            item.disposition,
            item.reasons,
            item.executable_only,
            item.conditional,
            item.team,
            item.station,
            item.earliest,
            item.actual_start,
            item.actual_complete,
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


# Convert a collection at a time using exactly the wire types accepted by V1.
# Additional admission-only indexes and diagnostics are still verified by the
# decoder, but do not participate in READBACK and need not be kept resident.
_BATCH_SCHEMA = {
    ("census", "jobs"): tuple[_CensusRow, ...],
    ("sections", "graph", "edges"): tuple[Edge, ...],
    ("sections", "graph", "release_milestones"): tuple[ReleaseMilestone, ...],
    ("sections", "graph", "rework_links"): tuple[ReworkLink, ...],
    ("sections", "quality", "phases"): tuple[Phase, ...],
    ("sections", "quality", "inspections", "triggers"): Mapping[str, InspectionTrigger],
    ("sections", "durations", "estimates"): Mapping[str, DurationEstimate | Unavailable],
    ("sections", "durations", "progress"): tuple[tuple[int, str, WorkProgress], ...],
    ("sections", "qualifications", "requirements"): Mapping[str, JobRequirement],
    ("sections", "qualifications", "holdings"): tuple[Holding, ...],
    ("sections", "parts", "shortages"): tuple[Shortage, ...],
    ("sections", "workforce", "people"): Mapping[str, Person],
    ("sections", "workforce", "locked_duty"): tuple[LockedDuty, ...],
    ("sections", "pools", "book", "pool_rows"): tuple[Pool, ...],
    ("sections", "pools", "book", "member_rows"): tuple[PoolMember, ...],
}


class _StringPool:
    """One snapshot's exact values, independent of the reader that owns them."""

    def __init__(self):
        self.identities = {}
        self.evidence = {}
        self.resources = {}
        self.labels = {}

    def string(self, value):
        if type(value) is not str:
            return value
        size = len(value)
        if size == 68 and value.startswith(("JOB-", "PHS-", "REL-")):
            return self.identities.setdefault(value, value)
        if size > 80 or (size == 68 and value.startswith("EDG-")):
            return value
        # Check common short labels without scanning for digest prefixes.
        # Roster IDs and repeated dataset digests have their own bounded
        # pools so descriptive labels cannot exhaust all available slots.
        if size < 64:
            pool = self.labels
        elif size == 64 or value.startswith(("RUN-", "DS-")):
            pool = self.evidence
        elif value.startswith(("PER-", "POOL-")):
            pool = self.resources
        else:
            pool = self.labels
        if len(pool) < 16384:
            return pool.setdefault(value, value)
        return pool.get(value, value)


def _windows(pool, windows):
    # Use the complete, strictly typed tuple including every individual
    # exception and break. Do not share unbounded schedules.
    if len(windows) > 32:
        return windows
    if len(pool) < 4096:
        return pool.setdefault(windows, windows)
    return pool.get(windows, windows)


def _counts(pool, counts):
    # Ordered names, explicit nulls, zero and omissions remain distinct.
    # Per-job evidence is outside this immutable field.
    if len(counts) > 32 or any(len(key) > 128 for key in counts):
        return counts
    key = tuple(counts.items())
    if len(pool) < 4096:
        return pool.setdefault(key, counts)
    return pool.get(key, counts)


class _StagerBatches:
    """Own all temporary indexes for one staged cut. Never cache facts across snapshots."""

    paths = frozenset(_BATCH_SCHEMA)
    keep = frozenset(
        {
            ("sections", "calendars", "calendars"),
            ("sections", "calendars", "timezone"),
            ("sections", "calendars", "shifts"),
            ("sections", "cs_facts", "cs_facts"),
            ("sections", "cs_facts", "raw_cs_rows"),
            ("sections", "economics"),
            ("sections", "incumbent"),
            ("sections", "pools", "support"),
            ("sections", "pools", "book"),
            ("sections", "qualifications", "inspector"),
            ("sections", "qualifications", "date_timezone"),
            ("sections", "quality", "inspections", "buyoff_minutes"),
        }
    )

    def __init__(self):
        self.values = {}
        self.strings = _StringPool()
        self.identities = self.strings.identities
        self.labels = self.strings.labels
        self.evidence = self.strings.evidence
        self.resources = self.strings.resources
        self.windows = {}
        self.counts = {}
        # Binding only the private pools avoids retaining the whole batch
        # collector through a callback cycle after an interrupted read.
        self.readers = batch_readers(
            _BATCH_SCHEMA,
            share_text=self.strings.string,
            share_fields={
                (PoolMember, "regular_windows"): partial(_windows, self.windows),
                (InspectionTrigger, "raw_counts"): partial(_counts, self.counts),
            },
        )

    def share(self, value):
        """Independent pre-pass used by earlier conversion-only measurements."""
        if type(value) is str:
            return self.strings.string(value)
        if type(value) is dict:
            for k, v in value.items():
                # High-cardinality values must not exhaust label pools
                # before the later crew, roster and quality collections.
                if k not in {"source_hash", "availability_id", "soi", "native_id", "label"}:
                    value[k] = self.share(v)
        elif type(value) is list:
            for i, v in enumerate(value):
                value[i] = self.share(v)
        return value

    def __call__(self, path, batch):
        # Always validate the complete batch, even on repeated values. The
        # declared wire types reject bool-as-int and freeze nested containers
        # before either structured key is compared.
        typed = self.readers[path](batch)
        name = path[-1]
        if isinstance(typed, tuple):
            self.values.setdefault(name, []).extend(typed)
        else:
            values = self.values.setdefault(name, {})
            for ident, row in typed.items():
                if ident in values:
                    raise SqlError(_REBUILD)
                values[self.strings.string(ident)] = row

    def finish_collection(self, path, empty):
        self.labels.clear()
        self.windows.clear()
        self.counts.clear()
        if path == ("census", "jobs"):
            # _validate checks the ordered lines, identity uniqueness and
            # dispositions over these rows before _census consumes them.
            return self.values.pop("jobs")
        return empty

    def _take(self, name):
        value = self.values.pop(name)
        return tuple(value) if type(value) is list else frozen(value)

    def sections(self, data, policy):
        # Require even an empty collection to have passed its type check.
        expected = {path[-1] for path in self.paths if path[0] == "sections"}
        if self.values.keys() != expected or data["pools"]["book"].keys() != {
            "pool_rows",
            "member_rows",
        }:
            raise SqlError(_REBUILD)
        take = self._take
        facts = data["qualifications"]
        inspections = data["quality"]["inspections"]
        economics = _convert(data["economics"], tuple[AircraftEconomics, ...], True)
        return frozen(
            {
                "graph": _Graph(take("edges"), take("release_milestones"), take("rework_links")),
                "phases": take("phases"),
                "inspections": _Inspections(
                    take("triggers"), _convert(inspections["buyoff_minutes"], Mapping[str, int], True)
                ),
                "durations": _Durations(
                    take("estimates"),
                    _indexed(((line, soi), row) for line, soi, row in take("progress")),
                ),
                "qualifications": _Qualifications(
                    take("requirements"),
                    take("holdings"),
                    _convert(facts["inspector"], RequirementBundle, True),
                    _convert(facts["date_timezone"], str, True),
                ),
                "parts": _Parts(take("shortages")),
                "workforce": _Workforce(take("people"), take("locked_duty")),
                "pools": _Pools(
                    PoolBook(take("pool_rows"), take("member_rows")),
                    _convert(data["pools"]["support"], VirtualSupport, True),
                ),
                "calendars": _calendars(data["calendars"], policy),
                "cs_facts": _stations(data["cs_facts"]),
                "economics": _indexed((item.line, item) for item in economics),
                "incumbent": _checked_heads(data["incumbent"]),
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
        stored, body, manifest_sha, batches = _verified(services, snapshot_id)
        census = _census(body, batches)
        hydrate = batches.sections if batches is not None else _sections
        sections = hydrate(body["sections"], services.policies.planning)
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
