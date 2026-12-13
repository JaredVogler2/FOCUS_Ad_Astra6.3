"""Job certification census, exact requirement provenance and cut-minute comparison notes."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from functools import lru_cache
from types import MappingProxyType
from typing import TYPE_CHECKING

from focus.calendar import site_timezone
from focus.codec import canonical_bytes, content_sha256
from focus.contracts.runs import EvidenceRef, RequirementBundle
from focus.data.datasets import CaptureResult
from focus.data.freshness import _clock_policy
from focus.data.holdings import (
    DateParse,
    Holding,
    RevocationWindow,
    build_holdings,
    build_revocations,
    indexed_rows,
    is_holdable,
    map_status,
    parse_cert_date,
    synthetic_holdings,
)
from focus.data.scope import Census
from focus.data.snapshot_builder import AdmissionContext, StepResult
from focus.data.sourcetime import SourceTimeError, TimezonePolicy
from focus.data.workforce import Note
from focus.ids import digest_id
from focus.policy import Policy, PolicyError
from focus.timebase import to_minute

if TYPE_CHECKING:
    from focus.eligibility import Eligibility


__all__ = [
    "CatalogEntry",
    "CensusState",
    "DateParse",
    "Holding",
    "JobRequirement",
    "QualificationsFacts",
    "QualificationsStep",
    "RequirementBundle",
    "RequirementGroup",
    "RevocationWindow",
    "build_catalog",
    "build_holdings",
    "build_requirements",
    "build_revocations",
    "bundle_id",
    "bundle_with_count",
    "canonical_text",
    "census_code",
    "cert_id",
    "evidence_ref",
    "holding_policy",
    "inspector_bundle",
    "inspector_groups",
    "map_status",
    "matrix_label_notes",
    "parse_cert_date",
    "synthetic_holdings",
]


class CensusState(StrEnum):
    REQUIRED = "required"
    AFFIRMATIVELY_NONE = "affirmatively_none"
    UNKNOWN = "unknown"


def census_code(state: CensusState) -> str:
    return state.name


_BASIS = {
    CensusState.REQUIRED: "NEO_SOI_CERT_REQUIREMENTS+APPROVED_ALTERNATIVES",
    CensusState.AFFIRMATIVELY_NONE: "REQUIREMENT_CENSUS_AFFIRMATIVELY_NONE",
    CensusState.UNKNOWN: "NO_POSITIVE_ROWS_AND_NO_AFFIRMATIVE_CENSUS",
}


@dataclass(frozen=True, slots=True)
class RequirementGroup:
    options: tuple[str, ...]
    origin: str
    alternative_group_id: str | None = None
    approval_ref: str | None = None

    def __post_init__(self):
        if not self.options:
            raise ValueError("EMPTY_GROUP")
        if any(not c.strip() for c in self.options):
            raise ValueError("BLANK_CERT_CODE")
        if len(set(self.options)) != len(self.options):
            raise ValueError("DUPLICATE_ALTERNATIVE")
        if self.origin == "APPROVED_ALTERNATIVE":
            if self.alternative_group_id is None or not self.approval_ref:
                raise ValueError("ALTERNATIVE_UNAPPROVED")
        elif (
            self.origin not in {"POSITIVE_CODE", "QA_POLICY"}
            or self.alternative_group_id is not None
            or self.approval_ref is not None
            or (self.origin == "POSITIVE_CODE" and len(self.options) != 1)
        ):
            raise ValueError("INVALID_GROUP_ORIGIN")


@lru_cache(maxsize=8192)
def bundle_id(origin: str, groups: tuple[RequirementGroup, ...]) -> str:
    """Y06-02. Equal code lists with different authorities are distinct bundles."""
    if origin == "AFFIRMATIVELY_NONE":
        if groups:
            raise ValueError("INVALID_REQUIREMENT_BUNDLE")
    elif origin not in {"JOB_REQUIREMENT", "QA_POLICY"} or not groups:
        raise ValueError("INVALID_REQUIREMENT_BUNDLE")
    if any((g.origin == "QA_POLICY") != (origin == "QA_POLICY") for g in groups):
        raise ValueError("INVALID_GROUP_ORIGIN")
    return digest_id("BND", (origin, groups))


def cert_id(code: str) -> str:
    return digest_id("CRT", code)


@lru_cache(maxsize=8192)
def canonical_text(groups: tuple[tuple[str, ...], ...]) -> str:
    return " AND ".join("(" + " OR ".join(group) + ")" for group in groups)


@dataclass(frozen=True, slots=True)
class JobRequirement:
    job: str
    line: int
    soi: str
    state: CensusState
    bundle: RequirementBundle | None
    basis: str
    positive_rows_kept: int
    positive_rows_dropped: int
    distinct_positive_codes: int
    approved_groups: int
    unapproved_alternative_rows: int
    has_affirmative_census: bool
    census_evidence: str | None
    rework_class: str | None
    text: str | None
    groups: tuple[RequirementGroup, ...] = ()
    positive_codes: tuple[str, ...] = ()
    annotations: tuple[tuple[str, str | None, str | None], ...] = field(default=(), repr=False)

    @property
    def origin(self) -> str | None:
        if self.state is CensusState.UNKNOWN:
            return None
        return "JOB_REQUIREMENT" if self.state is CensusState.REQUIRED else "AFFIRMATIVELY_NONE"

    @property
    def bundle_id(self) -> str | None:
        return bundle_id(self.origin, self.groups) if self.origin else None


@dataclass(frozen=True, slots=True)
class CatalogEntry:
    id: str
    code: str
    cert_type: str | None
    in_requirements: bool
    in_alternatives: bool
    in_holdings: bool
    in_course_map: bool
    in_qa_policy: bool
    is_holdable: bool
    critical_process_names: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class QualificationsFacts:
    requirements: Mapping[str, JobRequirement]
    holdings: tuple[Holding, ...]
    revocations: Mapping[tuple[str, str], tuple[RevocationWindow, ...]]
    catalog: tuple[CatalogEntry, ...]
    inspector: RequirementBundle
    notes: tuple[Note, ...]
    date_timezone: str

    def required_codes(self) -> Mapping[str, frozenset[str]]:
        return MappingProxyType(
            {
                job: frozenset(code for group in req.bundle.groups for code in group)
                for job, req in self.requirements.items()
                if req.state is CensusState.REQUIRED
            }
        )


def holding_policy(policy: Policy) -> tuple[Sequence[str], str | None, Sequence[str], Sequence[str]]:
    if not policy.bool("qualifications.inclusive_expiry"):
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "qualifications.inclusive_expiry")
    return (
        policy.seq("qualifications.accepted_date_forms"),
        policy.str("qualifications.perpetual_sentinel"),
        policy.seq("qualifications.active_statuses"),
        policy.seq("qualifications.inactive_statuses"),
    )


def bundle_with_count(bundle: RequirementBundle | None, count: int) -> RequirementBundle | None:
    if bundle is None:
        return None
    if type(count) is not int or count <= 0:
        raise ValueError("CREW_DEMAND_UNAVAILABLE")
    return replace(bundle, count=count)


def inspector_groups(bundle: RequirementBundle) -> tuple[RequirementGroup, ...]:
    return tuple(RequirementGroup(group, "QA_POLICY") for group in bundle.groups)


def inspector_bundle(policy: Policy) -> RequirementBundle:
    from focus.eligibility import inspector_groups_policy

    groups = inspector_groups_policy(policy)
    if not groups or not all(groups):
        raise PolicyError("QA_BUNDLE_EMPTY", "qa.inspector_cert_groups")
    bundle = RequirementBundle(groups, "INSPECTOR", 1, CensusState.REQUIRED.value, ())
    inspector_groups(bundle)
    return bundle


@lru_cache(maxsize=256)
def _source_id(run_id: str, dataset: str) -> str:
    return digest_id("DS", (run_id, dataset))


def evidence_ref(
    capture: CaptureResult, ordinal: int, run_id: str, tz: TimezonePolicy | None
) -> EvidenceRef:
    """Link to the uncollapsed captured ordinal even when other rows were unusable."""
    row = capture.rows[ordinal]
    return _reference(capture, row, ordinal, run_id, *_evidence_clock(capture, tz))


def _evidence_clock(capture, tz):
    if tz is None:
        return None, capture.receipt.get("source_timezone")
    reader = _clock_policy(capture, tz)
    zone = reader.zone_for(capture.dataset)
    return reader, zone.key if zone is not None else None


def _reference(capture, row, ordinal, run_id, reader, zone):
    dataset = capture.dataset
    clock = None
    if row.get("SNAPSHOT_TS") is not None:
        try:
            if reader is None:
                reader = TimezonePolicy.from_settings(None, "UTC", zone)
            clock = reader.instant(dataset, "SNAPSHOT_TS", row["SNAPSHOT_TS"])
        except SourceTimeError:
            pass
    return EvidenceRef(
        _source_id(run_id, dataset),
        ordinal,
        row.get("SOURCE_REVISION"),
        capture.query_sha,
        capture.schema_sha,
        capture.content_sha,
        clock,
        zone,
        run_id,
    )


def _can_require(dataset, row):
    if dataset == "soi_cert_requirements":
        return row.get("REQ_CERT") in (None, "Y")
    if dataset == "requirement_alternatives":
        ref = row.get("APPROVAL_REF")
        return bool(ref and isinstance(ref, str) and ref.strip())
    return False


def _by_job(census, rows, dataset, invalid):
    """An unreadable positive must not silently shrink a bundle or permit a waiver."""
    index = defaultdict(list)
    if isinstance(rows, CaptureResult) and rows.status == "ROWS" and dataset != "requirement_census":
        for err in rows.errors:
            ordinal = err["ordinal"]
            row = rows.rows[ordinal]
            if type(row.get("SOI_ID")) is not str:
                continue
            job = census.job_index.get((row["LINE_NUMBER"], row["SOI_ID"]))
            if job is not None and (
                err["column"] in {"REQ_CERT", "APPROVAL_REF"} or _can_require(dataset, row)
            ):
                invalid[job, dataset].add(ordinal)
    for ordinal, row in indexed_rows(rows):
        job = census.job_index.get((row["LINE_NUMBER"], row["SOI_ID"]))
        if job is None:
            continue
        if _can_require(dataset, row) and not (row.get("CERT_CODE") or "").strip():
            invalid[job, dataset].add(ordinal)
            continue
        index[job].append((ordinal, row))
    return index


def _combined_ref(refs: dict[str, None]) -> str:
    if len(refs) == 1:
        return next(iter(refs))
    # The landing contract permits per-option approvals while S06 projects
    # only a single group reference. Keep every row's ordinal in the bundle.
    values = tuple(refs)
    text = canonical_bytes(values).decode()
    return text if len(text.encode("utf-16-le")) <= 512 else "SHA256-" + content_sha256(values)


def build_requirements(
    census: Census,
    requirement_rows,
    alternative_rows,
    census_rows,
    policy: Policy,
    *,
    run_id: str | None = None,
    tz: TimezonePolicy | None = None,
    rework_rows=(),
) -> tuple[Mapping[str, JobRequirement], tuple[Note, ...]]:
    if policy.bool("qualifications.group_by_critical_process"):
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "qualifications.group_by_critical_process")
    if policy.str("qualifications.no_cert_census_source") != "SUPPLEMENTAL_REQUIREMENT_CENSUS":
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "qualifications.no_cert_census_source")
    invalid = defaultdict(set)
    positive_rows = _by_job(census, requirement_rows, "soi_cert_requirements", invalid)
    alternatives = _by_job(census, alternative_rows, "requirement_alternatives", invalid)
    affirmative_rows = _by_job(census, census_rows, "requirement_census", invalid)
    classes = defaultdict(set)
    for _, row in indexed_rows(rework_rows):
        job = census.job_index.get((row["LINE_NUMBER"], row["CHILD_SOI"]))
        if job is not None and row.get("REWORK_CLASS") in ("NC", "PU", "CI"):
            classes[job].add(row["REWORK_CLASS"])
    result = {}
    notes = []
    unresolved = set()
    for (job, dataset), ordinals in invalid.items():
        unresolved.add(job)
        notes.append(
            Note(
                dataset,
                "SOURCE_ROW_INVALID",
                job,
                f"Unusable requirement evidence at source ordinals {sorted(ordinals)[:5]}",
                len(ordinals),
            )
        )
    # Each of the three captures has one effective zone. Resolve it on the
    # first retained ordinal only. Dropped and outside-census rows stay inert.
    clocks = {}

    def add_evidence(rows, ordinal, refs):
        if run_id is not None and isinstance(rows, CaptureResult):
            row = rows.rows[ordinal]
            key = id(rows)
            if key not in clocks:
                clocks[key] = _evidence_clock(rows, tz)
            reader, zone = clocks[key]
            refs.append(_reference(rows, row, ordinal, run_id, reader, zone))

    for job, item in census.by_id.items():
        kept = dropped = unapproved = missing = 0
        refs = []
        positive = {}
        annotations = {}
        for ordinal, row in positive_rows.pop(job, ()):
            if row.get("REQ_CERT") not in (None, "Y"):
                dropped += 1
                continue
            code = row["CERT_CODE"]
            positive[code] = None
            if row.get("CERT_TYPE") is not None or row.get("CRITICAL_PROCESS_NAME") is not None:
                annotations[code, row.get("CERT_TYPE"), row.get("CRITICAL_PROCESS_NAME")] = None
            kept += 1
            add_evidence(requirement_rows, ordinal, refs)
        approved = {}
        for ordinal, row in alternatives.pop(job, ()):
            approval = row.get("APPROVAL_REF")
            if not approval or not approval.strip():
                unapproved += 1
                continue
            codes, approvals = approved.setdefault(row["GROUP_ID"], ({}, {}))
            codes[row["CERT_CODE"]] = None
            approvals[approval] = None
            add_evidence(alternative_rows, ordinal, refs)
        affirmative = None
        for ordinal, row in affirmative_rows.pop(job, ()):
            if row["STATUS"] != "AFFIRMATIVELY_NONE":
                continue
            evidence = row.get("EVIDENCE_REF")
            if not evidence or not evidence.strip():
                missing += 1
                continue
            affirmative = affirmative or evidence
            add_evidence(census_rows, ordinal, refs)

        for dataset, code, n in (
            ("soi_cert_requirements", "REQ_CERT_NOT_Y", dropped),
            ("requirement_alternatives", "ALTERNATIVE_UNAPPROVED", unapproved),
            ("requirement_census", "CENSUS_EVIDENCE_MISSING", missing),
        ):
            if n:
                notes.append(Note(dataset, code, job, code, n))

        # S06 counts *admitted* groups and distinct codes. Preserve valid
        # raw counts, codes and metadata, but supply no partial bundle.
        if job in unresolved:
            approved.clear()
            affirmative = None
        groups = []
        replaced = set()
        for group_id in sorted(approved, key=str.encode):
            codes, approvals = approved[group_id]
            groups.append(
                RequirementGroup(
                    tuple(codes), "APPROVED_ALTERNATIVE", group_id, _combined_ref(approvals)
                )
            )
            replaced.update(codes)
        groups.extend(
            RequirementGroup((code,), "POSITIVE_CODE")
            for code in positive
            if job not in unresolved and code not in replaced
        )
        options = tuple(g.options for g in groups)
        state = (
            CensusState.REQUIRED
            if groups
            else CensusState.AFFIRMATIVELY_NONE
            if affirmative
            else CensusState.UNKNOWN
        )
        bundle = (
            None
            if state is CensusState.UNKNOWN
            else RequirementBundle(options, "MECHANIC", 0, state.value, tuple(refs))
        )
        rework = classes.get(job)
        result[job] = JobRequirement(
            job,
            item.key.line,
            item.key.native_id,
            state,
            bundle,
            _BASIS[state],
            kept,
            dropped,
            0 if job in unresolved else len(positive),
            len(approved),
            unapproved,
            affirmative is not None,
            affirmative,
            next(iter(rework)) if rework and len(rework) == 1 else None,
            canonical_text(options) if bundle else None,
            tuple(groups),
            tuple(positive),
            tuple(annotations),
        )
    return MappingProxyType(result), tuple(notes)


def build_catalog(
    requirements: Mapping[str, JobRequirement],
    holdings: Iterable[Holding],
    course_rows,
    policy: Policy,
    *,
    revocations=(),
) -> tuple[CatalogEntry, ...]:
    """Collect metadata without inferring an alternative or modifying a source code."""
    positives = set()
    alternatives = set()
    in_courses = set()
    held = {h.cert for h in holdings}
    qa = {code for group in inspector_bundle(policy).groups for code in group}
    cert_types = {}
    processes = defaultdict(set)

    def annotate(code, cert_type, process):
        if cert_type:
            cert_types.setdefault(code, cert_type)
        if process:
            processes[code].add(process)

    for requirement in requirements.values():
        positives.update(requirement.positive_codes)
        for group in requirement.groups:
            if group.origin == "APPROVED_ALTERNATIVE":
                alternatives.update(group.options)
            else:
                positives.update(group.options)
        for code, cert_type, process in requirement.annotations:
            annotate(code, cert_type, process)
    for _, row in indexed_rows(course_rows):
        code = row["CERT_CODE"]
        in_courses.add(code)
        annotate(code, row.get("CERT_TYPE"), row.get("CRITICAL_PROCESS_NAME"))
    all_codes = positives | alternatives | in_courses | held | qa | {cert for _, cert in revocations}
    return tuple(
        CatalogEntry(
            cert_id(code),
            code,
            cert_types.get(code),
            code in positives,
            code in alternatives,
            code in held,
            code in in_courses,
            code in qa,
            is_holdable(code),
            tuple(sorted(processes.get(code, ()))),
        )
        for code in sorted(all_codes, key=str.encode)
    )


def matrix_label_notes(
    matrix_rows, by_native, job_index, eligibility: Eligibility, cutoff_minute: int
) -> tuple[Note, ...]:
    """Compare producer labels to one cut-minute decision, retaining bounded examples."""
    native_ids = {
        native: person
        for (namespace, native), person in by_native.items()
        if namespace in ("BEMS", "fixture-demo")
    }
    counts = defaultdict(int)
    examples = defaultdict(list)
    for _, row in indexed_rows(matrix_rows):
        native = str(row["BEMS_ID"])
        person = native_ids.get(native)
        soi, line = row["JOB_SOI"], row["LINE_NUMBER"]
        job = job_index.get((line, soi.encode()))
        labels = (row.get("ELIGIBLE"), row.get("SUBSTITUTION"))
        req = eligibility.requirements.get(job)
        if person is None or req is None:
            key = ("ELIGIBILITY_MATRIX_UNMATCHED", labels, None)
        else:
            result = eligibility.check_bundle(person, req.bundle, cutoff_minute, cutoff_minute + 1)
            if (result.status == "allowed") == (labels[0] == "ELIGIBLE"):
                continue
            key = ("ELIGIBILITY_MATRIX_DISAGREES", labels, result.code)
        counts[key] += 1
        if len(examples[key]) < 5:
            examples[key].append(f"{native} {soi}@{line} PCT={row.get('PCT_CERTS_HELD')}")
    notes = []
    for key, count in counts.items():
        code, (label, sub), decision = key
        detail = f"{count} row(s) ELIGIBLE={label} SUBSTITUTION={sub}"
        if decision:
            detail += f" authoritative {decision}"
        detail += " e.g. " + ", ".join(examples[key])
        notes.append(Note("cert_eligibility_matrix", code, content_sha256(key), detail, count))
    return tuple(notes)


class QualificationsStep:
    name = "qualifications"
    order = 8
    requires = ("workforce",)

    def apply(self, ctx: AdmissionContext) -> StepResult:
        from focus.eligibility import Eligibility, HoldingIndex

        workforce = ctx.sections["workforce"]
        captures = ctx.captures
        policy = ctx.policy
        run_id = ctx.run.id
        requirements, job_notes = build_requirements(
            ctx.census,
            captures.get("soi_cert_requirements", ()),
            captures.get("requirement_alternatives", ()),
            captures.get("requirement_census", ()),
            policy,
            run_id=run_id,
            tz=ctx.tz,
            rework_rows=captures.get("rework_classification", ()),
        )
        incomplete = {note.entity_key for note in job_notes if note.code == "SOURCE_ROW_INVALID"}
        for job, req in requirements.items():
            if req.state is CensusState.UNKNOWN:
                detail = (
                    "unusable requirement evidence (never cert-free)"
                    if job in incomplete
                    else "no positive requirement rows and no affirmative census (never cert-free)"
                )
                ctx.book.add(job, "BLOCKED", "REQUIREMENTS_UNKNOWN: " + detail)
        notes = list(job_notes)
        native = workforce.by_native
        namespace = "fixture-demo" if ctx.mode == "FIXTURE" else "BEMS"
        revocations = build_revocations(
            captures.get("holding_events", ()),
            native,
            notes=notes,
            cutoff=ctx.cutoff,
            namespace=namespace,
        )
        holdings, holding_notes = build_holdings(
            captures.get("mechanic_certs", ()),
            native,
            revocations,
            policy,
            run_id,
            namespace=namespace,
            tz=ctx.tz,
        )
        notes.extend(holding_notes)
        catalog = build_catalog(
            requirements, holdings, captures.get("cert_course_map", ()), policy, revocations=revocations
        )
        for entry in catalog:
            if not entry.is_holdable and (
                entry.in_requirements or entry.in_alternatives or entry.in_qa_policy
            ):
                dataset = (
                    "soi_cert_requirements"
                    if entry.in_requirements
                    else "requirement_alternatives"
                    if entry.in_alternatives
                    else "qa_policy"
                )
                notes.append(Note(dataset, "CERT_CODE_TOO_LONG_TO_HOLD", entry.code))
        matrix = captures.get("cert_eligibility_matrix")
        if matrix and matrix.status == "ROWS":
            # During admission the snapshot has not yet been hashed. This
            # temporary index is local to this immutable run and discarded here.
            authority = Eligibility(
                run_id, policy.content_sha, HoldingIndex(holdings), requirements, {}
            )
            notes.extend(
                matrix_label_notes(
                    matrix, native, ctx.census.job_index, authority, to_minute(ctx.cutoff)
                )
            )
        facts = QualificationsFacts(
            requirements,
            holdings,
            revocations,
            catalog,
            inspector_bundle(policy),
            tuple(notes),
            site_timezone(policy),
        )
        return StepResult({"qualifications": facts})
