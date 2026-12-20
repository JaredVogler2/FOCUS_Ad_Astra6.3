"""All-WIP inventory. Preserve raw identities, anchors and duplicate multiplicity."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING

from focus.config import Settings
from focus.data.source_store import ReadinessGap as Gap
from focus.ids import IdCollisionError, JobKey, NativeKeyAltered
from focus.policy import Policy

type Row = Mapping[str, object]


if TYPE_CHECKING:
    from focus.data.datasets import CaptureResult


class CensusError(ValueError):
    def __init__(self, code: str, detail: object):
        self.code = code
        self.detail = detail
        super().__init__(code)


class CensusUnavailable(CensusError):
    def __init__(self, status: str):
        super().__init__("CENSUS_UNAVAILABLE", {"status": status})


class StatusClass(StrEnum):
    TERMINAL_COMPLETE = "TERMINAL_COMPLETE"
    OPEN = "OPEN"
    IN_PROGRESS = "IN_PROGRESS"
    OPEN_FORECAST_ONLY = "OPEN_FORECAST_ONLY"
    BLOCKED_HOLD = "BLOCKED_HOLD"
    BLOCKED_SOURCE = "BLOCKED_SOURCE"
    BLOCKED_UNRELEASED = "BLOCKED_UNRELEASED"
    UNKNOWN = "UNKNOWN"


_BLOCK = {
    StatusClass.BLOCKED_HOLD: "STATUS_ON_HOLD",
    StatusClass.BLOCKED_SOURCE: "STATUS_SOURCE_FAILED",
    StatusClass.BLOCKED_UNRELEASED: "STATUS_UNRELEASED",
}
_DISPOSITIONS = {"VERIFIED_COMPLETE", "EXCLUDED", "QUARANTINED", "BLOCKED", "ADMITTED"}


def classify_status(text: str | None, policy: Policy) -> StatusClass:
    if not isinstance(text, str):
        return StatusClass.UNKNOWN
    return StatusClass(policy.map("scope.status_classes").get(text, "UNKNOWN"))


@dataclass(frozen=True, slots=True)
class ScopeConfig:
    site: str
    program: str
    basis: str = "ALL_WIP"
    excluded: Mapping[int, str] = field(default_factory=dict)
    receipt_lines: frozenset[int] = frozenset()

    def __post_init__(self):
        object.__setattr__(self, "excluded", MappingProxyType(dict(self.excluded)))


def _valid_line(value):
    return type(value) is int and -(2**31) <= value < 2**31


def read_scope_receipt(
    capture: CaptureResult | None, settings: Settings
) -> tuple[ScopeConfig, list[Gap]]:
    """Only valid, unambiguous EXCLUDE rows may narrow the plan."""
    default = ScopeConfig(settings.site, settings.program)
    gaps = []
    if capture is None or capture.status != "ROWS":
        if capture is not None and capture.status == "NOT_PROBED" and settings.mode == "live":
            gaps.append(
                Gap(
                    "DATASET_NOT_PROBED",
                    "DATASET",
                    "BLOCKS_EXECUTABLE",
                    "Scope receipt was not probed",
                    "scope_receipt",
                )
            )
        return default, gaps

    site, program, basis = default.site, default.program, default.basis
    excluded = {}
    by_line = {}
    invalid = {error["ordinal"] for error in capture.errors}
    for ordinal, row in enumerate(capture.rows):
        line = row.get("LINE_NUMBER")
        if (
            ordinal in invalid
            or "LINE_NUMBER" not in row
            or (line is not None and not _valid_line(line))
        ):
            gaps.append(
                Gap(
                    "SOURCE_ROW_INVALID",
                    "DATASET",
                    "INFO",
                    f"Unusable scope receipt row {ordinal}",
                    "scope_receipt",
                )
            )
            continue
        # Replica files need the same one-row-per-line rule as the landing indexes.
        by_line[line] = None if line in by_line else row

    for line, row in by_line.items():
        if row is None:
            gaps.append(
                Gap(
                    "SOURCE_ROW_INVALID",
                    "DATASET",
                    "INFO",
                    "Duplicate scope receipt rows ignored",
                    "scope_receipt",
                    line=line,
                )
            )
        elif line is None:
            site = row.get("SITE") or site
            program = row.get("PROGRAM") or program
            basis = row.get("SCOPE_BASIS") or basis
        elif row.get("ADMISSION") == "EXCLUDE":
            excluded[line] = row.get("REASON") or "explicit scope receipt"
        elif row.get("ADMISSION") not in (None, "ADMIT"):
            gaps.append(
                Gap(
                    "SCOPE_ADMISSION_UNKNOWN",
                    "LINE",
                    "INFO",
                    "Unrecognized scope admission ignored",
                    "scope_receipt",
                    line=line,
                )
            )
    return ScopeConfig(site, program, basis, excluded, frozenset(by_line.keys() - {None})), gaps


def _bad_key(ordinal, column):
    return CensusError(
        "SOURCE_VALUE_INVALID", {"dataset": "master_task_list", "ordinal": ordinal, "column": column}
    )


def wip_lines(master_rows: Iterable[Row]) -> frozenset[int]:
    """Mirror the SQL varbinary comparison with no case or whitespace normalization."""
    lines = set()
    for ordinal, row in enumerate(master_rows):
        line = row.get("LINE_NUMBER")
        if not _valid_line(line):
            raise _bad_key(ordinal, "LINE_NUMBER")
        if row.get("SHOP_ORDER_STATUS") != "COMPLETE":
            lines.add(line)
    return frozenset(lines)


@dataclass(frozen=True, slots=True)
class CensusJob:
    key: JobKey
    job_id: str
    row_count: int
    status_class: StatusClass
    disposition: str
    reasons: tuple[str, ...]
    executable_only: tuple[str, ...] = ()
    ordinal: int | None = None
    # Preserve normalized source values. Admission converts instants using the run's recorded zone.
    status: str | None = None
    team: str | None = None
    earliest: str | None = None
    actual_start: str | None = None
    actual_complete: str | None = None
    model: str | None = None
    station: str | None = None
    customer: str | None = None
    parent_soi: str | None = None
    is_rework: bool | None = None

    @property
    def key_bytes(self) -> tuple[int, bytes]:
        return self.key.line, self.key.native_id.encode("utf-8")


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class _JobIndex(Mapping[tuple[int, bytes], str]):
    """One index for canonical UTF-8 bytes and losslessly decoded source strings."""

    _index: Mapping[tuple[int, bytes], str]

    def __init__(self, index):
        # Only the factory's newly built dictionary is passed to this private view.
        object.__setattr__(self, "_index", MappingProxyType(index))

    def __getitem__(self, key):
        line, soi = key
        if type(line) is not int:
            raise KeyError(key)
        return self._index[(line, soi.encode("utf-8") if isinstance(soi, str) else soi)]

    def __iter__(self) -> Iterator[tuple[int, bytes]]:
        return iter(self._index)

    def __len__(self):
        return len(self._index)


@dataclass(frozen=True, slots=True)
class Census:
    lines: tuple[int, ...]
    rows: int
    jobs: Mapping[JobKey, CensusJob] = field(repr=False)
    excluded: Mapping[int, str]
    duplicate_rows: int
    status_counts: Mapping[int, Mapping[str | None, int]]
    job_index: Mapping[tuple[int, bytes], str] = field(repr=False)
    by_id: Mapping[str, CensusJob] = field(repr=False)
    status_class: Mapping[str, StatusClass] = field(repr=False)
    verified_complete: frozenset[str] = field(repr=False)
    parent_of: Mapping[str, str | None] = field(repr=False)
    model_by_line: Mapping[int, str] = field(repr=False)
    gaps: tuple[Gap, ...]

    @property
    def dispositions(self) -> Mapping[JobKey, str]:
        return {key: job.disposition for key, job in self.jobs.items()}

    def job_id(self, key: JobKey) -> str:
        return self.jobs[key].job_id

    def label(self, job_id: str) -> str:
        key = self.by_id[job_id].key
        return f"{key.line}/{key.native_id}"

    def carriers_by_soi(self) -> Mapping[str, list[tuple[int, str]]]:
        carriers = defaultdict(list)
        for key, job in self.jobs.items():
            carriers[key.native_id].append((key.line, job.job_id))
        return dict(carriers)


def _job(key, count, ordinal, row, policy, excluded, invalid):
    identifier = key.transport_id
    exclusion = (f"SCOPE_EXCLUDED: {excluded[key.line]}",) if key.line in excluded else ()
    if count > 1 or invalid:
        # Neither a duplicate nor an unusable row supplies any planning facts.
        reasons = ("DUPLICATE_SOURCE_KEY",) if count > 1 else tuple(dict.fromkeys(invalid))
        return CensusJob(
            key,
            identifier,
            count,
            StatusClass.UNKNOWN,
            "EXCLUDED" if exclusion else "QUARANTINED",
            exclusion + reasons,
        )
    raw = row.get("SHOP_ORDER_STATUS")
    cls = classify_status(raw, policy)
    team = row.get("TEAM")
    if cls == StatusClass.TERMINAL_COMPLETE:
        disposition, reasons = "VERIFIED_COMPLETE", ()
    elif exclusion:
        disposition, reasons = "EXCLUDED", exclusion
    elif cls == StatusClass.UNKNOWN:
        disposition, reasons = "QUARANTINED", ("UNKNOWN_STATUS",)
    else:
        reasons = (_BLOCK[cls],) if cls in _BLOCK else ()
        if team is None:
            reasons += ("TEAM_UNKNOWN",)
        disposition = "BLOCKED" if reasons else "ADMITTED"

    flags = ("STATUS_FORECAST_ONLY",) if cls == StatusClass.OPEN_FORECAST_ONLY else ()
    return CensusJob(
        key,
        identifier,
        1,
        cls,
        disposition,
        reasons,
        flags,
        ordinal,
        raw,
        team,
        row.get("FIRST_AVAILABLE"),
        row.get("ACT_START"),
        row.get("ACT_COMP"),
        row.get("MINOR_MODEL_IDENT"),
        row.get("CURRENT_CONTROL_STATION"),
        row.get("CUSTOMER_CODE"),
        row.get("PARENT_SOI"),
        row.get("IS_REWORK"),
    )


def build_census(master_capture: CaptureResult, scope: ScopeConfig, policy: Policy) -> Census:
    """Index the entire cut without making a second copy of the source rows."""
    master = master_capture
    if master.status not in ("ROWS", "CERTIFIED_EMPTY"):
        if getattr(master, "error_code", None) == "SOURCE_VALUE_INVALID":
            raise CensusError("SOURCE_VALUE_INVALID", getattr(master, "error_detail", None))
        raise CensusUnavailable(master.status)
    if (master.status == "ROWS") != bool(master.rows):
        raise CensusUnavailable(master.status)
    if (
        policy.raw("scope.fixed_line_cap").value is not None
        or policy.str("scope.default_basis") != "ALL_WIP"
        or not policy.bool("scope.all_wip")
    ):
        raise CensusError("SCOPE_LINE_CAP_FORBIDDEN", {})
    invalid = defaultdict(list)
    for err in master.errors:
        ordinal, column = err["ordinal"], err["column"]
        if column in ("LINE_NUMBER", "SHOP_ORDER_IDENTIFIER"):
            raise _bad_key(ordinal, column)
        invalid[ordinal].append(err["code"])
    lines = wip_lines(master.rows)
    excluded = {line: reason for line, reason in scope.excluded.items() if line in lines}
    gaps = [
        Gap(
            "SCOPE_LINE_NOT_IN_CENSUS",
            "LINE",
            "INFO",
            "Scope receipt line is absent from WIP",
            "scope_receipt",
            line=line,
        )
        for line in sorted((scope.receipt_lines | scope.excluded.keys()) - lines)
    ]
    counts = {line: Counter() for line in sorted(lines)}
    first = {}
    duplicates = {}
    for ordinal, row in enumerate(master.rows):
        line = row["LINE_NUMBER"]
        if line not in lines:
            continue
        soi = row.get("SHOP_ORDER_IDENTIFIER")
        try:
            key = JobKey(scope.site, scope.program, line, soi, None, None, None, None)
        except NativeKeyAltered as exc:
            raise _bad_key(ordinal, "SHOP_ORDER_IDENTIFIER") from exc
        status = row.get("SHOP_ORDER_STATUS")
        counts[line][status if isinstance(status, str) else None] += 1
        if key in first:
            duplicates[key] = duplicates.get(key, 1) + 1
        else:
            first[key] = ordinal

    jobs = {}
    by_id = {}
    index = {}
    models = {}
    for key, ordinal in first.items():
        job = _job(
            key,
            duplicates.get(key, 1),
            ordinal,
            master.rows[ordinal],
            policy,
            excluded,
            invalid.get(ordinal),
        )
        if job.job_id in by_id:
            raise IdCollisionError(job.job_id)
        jobs[key] = job
        by_id[job.job_id] = job
        index[job.key_bytes] = job.job_id
        if job.model is not None:
            models.setdefault(key.line, job.model)
        if job.status_class == StatusClass.IN_PROGRESS and job.actual_start is None:
            gaps.append(
                Gap(
                    "ACT_START_MISSING",
                    "JOB",
                    "INFO",
                    "Work in progress without an actual start",
                    "master_task_list",
                    line=key.line,
                    entity_key=job.job_id,
                )
            )
    del first
    job_index = _JobIndex(index)
    return Census(
        lines=tuple(counts),
        rows=sum(c.total() for c in counts.values()),
        jobs=MappingProxyType(jobs),
        excluded=MappingProxyType(excluded),
        duplicate_rows=sum(n - 1 for n in duplicates.values()),
        status_counts=MappingProxyType({k: MappingProxyType(dict(v)) for k, v in counts.items()}),
        job_index=job_index,
        by_id=MappingProxyType(by_id),
        status_class=MappingProxyType({i: j.status_class for i, j in by_id.items()}),
        verified_complete=frozenset(
            i for i, j in by_id.items() if j.disposition == "VERIFIED_COMPLETE"
        ),
        parent_of=MappingProxyType(
            {
                i: job_index.get((j.key.line, j.parent_soi)) if j.parent_soi is not None else None
                for i, j in by_id.items()
            }
        ),
        model_by_line=MappingProxyType(models),
        gaps=tuple(gaps),
    )


@dataclass(frozen=True, slots=True)
class Reconciliation:
    ok: bool
    counts: Mapping[str, int]
    duplicate_rows: int
    detail: dict


def reconcile(
    census: Census, dispositions: Mapping | Iterable[tuple[JobKey | str, str]]
) -> Reconciliation:
    """Prove one final disposition per job, including n - 1 extra rows per repeated key."""
    entries = dispositions.items() if isinstance(dispositions, Mapping) else dispositions
    seen = set()
    counts = Counter()
    extra = sum(job.row_count - 1 for job in census.jobs.values())
    repeated = []
    unexpected = []
    invalid = []
    for identity, disposition in entries:
        job = census.jobs.get(identity) if isinstance(identity, JobKey) else census.by_id.get(identity)
        if job is None:
            unexpected.append(identity.transport_id if isinstance(identity, JobKey) else identity)
            continue
        if job.job_id in seen:
            repeated.append(job.job_id)
            continue
        seen.add(job.job_id)
        if not isinstance(disposition, str) or disposition not in _DISPOSITIONS:
            invalid.append(job.job_id)
        else:
            counts[disposition] += 1
    missing = sorted(census.by_id.keys() - seen) if len(seen) != len(census.by_id) else []
    detail = {
        "missing": missing,
        "unexpected": unexpected,
        "repeated": repeated,
        "invalid": invalid,
        "rows": census.rows,
        "accounted_rows": counts.total() + extra,
    }
    ok = (
        not (missing or unexpected or repeated or invalid)
        and counts.total() + extra == census.rows
        and extra == census.duplicate_rows
    )
    return Reconciliation(ok, dict(counts), extra, detail)
