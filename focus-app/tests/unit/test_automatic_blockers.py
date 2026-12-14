"""Evidence must belong to a missed unit on the frozen plan. No blanket excuses."""

from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from focus.contracts.events import FeedReceipt, ObservationRun
from focus.data.observation_store import ObservationHistory
from focus.ids import digest_id
from focus.performance import diagnostics, disruption
from tests.unit import test_disruption as d
from tests.unit.test_disruption import goal, policy

__all__ = ("goal", "policy")


def _run(*extra):
    return ObservationRun(
        d.SCOPE,
        d.LATER,
        "FIXTURE",
        tuple(
            FeedReceipt(feed, "ROWS", True, 1, 1, 0, 0, d.END, d.EVIDENCE)
            for feed in ("lifecycle_events", *extra)
        ),
    )


def _etrac(goal, policy, *, prior="wrong", current="bolt", ready=None, record=8):
    fixture = d.inputs()
    rel = digest_id("REL", ("PART", 101, 8))
    scope = (d.A.job.id, d.B.job.id)
    row = NS(
        line=101,
        record_id=8,
        used_on_job=d.A.job.id,
        item_number=current,
        scope_keys=scope,
        release_id=rel,
    )
    before = NS(
        line=101,
        record_id=record,
        used_on_job=d.A.job.id if prior == "same" else d.PRE.job.id,
        item_number="bolt",
        scope_keys=scope if prior == "same" else (d.PRE.job.id, d.B.job.id),
        release_id=rel,
    )
    fixture["snapshot"].sections["parts"] = NS(shortages=() if prior == "missing" else (before,))
    graph = NS(
        edges=tuple(d.edge(rel, target, rule="PART_RELEASE") for target in (d.A, d.B)),
        rework_links=(),
        classification_refs={},
        release_milestones=(NS(id=rel, line=101, kind="PART", ready_at=ready),),
    )
    later = NS(
        scope=d.SCOPE,
        cutoff=d.END,
        sections={"graph": graph, "parts": NS(shortages=(row,))},
        census=fixture["snapshot"].census,
    )
    return d.auto(goal, policy, ObservationHistory(), fixture=fixture, current_snapshot=later)


@pytest.mark.parametrize(
    "change",
    [
        {"prior": "missing"},
        {"prior": "same"},
        {"current": "nut"},
        {"current": None},
        {"record": 9},
        {"ready": d.START},
    ],
)
def test_late_part_or_unproven_reassignment_never_excuses(goal, policy, change):
    claims = _etrac(goal, policy, **change)
    if "ready" not in change:
        assert claims and all(c.cause == "LATE_PART" for c in claims)
    assert not disruption.automatic_links(goal, claims, d.MISSED, _run())


def test_corrected_binding_relief_is_local_and_reversible(goal, policy):
    claims = _etrac(goal, policy)
    assert len(claims) == 2
    selected = next(c for c in claims if c.units == (d.U1.id,))
    links = disruption.automatic_links(goal, claims, d.MISSED, _run())
    assert links == ((d.U1.id, selected.id),)
    facts = (replace(d.MISSED[0], approved=True), d.MISSED[1])
    item = diagnostics.shift_executability(facts, claims, (), automatic_links=links)
    assert item.loss_by_cause == {"WRONG_ETRAC_JOB": 60}
    assert not disruption.automatic_links(goal, claims, (replace(facts[0], status="EARNED"),), _run())
    assert not disruption.automatic_links(goal, claims, d.MISSED, replace(_run(), scope="another"))
    assert not disruption.automatic_links(goal, claims, d.MISSED, None)
    with pytest.raises(ValueError, match="AUTOMATIC_CLAIM_IMMUTABLE"):
        disruption.admit_claim(
            d.claim(supersedes=selected.id, reported_at=d.LATER), goal, policy, claims=claims
        )


@pytest.mark.parametrize("team", ["X", "Y"])
def test_only_clock_confirmed_predecessor_delays_count(goal, policy, team):
    fixture = d.inputs(edges=(d.edge(d.PRE, d.GATE), d.edge(d.GATE, d.A)), pre_team=team)
    complete = d.event(d.PRE, "COMPLETED", d.START + d.HOUR)
    assert not d.auto(goal, policy, ObservationHistory(events=(complete,)), fixture=fixture)
    [late] = d.auto(
        goal, policy, ObservationHistory(), fixture=fixture, usable_feeds={"lifecycle_events"}
    )
    run = _run()
    assert disruption.automatic_links(goal, [late], d.MISSED, run) == ((d.U1.id, late.id),)
    dirty = replace(run, receipts=(replace(run.receipts[0], admitted=0, quarantined=1),))
    assert not disruption.automatic_links(goal, [late], d.MISSED, dirty)
    assert not disruption.automatic_links(
        goal, [replace(late, attribution="MANUAL", status="SUBMITTED")], d.MISSED, run
    )


def test_no_shift_wide_relief_for_overrun_or_rework(goal, policy):
    jobs = ObservationHistory(intervals=(d.labor(d.A, 186), d.labor(d.REWORK, 70)))
    claims = d.auto(goal, policy, jobs, fixture=d.inputs(origin="Y"))
    assert {c.cause for c in claims} == {"DURATION_OVERRUN", "REWORK_INJECTION"}
    assert not disruption.automatic_links(
        goal, claims, d.MISSED, _run("actual_intervals", "defect_evidence")
    )
