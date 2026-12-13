"""Resolve sourced inspection requirements, independent counts and located hold allocations."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from focus.contracts.runs import DurationEstimate, EvidenceRef, Unavailable
from focus.data.graph_types import Diagnostic, Evidence
from focus.data.readiness import DispositionBook
from focus.data.scope import Census
from focus.data.source_values import SourceValueError, canonical_value
from focus.policy import Policy, PolicyError, PolicyValue

BUYOFF_KINDS = (
    ("MANUFACTURING_INSP", "MANUFACTURING"),
    ("QUALITY_INSP", "QUALITY"),
    ("CC_INSP", "CC"),
    ("ODAUNITMEMBER_INSP", "ODAUNITMEMBER"),
    ("PARTNER_QT_INSP", "PARTNER_QT"),
)
_FINAL = "FINAL_QUALITY_INSP"
_IP = "IN_PROCESS_QUALITY_INSP"
_COUNTS = (_FINAL, _IP, *(key for key, _ in BUYOFF_KINDS))
_CHECK_COUNTS = tuple(key.replace("_INSP", "_INSPECTIONS") for key in _COUNTS)
_EMPTY = MappingProxyType({})


@dataclass(frozen=True, slots=True)
class Hold:
    sequence: int
    after_work_minutes: int
    inspector_minutes: int
    evidence: str


@dataclass(frozen=True, slots=True)
class InspectionTrigger:
    job_id: str
    has_buyoff_row: bool
    final_required: bool
    ip_required: bool
    other_buyoffs: tuple[str, ...]
    ip_holds: tuple[Hold, ...]
    ip_hold_status: str | None
    raw_counts: Mapping[str, int | None]
    evidence: tuple[EvidenceRef, ...]


@dataclass(frozen=True, slots=True)
class PhaseSpec:
    kind: str
    minutes: int
    label: str
    parallel: bool = False
    buyoff_kind: str | None = None
    hold: Hold | None = None


def hold_location_source(policy: Policy) -> PolicyValue:
    return policy.raw("qa.hold_location_source")


def final_minutes(policy: Policy) -> int:
    return policy.int("qa.final_minutes")


def ip_minutes(policy: Policy) -> int:
    return policy.int("qa.total_ip_minutes")


def other_buyoff_minutes(policy: Policy) -> int:
    return policy.int("qa.other_buyoff_minutes")


def crew_during_ip(policy: Policy) -> str:
    mode = policy.str("qa.crew_during_ip")
    if mode not in ("WAIT", "RELEASE"):
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "qa.crew_during_ip")
    return mode


def includes_inspection_minutes(policy: Policy) -> bool:
    return policy.bool("qa.standard_includes_inspection_minutes")


def embedded_minutes(ip_required: bool, final_required: bool, basis: str, policy: Policy) -> int:
    if basis != "FLOW_CRITICAL_MINUTES" or not includes_inspection_minutes(policy):
        return 0
    return (ip_minutes(policy) if ip_required else 0) + (final_minutes(policy) if final_required else 0)


class _Observations(dict):
    """Keep original ordinals alongside a compact per-job lookup, including disputed facts."""

    def __init__(self):
        super().__init__()
        self.refs = defaultdict(list)
        self.rejected_minutes = defaultdict(list)


def _positive(value):
    return type(value) is int and 0 < value < 2**31


def _other(row):
    return tuple(kind for field, kind in BUYOFF_KINDS if _positive(row.get(field)))


def _classification(row, cache):
    """Reuse common immutable count vectors within a cut. Evidence remains per job."""
    if row is None:
        return _EMPTY, False, False, ()
    counts = tuple(v if type(v := row.get(key)) is int else None for key in _COUNTS)
    if counts in cache:
        return cache[counts]
    raw = MappingProxyType(dict(zip(_COUNTS, counts, strict=True)))
    facts = raw, _positive(raw[_FINAL]), _positive(raw[_IP]), _other(raw)
    if len(cache) < 1024:
        cache[counts] = facts
    return facts


def required_kinds(buyoffs: Mapping[str, Mapping]) -> set[str]:
    return {kind for row in buyoffs.values() for kind in _other(row)}


def _job(row, census, column="SHOP_ORDER_IDENTIFIER"):
    soi = row.get(column)
    if type(soi) is str:
        return census.job_index.get((row.get("LINE_NUMBER"), soi))
    return None


def _same(a, b):
    return type(a) is type(b) and a == b


def read_buyoffs(
    rows: Iterable[Mapping],
    census: Census,
    reasons: DispositionBook,
    *,
    evidence: Evidence | None = None,
) -> tuple[dict[str, Mapping], list[Diagnostic]]:
    """Match exact aircraft/job pairs and retain only facts agreed across repeated rows."""
    result = _Observations()
    outside = Counter()
    for ordinal, row in enumerate(rows):
        job = _job(row, census)
        if job is None:
            try:
                line = canonical_value("int", row.get("LINE_NUMBER"), False)
            except SourceValueError:
                # The capture retains the rejected identity. Never guess its line.
                continue
            outside[line] += 1
            continue
        if evidence is not None:
            result.refs[job].append(evidence("buyoff_plan", ordinal))
        for key in _COUNTS:
            value = row.get(key)
            if value is not None and not (type(value) is int and 0 <= value < 2**31):
                reasons.add(
                    job, "BLOCKED", f"BUYOFF_COUNT_INVALID: {key} must be a nonnegative integer"
                )
        prior = result.get(job)
        if prior is None:
            result[job] = row
        elif prior.keys() != row.keys() or any(not _same(v, row.get(k)) for k, v in prior.items()):
            reasons.add(job, "BLOCKED", "BUYOFF_CONFLICT: repeated buyoff rows disagree")
            result[job] = {key: v if _same(v, row.get(key)) else None for key, v in prior.items()}

    missing = Counter(job.key.line for ident, job in census.by_id.items() if ident not in result)
    notes = [
        Diagnostic(
            "BUYOFF_JOB_NOT_IN_CENSUS", "LINE", None, line, f"{n} buyoff rows outside the census"
        )
        for line, n in sorted(outside.items())
    ]
    notes.extend(
        Diagnostic("BUYOFF_ROW_MISSING", "LINE", None, line, f"{n} jobs without a buyoff plan row")
        for line, n in sorted(missing.items())
    )
    return result, notes


def read_standards(
    rows: Iterable[Mapping], policy: Policy, *, required_kinds: set[str] | None = None
) -> tuple[dict[str, int], dict[str, str], list[Diagnostic]]:
    """Only an exact branch standard controls its minutes. An invalid standard is never a default."""
    valid = {}
    invalid = {}
    notes = []
    known = {kind for _, kind in BUYOFF_KINDS}
    for row in rows:
        kind = row.get("INSPECTION_TYPE")
        if (
            row.get("SCHEDULING_RELATIONSHIP") != "PARALLEL_BRANCH"
            or type(kind) is not str
            or kind not in known
        ):
            continue
        minutes = row.get("DURATION_MINUTES")
        if not _positive(minutes) or (kind in valid and valid[kind] != minutes):
            valid.pop(kind, None)
            invalid[kind] = f"BUYOFF_STANDARD_INVALID: {kind} needs one positive duration"
        elif kind not in invalid:
            valid[kind] = minutes
    for _, kind in BUYOFF_KINDS:
        if kind not in valid and kind not in invalid:
            valid[kind] = other_buyoff_minutes(policy)
            if required_kinds is None or kind in required_kinds:
                notes.append(Diagnostic("BUYOFF_STANDARD_DEFAULTED", "RUN", kind, None, kind))
    return valid, invalid, notes


def read_holds(
    rows: Iterable[Mapping], census: Census, *, evidence: Evidence | None = None
) -> dict[str, tuple[Hold, ...]]:
    """Hold sequence is an identity, not the production clock. Never infer missing positions."""
    result = _Observations()
    for ordinal, row in enumerate(rows):
        job = _job(row, census, "SOI")
        if job is None:
            continue
        if evidence is not None:
            result.refs[job].append(evidence("inspection_holds", ordinal))
        holds = result.setdefault(job, [])
        minutes = row.get("INSPECTOR_MINUTES")
        try:
            canonical_value("int", minutes, False)
            seq = canonical_value("int", row.get("SEQUENCE"), False)
            pos = canonical_value("int", row.get("AFTER_WORK_MINUTES"), False)
            label = canonical_value("nvarchar(256)", row.get("EVIDENCE_REF"))
        except SourceValueError:
            # Even a bad position contributes its sourced minutes to the first
            # allocation check. Do not fabricate a position to retain that count.
            result.rejected_minutes[job].append(minutes if type(minutes) is int else None)
            continue
        holds.append(Hold(seq, pos, minutes, label or f"hold#{ordinal}"))
    for job, entries in result.items():
        result[job] = tuple(sorted(entries, key=lambda h: (h.after_work_minutes, h.sequence)))
    return result


def _hold_check(holds, rejected, budget, estimate, performed, in_progress, final, policy):
    if not holds and not rejected:
        return "UNKNOWN_LOCATION", "in-process QA required without a sourced hold location"
    allocations = (*(h.inspector_minutes for h in holds), *rejected)
    if not all(_positive(m) for m in allocations):
        return "ALLOCATION_MISMATCH", "each hold requires positive integer inspector minutes"
    total = sum(allocations)
    if total != budget:
        return "ALLOCATION_MISMATCH", f"holds sum {total}, policy {budget}"
    positions = {h.after_work_minutes for h in holds}
    if len(positions) < len(holds):
        return "DUPLICATE_POSITION", "multiple holds at the same production minute"
    if rejected or len({h.sequence for h in holds}) != len(holds):
        return "POSITION_INVALID", "malformed or ambiguous hold record"
    if in_progress and (type(performed) is not int or performed < 0):
        return "UNKNOWN_LOCATION", "in-process QA requires sourced performed minutes"
    if not isinstance(estimate, DurationEstimate):
        return "UNKNOWN_LOCATION", "production duration unavailable to verify hold locations"
    carved = embedded_minutes(True, final, estimate.basis, policy)
    production = estimate.elapsed_minutes - carved + (performed if in_progress else 0)
    if any(not _positive(pos) or pos >= production for pos in positions):
        return "POSITION_INVALID", f"hold must be strictly inside {production} production minutes"
    return "SOURCED", None


def build_triggers(
    buyoffs: Mapping[str, Mapping],
    holds: Mapping[str, tuple[Hold, ...]],
    census: Census,
    durations: Mapping[str, DurationEstimate | Unavailable],
    policy: Policy,
    reasons: DispositionBook,
    *,
    performed: Mapping[str, int] | None = None,
    invalid_standards: Mapping[str, str] | None = None,
) -> tuple[dict[str, InspectionTrigger], list[Diagnostic]]:
    """Every census job has a trigger. Only a valid ordered allocation permits IP phases."""
    if (
        policy.str("qa.ip_allocation") != "SOURCED_HOLD_ALLOCATIONS"
        or policy.str("qa.unknown_hold_location") != "BLOCK"
    ):
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "unsupported inspection hold policy")
    budget = ip_minutes(policy)
    progress = performed or _EMPTY
    invalid_standards = invalid_standards or _EMPTY
    buyoff_refs = getattr(buyoffs, "refs", _EMPTY)
    hold_refs = getattr(holds, "refs", _EMPTY)
    rejected = getattr(holds, "rejected_minutes", _EMPTY)
    triggers = {}
    notes = []
    classifications = {}
    for job, fact in census.by_id.items():
        row = buyoffs.get(job)
        raw, final, ip, other = _classification(row, classifications)
        for kind in other:
            if kind in invalid_standards:
                reasons.add(job, "BLOCKED", invalid_standards[kind])
        locations = holds.get(job, ())
        count = len(locations) + len(rejected.get(job, ()))
        line = fact.key.line
        status = "NOT_REQUIRED" if row is not None else None
        if ip:
            status, problem = _hold_check(
                locations,
                rejected.get(job, ()),
                budget,
                durations.get(job),
                progress.get(job),
                fact.status_class == "IN_PROGRESS",
                final,
                policy,
            )
            if problem:
                reasons.add(job, "BLOCKED", f"IP_HOLD_{status}: {problem}")
            if raw[_IP] != count:
                notes.append(
                    Diagnostic(
                        "IP_HOLD_COUNT_DIFFERS",
                        "JOB",
                        job,
                        line,
                        f"Buyoff count {raw[_IP]} differs from {count} hold rows",
                    )
                )
        elif count:
            notes.append(
                Diagnostic(
                    "IP_HOLDS_WITHOUT_REQUIREMENT",
                    "JOB",
                    job,
                    line,
                    "No in-process inspection required",
                )
            )
        triggers[job] = InspectionTrigger(
            job,
            row is not None,
            final,
            ip,
            other,
            locations if ip else (),
            status,
            raw,
            (*buyoff_refs.get(job, ()), *hold_refs.get(job, ())),
        )
    return triggers, notes


def count_crosscheck(
    count_rows: Iterable[Mapping], buyoffs: Mapping[str, Mapping], census: Census
) -> list[Diagnostic]:
    """Compare final/IP to the plan and all seven counts across repeats. These are INFO only."""
    seen = {}
    mismatches = set()
    for row in count_rows:
        job = _job(row, census)
        if job is None:
            continue
        counts = tuple(row.get(key) for key in _CHECK_COUNTS)
        prior = seen.setdefault(job, counts)
        if any(not _same(a, b) for a, b in zip(prior, counts, strict=True)):
            mismatches.add(job)
        plan = buyoffs.get(job)
        if plan is not None and any(
            not _same(0 if plan.get(key) is None else plan[key], count)
            for key, count in zip((_FINAL, _IP), counts[:2], strict=True)
        ):
            mismatches.add(job)
    return [
        Diagnostic(
            "INSPECTION_COUNT_MISMATCH",
            "JOB",
            job,
            census.by_id[job].key.line,
            "Inspection counts disagree with the plan or one another",
        )
        for job in sorted(mismatches)
    ]


from focus.data.phase_plan import allocate_effort, phase_plan  # noqa: F401
