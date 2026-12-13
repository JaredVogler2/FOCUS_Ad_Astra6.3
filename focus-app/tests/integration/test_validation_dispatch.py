"""A53. Recheck frozen actions against fresh captures without rewriting accepted decisions."""

from dataclasses import replace
from datetime import timedelta

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.fixture_store import FixtureStore
from focus.data.runtime_store import RuntimeRepositories
from focus.data.scale_fixture import FixtureSources
from focus.data.source_store import ReadinessGap
from focus.data.sql import SqlError
from focus.data.workforce import LockedDuty
from focus.engine.schedule_cli import _launch
from focus.ids import digest_id
from focus.runtime import build_services
from focus.validation.decode import decode_candidate
from focus.validation.dispatch import DISPATCH_CHECKS
from focus.validation.input import ValidationInput
from focus.validation.plan import VALIDATOR_VERSION, validate
from focus.validation.stored import persist_receipt
from tests.integration.test_economic_steering import CUT, DEMO, _steering_cut, steering_context
from tests.unit.test_decoder import _admit


@pytest.fixture(scope="module")
def stored(tmp_path_factory):
    root = tmp_path_factory.mktemp("dispatch-plan")
    snap = steering_context(root).snapshot
    repos = RuntimeRepositories(FixtureStore(root / "journal"))
    services = build_services(replace(load_settings({}), role="app"), repositories=repos)
    result = _launch(
        services,
        {
            "source_run": snap.source_run_id,
            "purpose": "EXECUTABLE",
            "budget_seconds": 30,
            "max_moves": 0,
            "solver_enabled": False,
        },
    )
    assert result["status"] == "ok" and result["validation"].valid, result
    plan = decode_candidate(repos.plans.read_candidate(snap.scope, result["candidate_id"]))
    assert len(plan.assignments) == 3
    return repos, snap, plan


@pytest.fixture(scope="module")
def scheduled(stored):
    return stored[1:]


def _source(
    root, *, revoked=False, adverse=False, done=False, qa=False, progress=None, drop_edge=False
):
    """Requery a separate, later source generation with changes at the source row boundary."""
    directory = root / "input"
    _steering_cut(directory)
    cut = progress if progress else CUT + timedelta(minutes=15)
    documents = {p.stem: strict_loads(p.read_bytes()) for p in directory.glob("*.json")}
    for d in documents.values():
        receipt = d["receipt"]
        receipt["captured_at_utc"] = cut.isoformat()
        if "covered_through_utc" in receipt:
            receipt["covered_through_utc"] = cut.isoformat()
    rows = {key: d["rows"] for key, d in documents.items()}

    def example(dataset, **updates):
        row = strict_loads((DEMO / (dataset + ".json")).read_bytes())["rows"][0]
        rows[dataset].append(dict(row, **updates))

    if drop_edge:
        rows["pnet_dag"].clear()
    if progress:
        first = next(
            r for r in rows["master_task_list"] if r["SHOP_ORDER_IDENTIFIER"] == "DEMO-1302-B1"
        )
        first.update(
            SHOP_ORDER_STATUS="IN WORK",
            ACT_START="2026-10-26T06:15:00",
            LOAD_TIMESTAMP="2026-10-26T06:20:00",
        )
        example(
            "work_progress",
            LINE_NUMBER=1302,
            SOI="DEMO-1302-B1",
            AS_OF_UTC=progress.isoformat(),
            PERFORMED_ELAPSED_MINUTES=10,
            REMAINING_ELAPSED_MINUTES=20,
        )
    if done:
        predecessor = next(
            r for r in rows["master_task_list"] if r["SHOP_ORDER_IDENTIFIER"] == "DEMO-1301-A1"
        )
        predecessor.update(SHOP_ORDER_STATUS="COMPLETE", ACT_COMP="2026-10-26T05:45:00")
    if qa:
        row = next(r for r in rows["buyoff_plan"] if r["SHOP_ORDER_IDENTIFIER"] == "DEMO-1301-A1")
        row["FINAL_QUALITY_INSP"] = 1
    if revoked:
        example(
            "holding_events",
            BEMS_ID="DEMO-A1-01",
            CERT_CODE="A",
            EVENT="REVOKED",
            EFFECTIVE_AT_UTC="2026-10-26T09:50:00Z",
            OBSERVED_AT_UTC="2026-10-26T09:50:00Z",
        )
    if adverse:
        example("attendance_shift", PRESENT=False, LOAD_TIMESTAMP="2026-10-26T05:50:00")
        example(
            "etracs_active",
            LINE_NUMBER=1301,
            USED_ON="DEMO-1301-A2",
            LOAD_TIMESTAMP="2026-10-26T05:50:00",
        )
        for kind, instant in (
            ("RECEIVED", "2026-10-26T09:30:00Z"),
            ("REOPENED", "2026-10-26T09:50:00Z"),
        ):
            rows["part_events"].append(
                {
                    "RECORD_ID": 50501,
                    "EVENT": kind,
                    "EFFECTIVE_AT_UTC": instant,
                    "OBSERVED_AT_UTC": instant,
                    "EVIDENCE_REF": "test",
                    "PART_EVENT_KEY": kind,
                    "SOURCE_REVISION": "1",
                    "IS_VOIDED": False,
                }
            )
        for row in rows["cday_op_plan"]:
            if row["CALENDAR_DATE"] == "2026-10-26" and row["LINE_NUMBER"] == 1301:
                row["DAY_STATUS"] = "WEEKEND"
        for row in rows["cs_windows"]:
            if row["LINE_NUMBER"] == 1301:
                row.update(CS_OP_LOAD="2026-10-27", CS_OP_UNLOAD="2026-10-28")
        rows["carry_in"].append(
            {
                "PERSON_KEY": "DEMO-A1-01",
                "KIND": "WORK",
                "START_UTC": "2026-10-26T11:59:00Z",
                "END_UTC": "2026-10-26T12:02:00Z",
                "LINE_NUMBER": 1301,
                "SOI": None,
                "EVIDENCE_REF": "test",
                "CARRY_IN_KEY": "test",
            }
        )
    return _admit(root, FixtureSources(2, 100, cut, documents)).snapshot


@pytest.fixture(scope="module")
def fresh(tmp_path_factory):
    return _source(tmp_path_factory.mktemp("dispatch-current"))


def _dispatch(scheduled, current, *, index=0, **kwargs):
    snap, plan = scheduled
    action = plan.assignments[index]
    return validate(
        snap,
        snap.policy,
        plan,
        kind="DISPATCH",
        current_snapshot=current,
        assignment_id=kwargs.pop("assignment_id", action.id),
        at=kwargs.pop("at", action.start),
        **kwargs,
    )


def _codes(receipt):
    assert not receipt.valid and not receipt.required_skips, receipt
    return {v.code for v in receipt.violations}


def test_dispatch_rebinds_crew_and_receipt_to_current_run_and_assignment(scheduled, fresh):
    snap, plan = scheduled
    first = plan.assignments[0]
    assert snap.source_run_id != fresh.source_run_id and snap.cutoff < fresh.cutoff
    assert not fresh.sections["workforce"].attendance  # a scheduled roster is enough
    proof = _dispatch(scheduled, fresh)
    assert proof.valid and not proof.required_skips, proof
    assert set(proof.coverage) == set(DISPATCH_CHECKS)
    assert proof.kind == "DISPATCH" and proof.snapshot_sha == snap.content_sha
    assert proof.id == digest_id(
        "VAL",
        (plan.id, "DISPATCH", proof.content_sha, VALIDATOR_VERSION, first.id, fresh.source_run_id),
    )
    assert first.id in proof.coverage["E_LINEAGE"].reason
    assert fresh.source_run_id in proof.coverage["E_LINEAGE"].reason
    assert proof == _dispatch(scheduled, fresh)
    assert proof.id != _dispatch(scheduled, fresh, index=1).id
    assert proof.id != _dispatch(scheduled, snap).id


def test_dispatch_kind_blocks_revoked_cert(scheduled, tmp_path):
    snap, plan = scheduled
    before = canonical_bytes(plan)
    current = _source(tmp_path, revoked=True)
    assert "CERT_REVOKED" in _codes(_dispatch(scheduled, current))
    assert _dispatch(scheduled, snap).valid
    assert canonical_bytes(plan) == before


def test_dispatch_receipt_persists_separately_for_current_actions(stored, scheduled, fresh):
    repos, snapshot, plan = stored
    original = repos.plans.read_candidate(snapshot.scope, plan.id)
    for index in (0, 2):
        action = plan.assignments[index]
        proof = _dispatch(scheduled, fresh, index=index)
        assert proof.valid == (index == 0)
        args = {"at": action.start, "current_source_run_id": fresh.source_run_id}
        with pytest.raises(SqlError, match="VALIDATION_LINEAGE_MISMATCH"):
            persist_receipt(repos, proof, plan, assignment_id=plan.assignments[1].id, **args)
        persist_receipt(repos, proof, plan, assignment_id=action.id, **args)
        assert repos.plans.validation(snapshot.scope, proof.id) == proof
    assert repos.plans.read_candidate(snapshot.scope, plan.id) == original


def test_dispatch_reports_all_blocking_facts_in_current_head(scheduled, tmp_path):
    current = _source(tmp_path, revoked=True, adverse=True)
    receipt = _dispatch(scheduled, current, index=2)
    codes = _codes(receipt)
    assert {
        "PREDECESSOR_INCOMPLETE",
        "ATTENDANCE_WITHDRAWN",
        "CREW_INCOMPLETE",
        "CERT_REVOKED",
        "SHORTAGE_REOPENED",
        "PART_NOT_RECEIVED",
        "CALENDAR_NOT_WORKING",
        "CS_WINDOW_CLOSED",
        "PERSON_OVERLAP",
    } <= codes, codes


def test_planned_end_is_not_actual_predecessor_release(scheduled, fresh, tmp_path):
    assert "PREDECESSOR_INCOMPLETE" in _codes(_dispatch(scheduled, fresh, index=2))
    # A missing active predecessor and its dropped template edge are not proof of completion.
    (key,) = scheduled[1].assignments[2].release_ids
    graph = fresh.sections["graph"]
    reduced = replace(graph, edges=tuple(e for e in graph.edges if key not in (e.pred, e.succ)))
    phases = tuple(p for p in fresh.sections["phases"] if p.id != key)
    missing = replace(fresh, sections={**fresh.sections, "graph": reduced, "phases": phases})
    assert "PREDECESSOR_INCOMPLETE" in _codes(_dispatch(scheduled, missing, index=2))
    current = _source(tmp_path, done=True, drop_edge=True)
    result = _dispatch(scheduled, current, index=2)
    assert result.valid, result


def test_missing_edge_with_open_predecessor_is_not_proof_of_release(scheduled, tmp_path):
    current = _source(tmp_path, drop_edge=True)
    (pred,) = scheduled[1].assignments[2].release_ids
    assert any(p.id == pred and p.status == "OPEN" for p in current.sections["phases"])
    assert not any(e.pred == pred for e in current.sections["graph"].edges)
    result = _dispatch(scheduled, current, index=2)
    assert "PREDECESSOR_INCOMPLETE" in _codes(result)
    assert result.coverage["V2"].status == "CHECKED"
    assert _dispatch(scheduled, current, index=0).valid


def test_late_start_without_observed_progress_exceeds_remaining_window(scheduled, fresh):
    action = scheduled[1].assignments[0]
    assert action.end - action.start == timedelta(minutes=30)
    assert fresh.job_facts[action.phase.job.id].actual_start is None
    assert _dispatch(scheduled, fresh, at=action.start).valid
    result = _dispatch(scheduled, fresh, at=action.start + timedelta(minutes=27))
    assert "INSUFFICIENT_REMAINING_TIME" in _codes(result)
    assert "30 minutes remaining, 3 active minutes available" in {v.detail for v in result.violations}


def test_dispatch_checks_remaining_interval_and_exclusive_end(scheduled, tmp_path):
    action = scheduled[1].assignments[0]
    at = action.start + timedelta(minutes=10)
    fresh = _source(tmp_path, progress=at)
    assert fresh.job_facts[action.phase.job.id].actual_start == action.start
    assert _dispatch(scheduled, fresh, at=at).valid
    assert "INSUFFICIENT_REMAINING_TIME" in _codes(
        _dispatch(scheduled, fresh, at=at + timedelta(minutes=1))
    )
    facts = fresh.sections["qualifications"]
    (row,) = facts.holdings

    def check(**updates):
        changed = replace(facts, holdings=(replace(row, **updates),))
        current = replace(fresh, sections={**fresh.sections, "qualifications": changed})
        return _dispatch(scheduled, current, at=at)

    assert check(valid_from=at, valid_to=action.end, revoked_at=action.end).valid
    assert check(revoked_windows=((action.start, at),)).valid
    assert "CERT_REVOKED" in _codes(check(revoked_windows=((at, action.end),)))
    assert "CERT_EXPIRES_DURING_WORK" in _codes(check(valid_to=action.end - timedelta(seconds=1)))
    assert "CERT_NOT_HELD" in _codes(check(valid_to=at))


def test_dispatch_source_freshness_and_rejects_stale_validation_input(scheduled, fresh):
    snap, plan = scheduled
    stale = _dispatch(scheduled, fresh, at=fresh.cutoff + timedelta(hours=24, seconds=1))
    assert "SOURCE_STALE" in _codes(stale)
    boundary = _dispatch(scheduled, fresh, at=fresh.cutoff + timedelta(hours=24))
    assert "SOURCE_STALE" not in _codes(boundary)
    assert "ASSIGNMENT_ELAPSED" in _codes(boundary)
    assert "SOURCE_CLOCK_MISMATCH" in _codes(_dispatch(scheduled, fresh, at=snap.cutoff))
    wrong = ValidationInput.build(snap, snap.policy, plan.purpose)
    rejected = _dispatch(scheduled, fresh, inp=wrong)
    assert not rejected.valid and rejected.required_skips
    assert "VALIDATION_INPUT_MISMATCH" in {v.code for v in rejected.violations}
    assert not _dispatch(scheduled, fresh, required=("EXTRA_CHECK",)).valid
    extra = ("E_COMMITMENT", "E_ECONOMICS", "E_INVENTORY")
    incomplete = _dispatch(scheduled, fresh, required=extra)
    assert not incomplete.valid and incomplete.required_skips == len(extra)
    assert all(incomplete.coverage[k].status == "SKIPPED" for k in extra)
    assert not _dispatch(scheduled, fresh, assignment_id=digest_id("ASG", ("unknown",))).valid


def test_open_predecessor_qa_gate_is_not_a_planned_release(scheduled, tmp_path):
    current = _source(tmp_path, qa=True)
    assert _dispatch(scheduled, current).valid  # different aircraft
    codes = _codes(_dispatch(scheduled, current, index=2))
    assert {"QA_HOLD_OPEN", "PREDECESSOR_INCOMPLETE"} <= codes


def test_dispatch_rebuilds_shift_transfer_overlap_and_activation(scheduled, fresh):
    workforce = fresh.sections["workforce"]
    action = scheduled[1].assignments[0]
    person = action.crew[0].person.id
    other = next(k for k in workforce.people if k != person)

    def check(who, left, right, line):
        row = LockedDuty(
            "current-duty",
            who,
            action.start + timedelta(minutes=left),
            action.start + timedelta(minutes=right),
            "WORK",
            line,
            None,
        )
        work = replace(workforce, locked_duty=(row,))
        current = replace(fresh, sections={**fresh.sections, "workforce": work})
        return _dispatch(scheduled, current, at=fresh.cutoff)

    assert "TRANSFER_MISSING" in _codes(check(person, -5, 0, 1301))
    assert check(person, -5, 0, 1302).valid
    assert "PERSON_OVERLAP" in _codes(check(person, 0, 10, 1302))
    assert "ACTIVATION_CAP" in _codes(check(other, 0, 10, 1302))


def test_dispatch_rejects_bad_lineage_and_current_blocking_gaps(scheduled, fresh):
    snap, plan = scheduled
    assert "SCOPE_MISMATCH" in _codes(_dispatch(scheduled, replace(fresh, scope="wrong")))
    assert "SOURCE_RUN_MISMATCH" in _codes(
        _dispatch(scheduled, replace(fresh, source_run_id=snap.source_run_id))
    )
    gap = ReadinessGap("SOURCE_STALE", "DATASET", "BLOCKS_EXECUTABLE", "test", "holding_events")
    assert "SOURCE_STALE" in _codes(_dispatch(scheduled, replace(fresh, gaps=(*fresh.gaps, gap))))
    from tests.unit.test_validation_core import _change

    forecast = _change(plan, purpose="FORECAST", receipt={**plan.receipt, "purpose": "FORECAST"})
    assert "NOT_EXECUTABLE_CAPABILITY" in _codes(_dispatch((snap, forecast), fresh))
