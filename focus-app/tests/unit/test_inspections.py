"""A31, A32 and A234. Exercise the source decisions before phase expansion."""

from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest

from focus.codec import content_sha256
from focus.contracts.runs import DurationEstimate, EvidenceRef, Unavailable
from focus.data.datasets import CaptureResult
from focus.data.inspections import (
    BUYOFF_KINDS,
    Hold,
    build_triggers,
    count_crosscheck,
    phase_plan,
    read_buyoffs,
    read_holds,
    read_standards,
    required_kinds,
)
from focus.data.readiness import DispositionBook
from focus.data.scope import ScopeConfig, build_census
from focus.ids import digest_id
from focus.policy import PolicyError, load_policy

ROOT = Path(__file__).resolve().parents[2]
SOI = "DEMO-1303-ROOT3"
LINE = 1303
FLOW = "FLOW_CRITICAL_MINUTES"
RUN = digest_id("RUN", ("DEMO", "inspection-source"))


@pytest.fixture(scope="module")
def policy():
    return load_policy(ROOT, "rebuild-v1")


@pytest.fixture(scope="module")
def census(policy):
    rows = tuple(
        {
            "LINE_NUMBER": line,
            "SHOP_ORDER_IDENTIFIER": soi,
            "SHOP_ORDER_STATUS": status,
            "TEAM": "PROD-A",
            "ACTUAL_START": "2026-10-26T05:00:00" if status == "IN WORK" else None,
        }
        for line, soi, status in (
            (LINE, SOI, "AVAILABLE"),
            (LINE, "started", "IN WORK"),
            (LINE, "other", "AVAILABLE"),
            (1304, SOI, "AVAILABLE"),
        )
    )
    return build_census(
        CaptureResult("master_task_list", "ROWS", rows), ScopeConfig("DEMO", "787"), policy
    )


def _estimate(policy, job, minutes=100, basis=FLOW):
    return DurationEstimate(
        job,
        minutes,
        Fraction(minutes),
        2,
        2 * minutes,
        basis,
        None,
        None,
        None,
        policy.policy_id,
        "1" * 64,
        (),
    )


def _buyoff(soi=SOI, *, ip=0, final=0, line=LINE, **fields):
    return {
        "SHOP_ORDER_IDENTIFIER": soi,
        "LINE_NUMBER": line,
        "IN_PROCESS_QUALITY_INSP": ip,
        "FINAL_QUALITY_INSP": final,
        **fields,
    }


def _hold(position, minutes, sequence=1, soi=SOI, evidence=None):
    return {
        "LINE_NUMBER": LINE,
        "SOI": soi,
        "AFTER_WORK_MINUTES": position,
        "INSPECTOR_MINUTES": minutes,
        "SEQUENCE": sequence,
        "EVIDENCE_REF": evidence,
    }


def _standard(kind, minutes=30, relation="PARALLEL_BRANCH"):
    return {"INSPECTION_TYPE": kind, "DURATION_MINUTES": minutes, "SCHEDULING_RELATIONSHIP": relation}


def _build(census, policy, rows, locations=(), *, standards=(), estimates=None, performed=None):
    book = DispositionBook(census)
    hashes = {"buyoff_plan": content_sha256(rows), "inspection_holds": content_sha256(locations)}

    def evidence(dataset, ordinal, revision=None):
        return EvidenceRef(
            digest_id("DS", (RUN, dataset)),
            ordinal,
            revision,
            "0" * 64,
            "1" * 64,
            hashes[dataset],
            None,
            "America/New_York",
            RUN,
        )

    buyoffs, notes = read_buyoffs(rows, census, book, evidence=evidence)
    minutes, invalid, warnings = read_standards(
        standards, policy, required_kinds=required_kinds(buyoffs)
    )
    holds = read_holds(locations, census, evidence=evidence)
    if estimates is None:
        estimates = {job: _estimate(policy, job) for job in census.by_id}
    triggers, issues = build_triggers(
        buyoffs, holds, census, estimates, policy, book, performed=performed, invalid_standards=invalid
    )
    assert triggers.keys() == census.by_id.keys()
    tuple(book.job_gaps())
    return triggers, minutes, book, [*notes, *warnings, *issues]


def _codes(book, job):
    return [reason.partition(":")[0] for reason in book.reasons(job, "BLOCKED")]


def test_ip_total_is_45_not_per_hold(census, policy):
    job = census.job_index[LINE, SOI]
    rows = [_buyoff(ip=2)]
    locations = [_hold(80, 25, evidence="OP-80"), _hold(40, 20, 2)]
    triggers, minutes, book, notes = _build(census, policy, rows, locations)
    trigger = triggers[job]
    assert trigger.ip_hold_status == "SOURCED" and not book.unschedulable(job)
    assert trigger.ip_holds == (Hold(2, 40, 20, "hold#1"), Hold(1, 80, 25, "OP-80"))
    assert [(r.ordinal, r.content_sha) for r in trigger.evidence] == [
        (0, content_sha256(rows)),
        (0, content_sha256(locations)),
        (1, content_sha256(locations)),
    ]
    assert not any(d.code == "IP_HOLD_COUNT_DIFFERS" for d in notes)
    phases, problems, _ = phase_plan(100, 0, FLOW, trigger, policy, minutes)
    assert not problems
    assert [p.minutes for p in phases if p.kind == "IP_QA"] == [20, 25]
    assert sum(p.minutes for p in phases if p.kind == "WORK") == 100
    assert trigger.evidence != triggers[census.job_index[1304, SOI]].evidence


def test_no_midpoint_without_location(census, policy):
    job = census.job_index[LINE, SOI]
    triggers, minutes, book, _ = _build(census, policy, [_buyoff(ip=1, final=1)])
    assert triggers[job].ip_hold_status == "UNKNOWN_LOCATION"
    assert book.unschedulable(job) and book.final(job) == "BLOCKED"
    assert _codes(book, job) == ["IP_HOLD_UNKNOWN_LOCATION"]
    assert not book.executable_only_any(job)
    phases, _, _ = phase_plan(100, 0, FLOW, triggers[job], policy, minutes)
    assert [(p.kind, p.minutes) for p in phases] == [("WORK", 100), ("FINAL_QA", 45)]


@pytest.mark.parametrize(
    "points,status",
    [
        ([(40, 45), (40, 45)], "ALLOCATION_MISMATCH"),
        ([(40, 45), (80, 45)], "ALLOCATION_MISMATCH"),
        ([(40, 45), (80, 0)], "ALLOCATION_MISMATCH"),
        ([(40, 46), (80, -1)], "ALLOCATION_MISMATCH"),
        ([(40, 20), (40, 25)], "DUPLICATE_POSITION"),
        ([(0, 20), (0, 25)], "DUPLICATE_POSITION"),
        ([(0, 45)], "POSITION_INVALID"),
        ([(100, 45)], "POSITION_INVALID"),
        ([(101, 45)], "POSITION_INVALID"),
        ([("40", 45)], "POSITION_INVALID"),
        ([(True, 45)], "POSITION_INVALID"),
        ([(40, "45")], "ALLOCATION_MISMATCH"),
        ([(40, True)], "ALLOCATION_MISMATCH"),
    ],
)
def test_hold_check_order(census, policy, points, status):
    job = census.job_index[LINE, SOI]
    locations = [_hold(p, m, i) for i, (p, m) in enumerate(points)]
    triggers, _, book, _ = _build(census, policy, [_buyoff(ip=len(points))], locations)
    assert triggers[job].ip_hold_status == status and book.unschedulable(job)
    assert len(triggers[job].evidence) == 1 + len(points)
    assert _codes(book, job) == ["IP_HOLD_" + status]


def test_repeated_hold_identity_fails_closed(census, policy):
    job = census.job_index[LINE, SOI]
    triggers, _, book, _ = _build(census, policy, [_buyoff(ip=2)], [_hold(40, 20), _hold(50, 25)])
    assert triggers[job].ip_hold_status == "POSITION_INVALID" and book.unschedulable(job)


def test_progress_and_carve_define_true_production_clock(census, policy):
    job = census.job_index[LINE, "started"]
    root = census.job_index[LINE, SOI]
    key = "qa.standard_includes_inspection_minutes"
    carved = replace(policy, values={**policy.values, key: replace(policy.raw(key), value=True)})
    estimates = {
        job: _estimate(carved, job, 130, "REMAINING_ELAPSED"),
        root: _estimate(carved, root, 190),
    }
    rows = [_buyoff("started", ip=2), _buyoff(ip=1, final=1)]
    holds = [_hold(50, 20, 1, "started"), _hold(180, 25, 2, "started"), _hold(100, 45)]
    triggers, _, book, _ = _build(census, carved, rows, holds, estimates=estimates, performed={job: 70})
    assert triggers[job].ip_hold_status == "SOURCED" and not book.unschedulable(job)
    assert _codes(book, root) == ["IP_HOLD_POSITION_INVALID"]
    triggers, _, book, _ = _build(census, carved, rows, holds, estimates=estimates)
    assert triggers[job].ip_hold_status == "UNKNOWN_LOCATION" and book.unschedulable(job)
    missing = {root: Unavailable(root, ("STANDARD_MISSING",), None)}
    triggers, _, book, _ = _build(census, carved, rows, holds, estimates=missing)
    assert triggers[root].ip_hold_status == "UNKNOWN_LOCATION" and book.unschedulable(root)


def test_buyoff_counts_and_standards(census, policy):
    job, other = census.job_index[LINE, SOI], census.job_index[LINE, "other"]
    rows = [
        _buyoff(final=2, MANUFACTURING_INSP=None, CC_INSP=0, ODAUNITMEMBER_INSP=2, PARTNER_QT_INSP=1),
        _buyoff("other", QUALITY_INSP=1, PARTNER_QT_INSP=2),
    ]
    standards = [
        _standard("ODAUNITMEMBER", 31),
        _standard("QUALITY", 0),
        _standard("PARTNER_QT ", 15),
        _standard("PARTNER_QT", 15, "PARALLEL_BRANCH "),
        _standard("FINAL", 80, "AFTER_WORK_FS"),
        _standard("IP", 70, "TOTAL_ACROSS_HOLDS"),
    ]
    triggers, minutes, book, notes = _build(census, policy, rows, standards=standards)
    trigger = triggers[job]
    assert (
        trigger.final_required and not trigger.ip_required and trigger.ip_hold_status == "NOT_REQUIRED"
    )
    assert trigger.other_buyoffs == ("ODAUNITMEMBER", "PARTNER_QT")
    assert trigger.raw_counts["MANUFACTURING_INSP"] is None and trigger.raw_counts["CC_INSP"] == 0
    assert [(d.detail, d.effect) for d in notes if d.code == "BUYOFF_STANDARD_DEFAULTED"] == [
        ("PARTNER_QT", "INFO")
    ]
    assert minutes["ODAUNITMEMBER"] == 31 and minutes["PARTNER_QT"] == 20 and "QUALITY" not in minutes
    assert _codes(book, other) == ["BUYOFF_STANDARD_INVALID"]
    assert not book.unschedulable(job)
    phases, _, _ = phase_plan(100, 0, FLOW, trigger, policy, minutes)
    assert [(p.kind, p.minutes) for p in phases] == [
        ("WORK", 100),
        ("FINAL_QA", 45),
        ("OTHER_BUYOFF", 31),
        ("OTHER_BUYOFF", 20),
    ]


@pytest.mark.parametrize("value", [-1, "1", True, 2**31])
def test_invalid_buyoff_counts_never_create_inspections(census, policy, value):
    job = census.job_index[LINE, SOI]
    triggers, _, book, _ = _build(census, policy, [_buyoff(QUALITY_INSP=value)])
    assert _codes(book, job) == ["BUYOFF_COUNT_INVALID"]
    assert not triggers[job].other_buyoffs and len(triggers[job].evidence) == 1


def test_bounded_branch_order_and_duplicate_standards(census, policy):
    job = census.job_index[LINE, SOI]
    rows = [_buyoff(**dict.fromkeys([col for col, _ in BUYOFF_KINDS], 3))]
    std = [_standard("QUALITY", 30), _standard("QUALITY", 30)]
    triggers, _, book, _ = _build(census, policy, rows, standards=std)
    assert triggers[job].other_buyoffs == (
        "MANUFACTURING",
        "QUALITY",
        "CC",
        "ODAUNITMEMBER",
        "PARTNER_QT",
    )
    assert not book.unschedulable(job)
    for bad in (15, True, "30", None, -1):
        _, minutes, book, _ = _build(census, policy, rows, standards=[*std, _standard("QUALITY", bad)])
        assert _codes(book, job) == ["BUYOFF_STANDARD_INVALID"] and "QUALITY" not in minutes


def test_missing_ignored_and_conflicting_buyoff_rows(census, policy):
    first = _buyoff(final=1, CC_INSP=1)
    job, other = census.job_index[LINE, SOI], census.job_index[1304, SOI]
    rows = [first, dict(first), _buyoff(SOI + " "), _buyoff(SOI.lower())]
    triggers, _, book, notes = _build(census, policy, rows)
    assert not book.unschedulable(job) and len(triggers[job].evidence) == 2
    assert not triggers[other].has_buyoff_row and triggers[other].ip_hold_status is None
    assert not book.unschedulable(other)
    assert [(d.code, d.line, d.detail.split()[0]) for d in notes if d.scope == "LINE"] == [
        ("BUYOFF_JOB_NOT_IN_CENSUS", LINE, "2"),
        ("BUYOFF_ROW_MISSING", LINE, "2"),
        ("BUYOFF_ROW_MISSING", 1304, "1"),
    ]
    second = _buyoff(final=2, CC_INSP=1)
    for pair in ([first, second], [second, first]):
        triggers, _, book, _ = _build(census, policy, pair)
        assert _codes(book, job) == ["BUYOFF_CONFLICT"] and not book.unschedulable(other)
        assert triggers[job].raw_counts["FINAL_QUALITY_INSP"] is None
        assert triggers[job].other_buyoffs == ("CC",) and len(triggers[job].evidence) == 2


def test_holds_without_requirement_and_count_disagreement_only_inform(census, policy):
    job, other = census.job_index[LINE, SOI], census.job_index[LINE, "other"]
    rows = [_buyoff(ip=3), _buyoff("other")]
    holds = [_hold(40, 45), _hold(60, 45, soi="other")]
    triggers, _, book, notes = _build(census, policy, rows, holds)
    assert not book.unschedulable(job) and not book.unschedulable(other)
    assert triggers[job].ip_hold_status == "SOURCED" and not triggers[other].ip_holds
    assert len(triggers[other].evidence) == 2
    assert {(d.code, d.entity_key, d.effect) for d in notes if d.scope == "JOB"} == {
        ("IP_HOLD_COUNT_DIFFERS", job, "INFO"),
        ("IP_HOLDS_WITHOUT_REQUIREMENT", other, "INFO"),
    }


def test_inspection_counts_cross_check_only(census, policy):
    job = census.job_index[LINE, SOI]
    rows = [_buyoff(final=1, ip=None)]
    buyoffs, _ = read_buyoffs(rows, census, DispositionBook(census))
    count = {
        "LINE_NUMBER": LINE,
        "SHOP_ORDER_IDENTIFIER": SOI,
        "FINAL_QUALITY_INSPECTIONS": 1,
        "IN_PROCESS_QUALITY_INSPECTIONS": 0,
        "QUALITY_INSPECTIONS": 7,
    }
    triggers, minutes, book, _ = _build(census, policy, rows)
    before = phase_plan(100, 0, FLOW, triggers[job], policy, minutes)
    assert not count_crosscheck([], buyoffs, census)
    assert not count_crosscheck([count, {**count, "LOAD_TIMESTAMP": "different"}], buyoffs, census)
    for counts in (
        [{**count, "FINAL_QUALITY_INSPECTIONS": 2}],
        [{**count, "IN_PROCESS_QUALITY_INSPECTIONS": 1}],
        [count, {**count, "QUALITY_INSPECTIONS": 8}],
        [count, {**count, "FINAL_QUALITY_INSPECTIONS": 0}, {**count, "FINAL_QUALITY_INSPECTIONS": 10}],
    ):
        (note,) = count_crosscheck(counts, buyoffs, census)
        assert (
            note.code == "INSPECTION_COUNT_MISMATCH"
            and note.effect == "INFO"
            and note.entity_key == job
        )
        assert phase_plan(100, 0, FLOW, triggers[job], policy, minutes) == before
        assert not book.unschedulable(job)


@pytest.mark.parametrize("key", ["qa.ip_allocation", "qa.unknown_hold_location"])
def test_unsupported_hold_policies_rejected(census, policy, key):
    bad = replace(policy, values={**policy.values, key: replace(policy.raw(key), value="GUESS")})
    with pytest.raises(PolicyError, match="POLICY_VALUE_FORBIDDEN"):
        _build(census, bad, [_buyoff(ip=2)])


def test_empty_feeds_and_bad_line_identities_have_no_inferred_line(census, policy):
    empty = _build(census, policy, [])
    bad = [_buyoff(line=line, final=1) for line in ("1303", True, 2**31, None)]
    triggers, minutes, book, notes = _build(census, policy, bad)
    assert empty[0] == triggers and empty[1] == minutes and empty[3] == notes
    assert [(d.code, d.line) for d in notes] == [
        ("BUYOFF_ROW_MISSING", LINE),
        ("BUYOFF_ROW_MISSING", 1304),
    ]
    assert not any(t.has_buyoff_row or t.evidence for t in triggers.values())
    assert not any(book.unschedulable(job) for job in census.by_id)


def test_malformed_position_still_contributes_to_allocation_total(census, policy):
    job = census.job_index[LINE, SOI]
    for minutes, status in ((25, "POSITION_INVALID"), (40, "ALLOCATION_MISMATCH")):
        locations = [_hold(50, 20), _hold(None, minutes, 2)]
        triggers, _, book, notes = _build(census, policy, [_buyoff(ip=2)], locations)
        assert triggers[job].ip_hold_status == status
        assert _codes(book, job) == ["IP_HOLD_" + status]
        assert not any(n.code == "IP_HOLD_COUNT_DIFFERS" for n in notes)


def test_equal_counts_share_immutable_facts_but_not_ordinals(census, policy):
    rows = [_buyoff(final=1), _buyoff(final=1, line=1304)]
    triggers, _, _, _ = _build(census, policy, rows)
    a, b = (triggers[census.job_index[line, SOI]] for line in (LINE, 1304))
    assert a.raw_counts is b.raw_counts
    assert a.evidence[0].ordinal == 0 and b.evidence[0].ordinal == 1
    with pytest.raises(TypeError):
        a.raw_counts["CC_INSP"] = 5
