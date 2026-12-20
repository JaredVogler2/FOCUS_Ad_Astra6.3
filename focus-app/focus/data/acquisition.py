"""One immutable source cut. No head can move until stored inputs and projections verify."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from contextlib import ExitStack, nullcontext
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from time import perf_counter_ns

from focus import frame_kernel
from focus.calendar import site_timezone
from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import Settings
from focus.contracts.runs import SourceRun
from focus.data import dense_snapshot, freshness, gap_writer, graph_template, sql_capture
from focus.data.capture_journal import persist, read_inputs, read_journal
from focus.data.datasets import (
    REGISTRY,
    CaptureResult,
    FixtureDatasetReader,
    SqlDatasetReader,
    _expected,
    _finish,
    _fixture_order,
    _Rows,
    reference_query,
)
from focus.data.fixture_store import FixtureStore
from focus.data.projections import projection_manifest, projection_rows
from focus.data.registry import DERIVED_SOURCES
from focus.data.scope import CensusError
from focus.data.snapshot_builder import (
    AdmissionContext,
    AdmissionError,
    _admit_readback,
    _OwnedReadback,
    build_snapshot,
    restore_admission_inputs,
)
from focus.data.source_store import Sources
from focus.data.source_values import canonical_row
from focus.data.sourcetime import SourceTimeError, TimezonePolicy, parse_datetime
from focus.data.sql import SqlError, landing_snapshot_transaction
from focus.data.sql_store import SqlStore
from focus.data.team_inference import produce_team_inference
from focus.ids import digest_id
from focus.policy import PolicySet
from focus.timebase import as_utc

type StageReceipt = Mapping[str, object]


@dataclass(frozen=True)
class AcquireRequest:
    mode: str
    scope: str
    cutoff_utc: datetime | None
    idempotency_key: str
    stage_receipt_path: Path | None = None
    scenario: str = "manufacturing_demo"
    code_ref: str = "fixture-v1"
    expected_stage_receipt_sha: str | None = None
    require_bound_replay: bool = False


@dataclass(frozen=True)
class AcquireResult:
    run_id: str
    status: str
    outcome: str
    replayed: bool
    snapshot_id: str | None = None
    head_moved: bool = False
    head_version: int | None = None
    reject_code: str | None = None
    reject_detail: str | None = None
    gaps_summary: Mapping[str, int] = field(default_factory=dict)
    timings_ms: Mapping[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Dependencies:
    settings: Settings
    policy_set: PolicySet
    repo: Sources
    snapshots: object
    reader: object | None = None
    protected_ref: Callable[[str], bool] | None = None
    timing_callback: Callable[[str, int], None] | None = None
    # Optional substage observations are never added to the sealed manifest.
    admission_observer: Callable[[str, int], None] | None = None

    @property
    def policy(self):
        return self.policy_set.planning


@dataclass
class RunHandle:
    run: SourceRun
    replayed: bool
    deps: Dependencies
    scenario: str
    tz: TimezonePolicy | None = None
    statuses: dict[str, str] = field(default_factory=dict)
    connection: object | None = None

    @property
    def run_id(self):
        return self.run.id

    @property
    def cutoff_utc(self):
        return self.run.cutoff

    @property
    def scope_key(self):
        return self.run.scope

    @property
    def mode(self):
        return self.run.mode

    _input_cache: dict[str, CaptureResult] = field(default_factory=dict, repr=False)

    def read_capture(self, name):
        if name not in self.statuses:
            raise SqlError("DATASET_READBACK_MISSING")
        if name not in self._input_cache:
            self._input_cache.update(read_inputs(self.run, self.deps.repo, {name}))
        return self._input_cache[name]

    def capture_status(self, dataset):
        return self.statuses.get(dataset, "NOT_PROBED")


@dataclass(frozen=True)
class DerivedCapture:
    status: str
    data: tuple = ()
    receipt: Mapping = field(default_factory=dict)
    detail: str | None = None

    @classmethod
    def rows(cls, rows, receipt):
        values = tuple(rows)
        return cls("ROWS" if values else "CERTIFIED_EMPTY", values, receipt)

    @classmethod
    def failed(cls, detail):
        return cls("FAILED", detail=detail)

    @classmethod
    def not_probed(cls, detail):
        return cls("NOT_PROBED", detail=detail)


_DERIVED = {}


def register_derived_dataset(name, producer):
    if name not in DERIVED_SOURCES.values() or not callable(producer) or name in _DERIVED:
        raise ValueError("INVALID_DERIVED_DATASET")
    _DERIVED[name] = producer


register_derived_dataset("team_inference", produce_team_inference)


def read_stage_receipt(path) -> StageReceipt | None:
    if path is None:
        return None
    try:
        data = strict_loads(Path(path).read_bytes())
        return data if isinstance(data, dict) else None
    except (ValueError, OSError):
        return None


def begin_or_replay(request, cutoff, repo, *, deps):
    identity = digest_id("RUN", (request.scope, request.idempotency_key))
    initial = SourceRun(
        identity,
        request.scope,
        request.idempotency_key,
        request.mode.upper(),
        "CAPTURING",
        cutoff,
        repo.clock.now(),
        None,
        (),
        None,
    )
    if initial.mode == "FIXTURE":
        repo.register(deps.policy)
        repo.register(deps.policy_set.grading)
    handle = repo.begin(
        initial, policy_id=deps.policy.policy_id, code_ref=request.code_ref, actor="source"
    )
    run = repo.read_run(identity)
    if (
        handle.replayed
        and run.status == "CAPTURING"
        and repo.read_evidence(identity).code_ref != request.code_ref
    ):
        raise SqlError("IDEMPOTENCY_CONFLICT")
    return RunHandle(run, handle.replayed, deps, request.scenario)


def _from_rows(spec, at, rows, receipt, query_sha, *, ordered=False):
    records = [canonical_row(spec, row, i) for i, row in enumerate(rows)]
    result = _Rows(spec)
    for values, errors in records if ordered else _fixture_order(spec, records):
        result.add(values, errors)
    return _finish(spec, at, query_sha, receipt, result, _expected(spec), True)


def _derived(spec, handle):
    deps = handle.deps
    producer = _DERIVED.get(spec.name)
    at = deps.repo.clock.now()
    result = (
        producer(deps.repo.store, handle, deps.policy)
        if producer
        else DerivedCapture.not_probed("NO_PRODUCER")
    )
    if result.status in {"FAILED", "NOT_PROBED"}:
        return CaptureResult(
            spec.name,
            result.status,
            columns=spec.projection,
            captured_at_utc=at,
            error_code=result.detail.split(":", 1)[0] if result.detail else result.status,
            error_detail=result.detail,
        )
    return _from_rows(
        spec,
        at,
        result.data,
        result.receipt,
        content_sha256({"derived": spec.name, "algorithm": result.receipt.get("algorithm_version")}),
        ordered=True,
    )


def _fixture_rates(handle, reader):
    from hashlib import sha256

    from focus.economics.rate_table_store import RateTableStore

    if not isinstance(reader, FixtureDatasetReader):
        return {}
    store = handle.deps.repo.store
    if not isinstance(store, FixtureStore):
        return {}
    rates, customers = RateTableStore(store).active_rows(handle.scope_key)
    if not rates and not customers:
        return {}
    captures = {}
    for name, rows in (("econ_rate_table", rates), ("econ_customer_operator", customers)):
        spec = REGISTRY[name]
        captures[name] = _from_rows(
            spec,
            handle.deps.repo.clock.now(),
            rows,
            {
                "dataset": name,
                "rate_table_id": rates[0]["RateTableId"],
                "certified_empty": not rows,
                "source_timezone": "UTC",
            },
            sha256(reference_query(spec).encode()).hexdigest(),
        )
    return captures


def _capture_specs(registry):
    specs = registry.values() if isinstance(registry, Mapping) else registry
    order = {"SOURCE": 0, "LANDING": 1, "DERIVED": 2}
    return sorted(
        (s for s in specs if s.layer in order),
        key=lambda s: (s.name != "master_task_list", order[s.layer]),
    )


def capture_all(handle, readers, registry, stage, tz, *, retain_rows=True):
    """Persist each input before reading the next. SQL clocks and inference share one snapshot."""
    deps = handle.deps
    repo = deps.repo
    settings = deps.settings
    directory = settings.app_root / "fixtures" / "inputs" / handle.scenario
    entries = freshness.stage_entries(stage)
    captures = {}
    prior = (
        {item.dataset.name: strict_loads(item.receipt) for item in repo.read_datasets(handle.run_id)}
        if handle.replayed
        else {}
    )
    with ExitStack() as stack:
        if isinstance(readers, SqlDatasetReader):
            if not isinstance(repo.store, SqlStore):
                raise SqlError("SQL_NOT_CONFIGURED")
            conn = repo.store.factory.connect_reader()
            stack.callback(conn.close)
            handle.connection = stack.enter_context(landing_snapshot_transaction(conn))
        else:
            conn = None
        active = _fixture_rates(handle, readers)
        for spec in _capture_specs(registry):
            streamed = None
            try:
                if spec.layer == "DERIVED":
                    result = _derived(spec, handle)
                    # The procedure takes a SourceRun update lock. Release it before the
                    # separate persistence connection checks the same parent row.
                    if conn is not None:
                        stack.close()
                        handle.connection = None
                    handle._input_cache.clear()
                elif spec.name in active:
                    result = active[spec.name]
                elif (
                    conn is not None
                    and type(readers) is SqlDatasetReader
                    and not retain_rows
                    and handle.mode == "FIXTURE"
                    and (trial := sql_capture.current.get()) is not None
                ):
                    result, streamed = trial.capture(
                        readers, spec, conn, handle.cutoff_utc, entries.get(spec.name), tz
                    )
                elif conn is not None:
                    result = readers.capture(spec, conn, handle.cutoff_utc, entries.get(spec.name))
                else:
                    result = readers.capture(spec, directory, handle.cutoff_utc)
            except (TimeoutError, OSError):
                result = CaptureResult(
                    spec.name,
                    "FAILED",
                    captured_at_utc=repo.clock.now(),
                    columns=spec.projection,
                    error_code="SOURCE_QUERY_FAILED",
                )
            if result.dataset != spec.name:
                raise SqlError("DATASET_READBACK_INVALID")
            if spec.name in prior:
                first = prior[spec.name]
                if (
                    canonical_bytes(first["receipt"]) != canonical_bytes(result.receipt)
                    or first["error_code"] != result.error_code
                ):
                    raise SqlError("CAPTURE_RESUME_MISMATCH")
            if streamed is None:
                persist(repo, handle.run, result, deps.policy, tz)
            else:
                persist(repo, handle.run, result, deps.policy, tz, streamed=streamed)
                del streamed
            handle.statuses[spec.name] = result.status
            captures[spec.name] = result if retain_rows else (result.content_sha, result.status)
            del result
        handle.connection = None
    return captures


def readback(handle, repo):
    return read_journal(handle.run if isinstance(handle, RunHandle) else handle, repo).captures


def run_rejection(handle, captures, stage):
    return freshness.run_rejection(
        captures,
        handle.cutoff_utc,
        handle.deps.policy,
        handle.tz,
        stage,
        handle.mode,
        scope=handle.scope_key,
    )


def _reader(handle):
    deps = handle.deps
    if deps.reader is not None:
        return deps.reader
    if isinstance(deps.repo.store, SqlStore):
        return SqlDatasetReader(
            catalog=deps.repo.store.catalog, scope_key=handle.scope_key, clock=deps.repo.clock
        )
    if handle.mode != "FIXTURE":
        raise SqlError("SQL_NOT_CONFIGURED")
    return FixtureDatasetReader(
        clock=deps.repo.clock,
        site_zone=site_timezone(deps.policy),
        timezone_map=deps.settings.source_timezone_map_json,
        scope_key=handle.scope_key,
    )


def _manifest_header(handle, stage, journal, admission, snapshot):
    """Extract the remaining journal facts before building projection dictionaries."""
    skew = freshness.capture_skew_minutes(journal.captures)
    conversions = {}

    def merge(stats):
        for name, values in stats.items():
            counts = conversions.setdefault(name, {})
            for key, value in values.items():
                counts[key] = counts.get(key, 0) + value

    for capture in journal.captures.values():
        merge(capture.conversions)
    merge(handle.tz.counter.snapshot())
    merge(admission.ctx.tz.counter.snapshot())
    return skew, {
        "schema_version": 1,
        "admission_revision": admission.ctx.admission_revision,
        "incumbent": snapshot.sections["incumbent"],
        "run_id": handle.run_id,
        "scope_key": handle.scope_key,
        "mode": handle.mode,
        "cutoff_utc": handle.cutoff_utc,
        "stage_receipt_sha": content_sha256(stage) if stage else None,
        "datasets": journal.entries,
        "conversions": conversions,
        "census": {
            "lines": len(admission.census.lines),
            "rows": admission.census.rows,
            "duplicate_rows": admission.reconciliation.duplicate_rows,
            "dispositions": admission.reconciliation.counts,
        },
        "gaps": admission.gaps_summary,
        "max_capture_skew_minutes": str(skew),
    }


def _manifest(handle, header, snapshot, projections, timings, evidence=None):
    if evidence is None:
        evidence = handle.deps.repo.read_evidence(handle.run_id)
    marker = dense_snapshot.wire_encoding(snapshot.payload.raw)
    return canonical_bytes(
        {
            **header,
            "policy_id": evidence.policy_id,
            "code_ref": evidence.code_ref,
            "snapshot": {
                **({"encoding": marker} if marker is not None else {}),
                "content_sha": snapshot.content_sha,
                "projection_manifest_sha": projections.sha256,
            },
            "projection_manifest": projections,
            "timings_ms": timings,
        }
    )


def _reject(handle, code, detail=""):
    value = detail if isinstance(detail, str) else code
    handle.deps.repo.reject(handle.run_id, code, canonical_bytes({"detail": value}))
    return AcquireResult(
        handle.run_id, "REJECTED", "REJECTED", handle.replayed, reject_code=code, reject_detail=value
    )


def _promote(handle, snapshot, summary, timings):
    repo = handle.deps.repo

    def result(outcome, version):
        return AcquireResult(
            handle.run_id,
            "COMPLETE",
            outcome,
            handle.replayed,
            snapshot.id,
            outcome == "PROMOTED",
            version,
            gaps_summary=summary,
            timings_ms=timings,
        )

    if handle.mode == "FIXTURE" and handle.deps.settings.mode == "live":
        raise SqlError("FIXTURE_RUN_NOT_PROMOTABLE")
    for attempt in range(2):
        current = repo.head(handle.scope_key)
        version = current.version if current else 0
        if current and current.run_id == handle.run_id:
            return result("ALREADY_ADMITTED", version)
        if current and current.cutoff_utc > handle.cutoff_utc:
            return result("SUPERSEDED", version)
        try:
            version = repo.promote(handle.scope_key, handle.run_id, version)
            return result("PROMOTED", version)
        except SqlError as exc:
            if (
                exc.code
                not in {"SOURCE_HEAD_VERSION_CONFLICT", "SOURCE_HEAD_ONLY_MOVES_FORWARD_IN_CUTOFF_TIME"}
                or attempt
            ):
                raise
    raise SqlError("SOURCE_HEAD_VERSION_CONFLICT")


def _admit_and_publish(handle, stage, request):
    deps = handle.deps
    repo = deps.repo
    run = handle.run
    sealed = run.status == "COMPLETE"
    timings = {}
    mark = perf_counter_ns()

    def elapsed(step):
        nonlocal mark
        now = perf_counter_ns()
        timings[step] = (now - mark) // 1_000_000
        mark = now
        if deps.timing_callback is not None:
            deps.timing_callback(step, timings[step])

    if sealed:
        evidence = repo.read_evidence(run.id)
        manifest = strict_loads(evidence.manifest)
        if request.require_bound_replay:
            # A standalone acquire can share this key. Refuse an unrelated seal
            # before it can be recovered, promoted or returned as a completed step.
            if manifest["stage_receipt_sha"] != request.expected_stage_receipt_sha:
                raise SqlError("STAGE_RECEIPT_MISMATCH")
            if evidence.code_ref != request.code_ref or manifest["code_ref"] != request.code_ref:
                raise SqlError("IDEMPOTENCY_CONFLICT")
        head = repo.head(run.scope)
        if head and head.run_id == run.id:
            return AcquireResult(
                run.id,
                "COMPLETE",
                "ALREADY_ADMITTED",
                True,
                "SNP-" + manifest["snapshot"]["content_sha"],
                False,
                head.version,
                gaps_summary=manifest["gaps"],
            )
        zones = {d.name: d.source_timezone for d in run.datasets if d.source_timezone is not None}
        handle.tz = TimezonePolicy.from_settings(zones, site_timezone(deps.policy))
    else:
        if problem := freshness.stage_rejection(run.cutoff, deps.policy, stage, run.mode):
            return _reject(handle, problem.code, problem.detail)
        expected = capture_all(handle, _reader(handle), REGISTRY, stage, handle.tz, retain_rows=False)
        handle.run = run = repo.read_run(run.id)
        elapsed("capture")
    journal = read_journal(run, repo)
    # Own only the outer mapping. The journal and CaptureResults returned by
    # external readers remain usable and historical persistence is untouched.
    journal = replace(journal, captures=_OwnedReadback(journal.captures))
    captures = journal.captures
    if sealed:
        if canonical_bytes(journal.entries) != canonical_bytes(manifest["datasets"]):
            raise SqlError("SNAPSHOT_REBUILD_MISMATCH")
    else:
        if expected != {k: (v.content_sha, v.status) for k, v in captures.items()}:
            raise SqlError("DATASET_HASH_MISMATCH")
        if problem := run_rejection(handle, captures, stage):
            return _reject(handle, problem.code, problem.detail)
    elapsed("readback")
    ctx = AdmissionContext(
        run=run,
        captures=captures,
        policy=deps.policy,
        policy_set=deps.policy_set,
        settings=deps.settings,
        tz=handle.tz,
        cutoff=run.cutoff,
        mode=run.mode,
    )
    if sealed:
        restore_admission_inputs(ctx, manifest)
    else:
        from focus.data.incumbent_store import head_references

        ctx.incumbent_references = head_references(repo.store, run.scope)
    trial = graph_template._source_trial.get()
    if trial is not None and (
        sealed
        or handle.replayed
        or run.mode != "FIXTURE"
        or deps.settings.mode != "fixture"
        or deps.settings.role != "source"
    ):
        raise SqlError("ROLE_MISMATCH")
    # The current, independently checked journal owns the ordinals. Replays
    # outside this initial admission always compile the reference graph.
    with trial.admit(ctx) if trial is not None else nullcontext():
        admission = _admit_readback(ctx, deps.admission_observer)
    if not admission.reconciliation.ok:
        raise AdmissionError("CENSUS_NOT_RECONCILED")
    elapsed("admission")
    # Do not seal a cut the target snapshot repository cannot persist.
    # Only explicit synthetic trials install a kernel. Never use its JSON
    # writer for sealed replay, the pre-insert check or stored readback.
    writer = (
        frame_kernel.initial_writer
        if not sealed and run.mode == "FIXTURE" and deps.settings.mode == "fixture"
        else nullcontext
    )
    # With the worker holding the source lock, preparation must stay off SQL.
    # Read the run evidence first. Prior cuts retain their exact replay checks.
    concurrent = (
        gap_writer.enabled()
        and not sealed
        and not handle.replayed
        and run.mode == "FIXTURE"
        and deps.settings.mode == "fixture"
        and isinstance(repo.store, SqlStore)
    )
    if concurrent:
        pending = admission.gaps
        evidence = repo.read_evidence(run.id)
        transaction = gap_writer.pending_seal(repo, run.id, pending)
    else:
        transaction = nullcontext()
    with transaction as deliver:
        with writer():
            snapshot = build_snapshot(admission, max_bytes=deps.snapshots.limit)
        elapsed("snapshot")
        if not sealed:
            skew, header = _manifest_header(handle, stage, journal, admission, snapshot)
        # The typed snapshot now carries all evidence needed outside the manifest.
        # Do not hold per-row capture dictionaries alongside all projected rows.
        del journal, captures, ctx, admission
        rows = projection_rows(snapshot)
        with writer():
            projections = projection_manifest(rows)
        elapsed("projection_rows")
        if sealed:
            if (
                manifest["snapshot"]["content_sha"] != snapshot.content_sha
                or manifest["snapshot"]["projection_manifest_sha"] != projections.sha256
                or tuple(repo.read_gaps(run.id)) != tuple(snapshot.gaps)
            ):
                raise SqlError("SNAPSHOT_REBUILD_MISMATCH")
        else:
            if deliver is None:
                repo.put_gaps(run.id, snapshot.gaps)
                raw = _manifest(handle, header, snapshot, projections, timings)
                repo.complete(run.id, raw, skew)
            else:
                if snapshot.gaps is not pending:
                    raise SqlError("SNAPSHOT_REBUILD_MISMATCH")
                deliver(_manifest(handle, header, snapshot, projections, timings, evidence), skew)
    if not sealed:
        elapsed("complete")
    if not sealed or deps.snapshots.for_run(run.id) is None:
        deps.snapshots.insert_with_projections(snapshot, rows, projections)
    del rows
    elapsed("store_snapshot")
    deps.snapshots.verify(snapshot.id, projections)
    elapsed("verify")
    result = _promote(handle, snapshot, snapshot.gaps_summary, timings)
    if trial is not None:
        trial.promoted(result)
    return result


def acquire_admit(request: AcquireRequest, deps: Dependencies) -> AcquireResult:
    live = request.mode.upper() == "LIVE"
    if live and not (deps.protected_ref and deps.protected_ref(request.code_ref)):
        raise SqlError("UNPROTECTED_CODE_REF")
    if request.mode.lower() != deps.settings.mode or request.scope != deps.settings.scope_key:
        raise SqlError("SCOPE_MISMATCH")
    if not re.fullmatch("[A-Za-z0-9_-]+", request.scenario):
        raise SqlError("INVALID_SCENARIO")
    stage = read_stage_receipt(request.stage_receipt_path)
    # Compare the exact object used for capture before opening a run. A file can
    # change between pipeline registration and the worker reading its inputs.
    if request.expected_stage_receipt_sha is not None:
        if stage is None:
            raise SqlError("STAGE_RECEIPT_MISSING")
        if content_sha256(stage) != request.expected_stage_receipt_sha:
            raise SqlError("STAGE_RECEIPT_MISMATCH")
    instant = request.cutoff_utc or (deps.repo.clock.now() if live else FIXTURE_CLOCK.now())
    if live and stage:
        try:
            instant = as_utc(parse_datetime(stage["extraction_instant_utc"]))
        except (ValueError, KeyError):
            stage = None
    handle = begin_or_replay(request, as_utc(instant), deps.repo, deps=deps)
    if handle.run.status == "REJECTED":
        previous = deps.repo.read_evidence(handle.run_id)
        return AcquireResult(
            handle.run_id,
            "REJECTED",
            "REJECTED",
            True,
            reject_code=previous.reject_code,
            reject_detail=strict_loads(previous.reject_detail)["detail"],
        )
    try:
        if handle.run.status == "CAPTURING":
            zone = site_timezone(deps.policy)
            handle.tz = TimezonePolicy.from_settings(
                deps.settings.source_timezone_map_json, zone, None if live else zone
            )
            if request.cutoff_utc and handle.cutoff_utc != as_utc(request.cutoff_utc):
                return _reject(handle, "CUTOFF_MISMATCH", "requested cutoff differs from extraction")
        return _admit_and_publish(handle, stage, request)
    except (AdmissionError, CensusError, SourceTimeError, SqlError) as exc:
        # A seal may have succeeded just before a later failure. Never undo it.
        if deps.repo.read_run(handle.run_id).status == "CAPTURING":
            detail = (
                exc.detail
                if isinstance(exc, AdmissionError) and exc.code == "SNAPSHOT_INVARIANT_FAILED"
                else getattr(exc, "entry", exc.code)
            )
            failure = _reject(handle, exc.code, detail)
            if exc.code not in {"SQL_UNAVAILABLE", "REPOSITORY_UNAVAILABLE"}:
                return failure
        raise


def admission_limits(policy):
    return policy.int("admission.max_capture_skew_minutes"), policy.bool(
        "admission.live_requires_stage_receipt"
    )
