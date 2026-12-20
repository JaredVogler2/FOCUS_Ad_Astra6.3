"""Admission outcomes and readiness gaps. Later steps add facts without removing earlier reasons."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from focus.data.datasets import CaptureResult
from focus.data.scope import Census
from focus.data.source_store import ReadinessGap as Gap
from focus.policy import Policy, PolicySet

_SCOPE_ORDER = {
    name: i
    for i, name in enumerate(["RUN", "DATASET", "POLICY", "LINE", "AIRCRAFT", "TEAM", "PERSON", "JOB"])
}
_PRECEDENCE = ("VERIFIED_COMPLETE", "EXCLUDED", "QUARANTINED", "BLOCKED", "ADMITTED")
_FLAGS = ("executable_only", "conditional")


@dataclass(frozen=True, slots=True)
class GapSpec:
    scope: str
    effect: str
    disposition: str | None = None


def _catalog() -> Mapping[str, GapSpec]:
    """09 §8, maximum effects. Workforce and certification notes are stored separately."""
    catalog = {}

    def group(scope, effect, codes, disposition=None):
        for code in codes.split():
            if code in catalog:
                raise ValueError("DUPLICATE_GAP_SPEC")
            catalog[code] = GapSpec(scope, effect, disposition)

    group("RUN", "BLOCKS_EXECUTABLE", "CAPTURE_SKEW ASSIGNMENT_FEED_EMPTY")
    group("RUN", "BLOCKS_ALL_PLANS", "HORIZON_UNKNOWN", "BLOCKED")
    group("RUN", "INFO", "TEAM_INFERENCE_STALE")
    group(
        "DATASET",
        "BLOCKS_EXECUTABLE",
        "DATASET_FAILED DATASET_EMPTY_UNCERTIFIED DATASET_NOT_PROBED SOURCE_STALE SOURCE_CLOCK_UNKNOWN",
    )
    group("DATASET", "BLOCKS_ALL_PLANS", "SOURCE_TIMEZONE_POLICY_MISSING", "QUARANTINED")
    group("DATASET", "INFO", "SOURCE_ROW_INVALID")
    group(
        "POLICY",
        "BLOCKS_ALL_PLANS",
        "CS_CONVERSION_POLICY_MISSING CS_SOURCE_TIMEZONE_MISSING",
        "BLOCKED",
    )
    # Current decision inventory (P01-05). The active PolicySet supplies the
    # actual codes, classes and details, including the merged DEC-31 detail.
    group(
        "POLICY",
        "BLOCKS_EXECUTABLE",
        "OD-02 OD-03 OD-04 OD-05 OD-07 OD-08 OD-09 OD-10 OD-13 OD-15 OD-17",
    )
    group(
        "POLICY",
        "INFO",
        "DEC-11 DEC-26 DEC-31 DEC-32 DEC-33 OD-11 OD-12 OD-14 OD-16 OD-18 OD-19 OD-20 OD-21",
    )
    group(
        "LINE",
        "BLOCKS_ALL_PLANS",
        "CALENDAR_MISSING CALENDAR_GENERATION_CONFLICT CALENDAR_NO_DAYS_LEFT "
        "CS_WINDOW_GAP CS_LOAD_CONFLICT CS_ROW_CONFLICT CS_ANCHOR_UNRESOLVED CS_EARLIEST_MISSING CS_STATION_UNPARSEABLE",
        "BLOCKED",
    )
    group(
        "LINE",
        "INFO",
        "CALENDAR_HOLES CALENDAR_DAY_CONFLICT GENERATION_SELECTED_BY_POLICY CALENDAR_ENDS_BEFORE_DUE SCOPE_ADMISSION_UNKNOWN SCOPE_LINE_NOT_IN_CENSUS",
    )
    group("LINE", "BLOCKS_EXECUTABLE", "MATERIAL_SCOPE_UNRESOLVED", "executable_only")
    group(
        "JOB",
        "BLOCKS_ALL_PLANS",
        "UNKNOWN_STATUS DUPLICATE_SOURCE_KEY BAD_SOURCE_DATETIME EDGE_TYPE_UNSUPPORTED "
        "EDGE_HARDNESS_UNKNOWN EDGE_LAG_INVALID CYCLE CYCLE_SELF_EDGE CONCURRENCY_SEMANTICS_UNRESOLVED "
        "CONCURRENCY_MODE_UNADMITTED REWORK_ROOT_UNRESOLVED REWORK_CYCLE REWORK_LINK_CONFLICT",
        "QUARANTINED",
    )
    group(
        "JOB",
        "BLOCKS_ALL_PLANS",
        "TEAM_UNKNOWN STATUS_ON_HOLD STATUS_SOURCE_FAILED STATUS_UNRELEASED REWORK_CLASS_UNKNOWN "
        "STANDARD_MISSING STANDARD_INVALID STANDARD_EFFORT_UNAVAILABLE FLOW_CREW_INVALID FLOW_CONFLICT "
        "DURATION_UNAVAILABLE REMAINING_UNKNOWN REMAINING_NONPOSITIVE IP_HOLD_UNKNOWN_LOCATION "
        "IP_HOLD_ALLOCATION_MISMATCH IP_HOLD_DUPLICATE_POSITION IP_HOLD_POSITION_INVALID BUYOFF_COUNT_INVALID "
        "BUYOFF_CONFLICT BUYOFF_STANDARD_INVALID QA_RECONCILIATION_INVALID PART_RELEASE_UNKNOWN "
        "REQUIREMENTS_UNKNOWN PREDECESSOR_NOT_SCHEDULABLE",
        "BLOCKED",
    )
    group(
        "JOB",
        "BLOCKS_EXECUTABLE",
        "STATUS_FORECAST_ONLY SUPPORT_RESOURCE_UNAVAILABLE CS_DATE_SEMANTICS_UNCONFIRMED "
        "REWORK_STATUS_CONFLICT IP_HOLD_STATUS_UNKNOWN PART_NOT_RECEIVED SHORTAGE_REOPENED PREDECESSOR_NOT_EXECUTABLE",
        "executable_only",
    )
    group("JOB", "INFO", "SCOPE_EXCLUDED", "EXCLUDED")
    group("PERSON", "BLOCKS_EXECUTABLE", "WORKFORCE_CONFLICT ROSTER_SHIFT_UNDEFINED")
    group("TEAM", "BLOCKS_EXECUTABLE", "ATTENDANCE_FEED_EMPTY")
    group(
        "AIRCRAFT",
        "INFO",
        "AIRCRAFT_NOT_MAPPED NO_CURRENT_MAPPING_REVISION MULTIPLE_CURRENT_MAPPING_REVISIONS "
        "NO_SINGLE_ACTIVE_SCENARIO MULTIPLE_ACTIVE_SCENARIOS CONTRACT_ASSIGNMENT_CONFLICT TERM_VERSION_CONFLICT "
        "NO_EFFECTIVE_TERM ECON_SELECTOR_UNAVAILABLE ECON_ROW_INVALID DUE_UNKNOWN UNSUPPORTED_CURRENCY DAILY_RATE_INVALID UNSUPPORTED_CURVE "
        "RATE_TABLE_UNAVAILABLE RATE_TABLE_MISMATCH DUE_POLICY_UNSUPPORTED",
    )
    group(
        "AS_RAISED",
        "INFO",
        "EDGE_HARDNESS_DUPLICATE EDGE_TYPE_UNSUPPORTED_ADVISORY EDGE_NOT_BRIDGEABLE "
        "REWORK_CHILD_NOT_IN_CENSUS ROOT_CLOSURE_REOPENED SEQUENCE_VIOLATION IN_PROGRESS_CONTINUATION_HOLD "
        "IN_PROGRESS_CLOSURE_HOLD WORK_PROGRESS_NOT_IN_WORK BUYOFF_JOB_NOT_IN_CENSUS BUYOFF_ROW_MISSING "
        "BUYOFF_STANDARD_DEFAULTED INSPECTION_COUNT_MISMATCH IP_HOLDS_WITHOUT_REQUIREMENT "
        "IP_HOLD_COUNT_DIFFERS QA_MINUTES_CARVED PART_EVENT_RECORD_UNKNOWN PART_EVENT_UNKNOWN "
        "PART_REOPEN_WITHOUT_RECEIPT CARRY_IN_UNAVAILABLE MAPPING_ROWCOUNT_MISMATCH CAP_FIELD_NOT_APPLIED "
        "MODEL_RATE_ESTIMATE DIRECT_OPERATOR_RATE ASSUMED_PLANNING_TERM TERM_AUTHORITY_UNPROVEN CHECKPOINT_SEQUENCE_CONFLICT ACT_START_MISSING",
    )
    return MappingProxyType(catalog)


GAP_CATALOG = _catalog()


def gap_detail(text: str) -> str:
    """Fit display text in ReadinessGap.Detail nvarchar(400). Keep evidence and keys intact."""
    if len(text) <= 200:  # Even supplementary characters use at most two UTF-16 units.
        return text
    encoded = text[:401].encode("utf-16-le")
    if len(encoded) <= 800:
        return text
    # Reserve one unit for the ellipsis. Only a split surrogate pair can be incomplete.
    return encoded[:798].decode("utf-16-le", errors="ignore") + "…"


class DispositionBook(Mapping[str, str]):
    """One current disposition per transport ID, with sparse insertion-ordered sets of reasons."""

    __slots__ = ("_final", "_reasons", "_sealed", "census")

    def __setattr__(self, name, value):
        if getattr(self, "_sealed", False):
            raise AttributeError("ADMISSION_SEALED")
        object.__setattr__(self, name, value)

    def __delattr__(self, name):
        raise AttributeError("ADMISSION_SEALED")

    def __init__(self, census: Census):
        self.census = census
        self._final = {ident: job.disposition for ident, job in census.by_id.items()}
        self._reasons: dict[str, dict[str, dict[str, None]]] = {}
        self._sealed = False
        for ident, job in census.by_id.items():
            for reason in job.reasons:
                kind = GAP_CATALOG.get(reason.partition(":")[0])
                disposition = (
                    kind.disposition if kind and kind.disposition in _PRECEDENCE else job.disposition
                )
                self.add(ident, disposition, reason)
            for reason in job.executable_only:
                self.flag_executable_only(ident, reason)

    @classmethod
    def from_census(cls, census: Census) -> DispositionBook:
        return cls(census)

    def __getitem__(self, job: str) -> str:
        return self._final[job]

    def __len__(self):
        return len(self._final)

    def __iter__(self) -> Iterator[str]:
        return iter(self._final)

    @property
    def sealed(self) -> bool:
        return self._sealed

    def seal(self):
        if self._sealed:
            return
        # Detach all pre-seal aliases. Keep insertion order, including independent flags.
        self._final = MappingProxyType(dict(self._final))
        self._reasons = MappingProxyType(
            {
                job: MappingProxyType({kind: tuple(group) for kind, group in groups.items()})
                for job, groups in self._reasons.items()
            }
        )
        self._sealed = True

    def _record(self, job, kind, reason):
        if self._sealed:
            raise ValueError("ADMISSION_SEALED")
        if job not in self._final:
            raise KeyError("JOB_NOT_IN_CENSUS")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("MISSING_DISPOSITION_REASON")
        reasons = self._reasons.setdefault(job, {}).setdefault(kind, {})
        if reason in reasons:
            return False
        reasons[reason] = None
        return True

    def add(self, job: str, disposition: str, reason: str) -> bool:
        if disposition not in _PRECEDENCE:
            raise ValueError("INVALID_DISPOSITION")
        added = self._record(job, disposition, reason)
        if _PRECEDENCE.index(disposition) < _PRECEDENCE.index(self._final[job]):
            self._final[job] = disposition
        return added

    def flag_executable_only(self, job: str, reason: str) -> bool:
        return self._record(job, "executable_only", reason)

    def flag_conditional(self, job: str, reason: str) -> bool:
        return self._record(job, "conditional", reason)

    def final(self, job: str) -> str:
        return self._final[job]

    def reasons(self, job: str, kind: str | None = None) -> tuple[str, ...]:
        grouped = self._reasons.get(job)
        if not grouped:
            return ()
        if kind:
            return tuple(grouped.get(kind, ()))
        return tuple(reason for group in _PRECEDENCE for reason in grouped.get(group, ()))

    @staticmethod
    def _blocked(groups) -> bool:
        return "QUARANTINED" in groups or "EXCLUDED" in groups or "BLOCKED" in groups

    def unschedulable(self, job: str) -> bool:
        return self._blocked(self._reasons.get(job, ()))

    def dependency_state(self, job: str) -> tuple[bool, bool, bool]:
        """Read current blocking, executable-only and conditional flags together."""
        groups = self._reasons.get(job, ())
        return self._blocked(groups), "executable_only" in groups, "conditional" in groups

    def executable_only_any(self, job: str) -> bool:
        return "executable_only" in self._reasons.get(job, {})

    def conditional_any(self, job: str) -> bool:
        return "conditional" in self._reasons.get(job, {})

    def job_gaps(self) -> Iterator[Gap]:
        for ident, groups in self._reasons.items():
            line = self.census.by_id[ident].key.line
            emitted = set()
            for kind in (*_PRECEDENCE, *_FLAGS):
                for reason in groups.get(kind, ()):
                    if reason in emitted:
                        continue
                    emitted.add(reason)
                    code, _, detail = reason.partition(":")
                    spec = GAP_CATALOG.get(code)
                    if spec and spec.scope not in ("JOB", "AS_RAISED"):
                        continue  # The originating step records that occurrence at its own scope.
                    if spec:
                        effect = spec.effect
                    elif kind == "conditional":
                        effect = "CONDITIONAL"
                    elif kind == "executable_only":
                        effect = "BLOCKS_EXECUTABLE"
                    else:
                        effect = "BLOCKS_ALL_PLANS"
                    yield Gap(
                        code,
                        "JOB",
                        effect,
                        gap_detail(detail.strip() or code),
                        line=line,
                        entity_key=ident,
                    )


def open_decision_gaps(policy_set: PolicySet, mode: str) -> list[Gap]:
    if mode.upper() == "FIXTURE":
        return []
    if mode.upper() != "LIVE":
        raise ValueError("INVALID_ADMISSION_MODE")
    return [
        Gap(g.code, g.scope, g.effect, g.detail, decision_ref=g.decision_ref)
        for g in policy_set.live_gaps()
    ]


def dataset_effect(name: str, policy: Policy | None, default: str = "BLOCKS_EXECUTABLE") -> str:
    """Only the attendance feed becomes advisory during roster-based pre-shift planning."""
    if name == "attendance_shift" and policy is not None:
        from focus.data.workforce import requires_attendance

        if not requires_attendance(policy):
            return "INFO"
    return default


def dataset_status_gaps(
    captures: Mapping[str, CaptureResult], policy: Policy | None = None
) -> list[Gap]:
    gaps = []
    for name, capture in captures.items():
        if capture.status == "ROWS":
            continue
        if capture.status == "CERTIFIED_EMPTY":
            # Legacy pools report empty days by team when presence is required.
            if name == "attendance_shift" and dataset_effect(name, policy) == "INFO":
                gaps.append(
                    Gap(
                        "ATTENDANCE_FEED_EMPTY",
                        "DATASET",
                        "INFO",
                        "No attendance rows at the cut. Planning uses rostered assignments.",
                        dataset=name,
                    )
                )
            continue
        code = "DATASET_" + capture.status
        gaps.append(
            Gap(
                code,
                "DATASET",
                dataset_effect(name, policy, GAP_CATALOG[code].effect),
                f"{name}: {capture.error_code or capture.status}",
                dataset=name,
            )
        )
    return gaps


def row_invalid_gaps(captures: Mapping[str, CaptureResult]) -> list[Gap]:
    return [
        Gap(
            "SOURCE_ROW_INVALID",
            "DATASET",
            "INFO",
            f"{name} ordinal {issue['ordinal']} column {issue['column']} {issue['code']}",
            dataset=name,
        )
        for name, capture in captures.items()
        for issue in capture.errors
    ]


def sequence(gaps: Iterable[Gap]) -> list[Gap]:
    """Sources.put_gaps persists this order with one-based GapSeq, including repeated occurrences."""
    return sorted(
        gaps,
        key=lambda g: (
            _SCOPE_ORDER[g.scope],
            g.code,
            g.dataset or "",
            g.line if g.line is not None else -(2**31) - 1,
            g.entity_key or "",
            g.detail,
            g.decision_ref or "",
            g.effect,
        ),
    )
