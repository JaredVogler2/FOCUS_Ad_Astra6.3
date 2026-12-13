"""Same-run team labels. Production calls SQL. The pure mirror serves fixture runs."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext
from hashlib import sha256
from typing import TYPE_CHECKING

from focus.data.source_sql import revision_sort_key
from focus.data.source_values import canonical_value
from focus.data.sourcetime import parse_datetime
from focus.policy import Policy, PolicyError

if TYPE_CHECKING:
    from focus.data.acquisition import DerivedCapture, RunHandle

ALGORITHM_VERSION = "S07-plurality-v2"

type _Row = Mapping[str, object]
type _Span = tuple[datetime, datetime]


def produce_team_inference(store, run: RunHandle, policy: Policy) -> DerivedCapture:
    from focus.data.inference_producer import produce_team_inference as produce

    return produce(store, run, policy)


def inference_window(policy: Policy) -> int:
    if policy.str("workforce.inference_tie_break") != "TEAM_NAME_ASCENDING":
        raise PolicyError("POLICY_INVALID", "workforce.inference_tie_break")
    return policy.int("workforce.inference_window_days")


def _utc(value: object) -> datetime:
    """SQL datetime2 columns ending Utc are UTC even when returned naive."""
    stamp = parse_datetime(value)
    return stamp.replace(tzinfo=UTC) if stamp.tzinfo is None else stamp.astimezone(UTC)


def _nullable_utc(value: object) -> datetime | None:
    return None if value is None else _utc(value)


def _capture_time(value: datetime | None) -> str | None:
    return (
        None if value is None else _utc(value).replace(tzinfo=None).isoformat(timespec="microseconds")
    )


@dataclass(frozen=True, slots=True)
class InferenceRow:
    person_key: str
    inferred_team: str | None
    basis: str
    evidence_count: int
    total_evidence_count: int
    teamless_evidence_count: int
    effort_minutes: Decimal
    top_share: Decimal | None
    is_tie: bool
    runner_up_team: str | None
    runner_up_count: int | None
    window_start: datetime
    window_end: datetime
    first_evidence: datetime | None
    last_evidence: datetime | None
    acctg_dept_cd: str | None
    evidence_covered_through: datetime | None
    legacy_team: str | None
    legacy_source: str | None
    algorithm_version: str
    evidence_sha: str

    @classmethod
    def from_row(cls, row: _Row) -> InferenceRow:
        """Load the procedure's result set or the same columns in canonical JSON Lines."""
        share = canonical_value("decimal(9,8)", row["TopShare"])
        return cls(
            row["PersonKey"],
            row["InferredTeam"],
            row["Basis"],
            row["EvidenceCount"],
            row["TotalEvidenceCount"],
            row["TeamlessEvidenceCount"],
            Decimal(canonical_value("decimal(19,6)", row["EffortMinutes"], False)),
            None if share is None else Decimal(share),
            canonical_value("bit", row["IsTie"], False),
            row["RunnerUpTeam"],
            row["RunnerUpCount"],
            _utc(row["WindowStartUtc"]),
            _utc(row["WindowEndUtc"]),
            _nullable_utc(row["FirstEvidenceUtc"]),
            _nullable_utc(row["LastEvidenceUtc"]),
            row["AcctgDeptCd"],
            _nullable_utc(row["EvidenceCoveredThroughUtc"]),
            row["LegacyTeam"],
            row["LegacySource"],
            row["AlgorithmVersion"],
            row["EvidenceSha"],
        )

    def to_row(self) -> dict:
        """Project only the columns returned by usp_InferMechanicTeams."""
        return {
            "PersonKey": self.person_key,
            "InferredTeam": self.inferred_team,
            "Basis": self.basis,
            "EvidenceCount": self.evidence_count,
            "TotalEvidenceCount": self.total_evidence_count,
            "TeamlessEvidenceCount": self.teamless_evidence_count,
            "EffortMinutes": f"{self.effort_minutes:.6f}",
            "TopShare": None if self.top_share is None else f"{self.top_share:.8f}",
            "IsTie": self.is_tie,
            "RunnerUpTeam": self.runner_up_team,
            "RunnerUpCount": self.runner_up_count,
            "WindowStartUtc": _capture_time(self.window_start),
            "WindowEndUtc": _capture_time(self.window_end),
            "FirstEvidenceUtc": _capture_time(self.first_evidence),
            "LastEvidenceUtc": _capture_time(self.last_evidence),
            "AcctgDeptCd": self.acctg_dept_cd,
            "EvidenceCoveredThroughUtc": _capture_time(self.evidence_covered_through),
            "LegacyTeam": self.legacy_team,
            "LegacySource": self.legacy_source,
            "AlgorithmVersion": self.algorithm_version,
            "EvidenceSha": self.evidence_sha,
        }


def canonical_readback_text(rows: Sequence[InferenceRow]) -> str:
    """Reference §5.6. This is distinct from the hash of full source JSON Lines."""
    lines = []
    for row in sorted(rows, key=lambda r: r.person_key.encode()):
        share = "" if row.top_share is None else f"{row.top_share:.8f}"
        second = "" if row.runner_up_count is None else str(row.runner_up_count)
        lines.append(
            f"{row.person_key}|{row.inferred_team or ''}|{row.basis}|{row.evidence_count}|"
            f"{row.total_evidence_count}|{row.teamless_evidence_count}|{row.effort_minutes:.6f}|"
            f"{share}|{int(row.is_tie)}|{row.runner_up_team or ''}|{second}|{row.algorithm_version}"
        )
    return "\n".join(lines)


def readback_sha(rows: Sequence[InferenceRow]) -> str:
    return sha256(canonical_readback_text(rows).encode()).hexdigest()


def _label(value: str | None) -> str | None:
    # SQL LTRIM/RTRIM remove spaces only. No native key is normalized.
    return None if value is None else value.strip(" ") or None


def _clock(rows: Iterable[_Row], start: datetime, cutoff: datetime):
    latest = {}
    for row in rows:
        if _utc(row["OBSERVED_AT_UTC"]) > cutoff:
            continue
        key = row["SOURCE_EVENT_KEY"]
        rank = revision_sort_key(row["SOURCE_REVISION"])
        if key not in latest or rank > latest[key][0]:
            latest[key] = (rank, row)

    teams = defaultdict(lambda: defaultdict(list))
    teamless = Counter()
    aliases = {}
    for _, row in latest.values():
        if canonical_value("bit", row["IS_VOIDED"], False):
            continue
        on = _utc(row["START_UTC"])
        if not start <= on < cutoff:
            continue
        off = _utc(row["END_UTC"])
        if off <= on:
            raise ValueError("SOURCE_ROW_INVALID")
        person = row["PERSON_KEY"]
        # Emulate the default case-insensitive SQL guard only for detecting
        # ambiguous identities. Never join on this comparison key.
        alias = person.rstrip(" ").lower()
        if aliases.setdefault(alias, person) != person:
            raise ValueError("TEAM_INFERENCE_PERSON_KEY_AMBIGUOUS")
        team = _label(row["TEAM"])
        if team is None:
            teamless[person] += 1
        else:
            teams[person][team].append((on, off))
    return teams, teamless


def _departments(hr_rows: Iterable[_Row], refs: Iterable[_Row], local_day: date):
    mapping = {row["ACCTG_DEPT_CD"]: _label(row["PRIMARY_TEAM"]) for row in refs}
    latest = {}
    for row in hr_rows:
        effective = row["EFFDT"]
        if isinstance(effective, str):
            effective = date.fromisoformat(effective)
        if effective is not None and effective > local_day:
            continue
        key = str(row["BEMS_ID"])
        rank = effective.toordinal() if effective is not None else 0
        if key not in latest or rank > latest[key][0]:
            latest[key] = (rank, set())
        if rank == latest[key][0]:
            latest[key][1].add((row["ACCTG_DEPT_CD"], row["EMPL_STAT_CD"]))

    result = {}
    for key, (_, variants) in latest.items():
        if len(variants) == 1:
            ((dept, status),) = variants
            result[key] = dept, mapping.get(dept) if status == "A" else None
    return result


def _legacy(rows: Iterable[_Row]):
    top = {}
    for row in rows:
        key = str(row["BEMS_ID"])
        rank = -row["LABOR_RECORDS"], row["INFERRED_TEAM"].encode()
        if key not in top or rank < top[key][0]:
            top[key] = rank, row
    return {key: row for key, (_, row) in top.items()}


def _effort(spans: Sequence[_Span]) -> Decimal:
    """Union only the winning team's times and round their sum exactly once."""
    elapsed = timedelta()
    through = None
    for start, end in sorted(spans):
        if through is None or start > through:
            elapsed += end - start
        elif end > through:
            elapsed += end - through
        through = end if through is None else max(end, through)
    micros = elapsed // timedelta(microseconds=1)
    return (Decimal(micros) / 60_000_000).quantize(Decimal("0.000001"))


def _sql_timestamp(value: datetime | None) -> str | None:
    # CONVERT(varchar(30), datetime2(6), 126) omits a zero fractional part.
    return None if value is None else value.replace(tzinfo=None).isoformat() + "Z"


def _evidence_sha(fields: dict) -> str:
    # FOR JSON PATH includes nulls, keeps SELECT order and escapes forward slashes.
    raw = json.dumps(fields, ensure_ascii=False, separators=(",", ":")).replace("/", "\\/")
    return sha256(raw.encode()).hexdigest()


def reference_inference(
    observations: Iterable[_Row],
    hr_rows: Iterable[_Row],
    dept_refs: Iterable[_Row],
    legacy_rows: Iterable[_Row],
    *,
    cutoff: datetime,
    cutoff_local_date: date,
    window_days: int,
    covered_through: datetime | None,
) -> list[InferenceRow]:
    """Mirror S07-plurality-v2 on canonical captures. HR is supplied only by contract tests."""
    cutoff = _utc(cutoff)
    if type(window_days) is not int or not 1 <= window_days <= 366:
        raise ValueError("TEAM_INFERENCE_WINDOW_INVALID")
    if type(cutoff_local_date) is not date or abs((cutoff.date() - cutoff_local_date).days) > 1:
        raise ValueError("TEAM_INFERENCE_LOCAL_DATE_INVALID")
    start = cutoff - timedelta(days=window_days)
    covered = _nullable_utc(covered_through)
    teams, teamless = _clock(observations, start, cutoff)
    depts = _departments(hr_rows, dept_refs, cutoff_local_date)
    legacy = _legacy(legacy_rows)
    people = set(teams) | set(teamless) | {key for key, (_, team) in depts.items() if team}
    rows = []
    for person in sorted(people, key=str.encode):
        dept, fallback = depts.get(person, (None, None))
        previous = legacy.get(person, {})
        counts = teams.get(person)
        winner = fallback
        basis = "DEPT_FALLBACK" if fallback else "UNKNOWN"
        n = total = 0
        effort = Decimal("0.000000")
        share = second = runner = first = last = None
        if counts:
            ranked = sorted(counts, key=lambda name: (-len(counts[name]), name.encode("utf-16-be")))
            winner = ranked[0]
            basis = "LABOR_PLURALITY"
            n = len(counts[winner])
            total = sum(map(len, counts.values()))
            if len(ranked) > 1:
                runner = ranked[1]
                second = len(counts[runner])
            first = min(on for spans in counts.values() for on, _ in spans)
            last = max(off for spans in counts.values() for _, off in spans)
            with localcontext(Context(prec=38, rounding=ROUND_HALF_UP)):
                effort = _effort(counts[winner])
                share = (Decimal(n) / total).quantize(Decimal("0.00000001"))
            payload = {
                "method": "COUNT_PLURALITY;TIE=TEAM_NAME_CODE_POINT_ASC;EFFORT=OWNER_TEAM_UNION",
                "total_count": total,
                "teamless_count": teamless[person],
                "runner_up_team": runner,
                "runner_up_count": second,
                "first_evidence_utc": _sql_timestamp(first),
                "last_evidence_utc": _sql_timestamp(last),
            }
        else:
            payload = {
                "method": "DEPT_FALLBACK:FOCUS_DEPT_TEAM_SKILL_REF"
                if fallback
                else "UNKNOWN:NO_TEAM_EVIDENCE_NO_DEPARTMENT_MAPPING",
                "teamless_count": teamless[person],
            }
        payload.update(
            window_start_utc=_sql_timestamp(start),
            window_end_utc=_sql_timestamp(cutoff),
            acctg_dept_cd=dept,
            legacy_team=previous.get("INFERRED_TEAM"),
            legacy_source=previous.get("SOURCE"),
            legacy_labor_records=previous.get("LABOR_RECORDS"),
            clock_covered_through_utc=_sql_timestamp(covered),
        )
        rows.append(
            InferenceRow(
                person,
                winner,
                basis,
                n,
                total,
                teamless[person],
                effort,
                share,
                second == n,
                runner,
                second,
                start,
                cutoff,
                first,
                last,
                dept,
                covered,
                previous.get("INFERRED_TEAM"),
                previous.get("SOURCE"),
                ALGORITHM_VERSION,
                _evidence_sha(payload),
            )
        )
    return rows
