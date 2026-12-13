"""A43. Only finalized per-purpose artifacts may supply a defense."""

import subprocess
import sys
from base64 import b64decode
from contextlib import nullcontext
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest

from focus.clock import FixedClock
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import load_settings
from focus.data.fixture_store import FixtureStore
from focus.data.incumbent_store import head_references
from focus.data.payloads import encode_payload
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlConnectionFactory
from focus.data.sql_store import SqlStore
from focus.engine.incumbent import (
    IncumbentAssignment,
    IncumbentPlan,
    lookup_incumbent,
    record_accepted_incumbent,
)
from focus.ids import digest_id
from focus.runtime import build_services

_SCOPE = "SITE=DEMO;PROGRAM=16"


def _services(path):
    return build_services(load_settings({}), repositories=RuntimeRepositories(FixtureStore(path)))


def _plan(services, label="accepted", purpose="EXECUTABLE"):
    cutoff = services.clock.now()
    assignments = tuple(
        IncumbentAssignment(
            digest_id("ASG", (label, purpose, day)),
            11 + day,
            f"001-α-{day}",
            "WORK",
            0,
            cutoff.date() + timedelta(days=day),
            1,
            "06:30",
            ("007", "A202"),
        )
        for day in range(4)
    )
    return IncumbentPlan(
        label,
        _SCOPE,
        purpose,
        services.policies.planning.policy_id,
        cutoff,
        "fixture-demo",
        "FIXTURE",
        assignments,
        (120, 90, None, 30),
    )


def _lookup(services, purpose="EXECUTABLE", **changes):
    args = {
        "scope": _SCOPE,
        "policy_id": services.policies.planning.policy_id,
        "cutoff": services.clock.now(),
        "namespaces": {"fixture-demo"},
    }
    return lookup_incumbent(services, purpose=purpose, **(args | changes))


def test_a43_only_the_accepted_incumbent_is_used(tmp_path, monkeypatch):
    services = _services(tmp_path)
    plans = services.repositories.plans
    store = plans.store
    assert _lookup(services).status == "NO_INCUMBENT"
    assert head_references(store, _SCOPE) == {"EXECUTABLE": None, "FORECAST": None}
    plan = _plan(services)
    accepted_id = record_accepted_incumbent(services, plan)
    assert services.repositories.sources.head(_SCOPE) is None
    assert _lookup(services, scope=_SCOPE.lower()).status == "NO_INCUMBENT"
    assert _lookup(services, purpose="FORECAST").status == "NO_INCUMBENT"
    # Even after accept, a newer candidate and stage are invisible until finalize.
    newer = _plan(services, "newer")
    later = replace(services, clock=FixedClock(services.clock.now() + timedelta(minutes=10)))
    with monkeypatch.context() as patch:
        patch.setattr(plans, "finalize", Mock(side_effect=InterruptedError()))
        with pytest.raises(InterruptedError):
            record_accepted_incumbent(later, newer)
    (tmp_path / "latest-plan.json").write_bytes(canonical_bytes({"incumbent": newer}))
    state = store.get("publication:" + _SCOPE)
    assert len(state["plans"]) == len(state["stages"]) == 2
    assert len({row["candidate"] for row in state["stages"].values()}) == 2
    assert head_references(store, _SCOPE) == {"EXECUTABLE": accepted_id, "FORECAST": None}
    # Force the lookup path to rely exclusively on the head's publication bytes.
    with monkeypatch.context() as patch:
        patch.setattr(plans, "read_candidate", Mock(side_effect=AssertionError()))
        patch.setattr(plans, "read_stage", Mock(side_effect=AssertionError()))
        result = _lookup(later)
    assert result.status == "LOADED"
    assert result.head_id == accepted_id
    assert result.plan == replace(
        plan, id=accepted_id, policy_sha=services.policies.planning.semantic_sha
    )
    script = """
from pathlib import Path
import sys
from focus.codec import content_sha256
from tests.integration.test_incumbent_lookup import _lookup, _services
print(content_sha256(_lookup(_services(Path(sys.argv[1])))))
"""
    run = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)],
        cwd=Path(__file__).resolve().parents[2],
        text=True,
        capture_output=True,
        check=True,
        timeout=30,
    )
    assert run.stdout.strip() == content_sha256(result)
    # A retry after a second clock tick preserves the earlier acceptance time.
    retry = replace(services, clock=FixedClock(later.clock.now() + timedelta(minutes=1)))
    resumed_id = record_accepted_incumbent(retry, newer)
    assert resumed_id != accepted_id
    assert record_accepted_incumbent(retry, newer) == resumed_id
    assert plans.head(_SCOPE, "EXECUTABLE").version == 2
    assert _lookup(retry).plan.assignments == newer.assignments
    forecast_id = record_accepted_incumbent(retry, replace(plan, purpose="FORECAST"))
    assert head_references(store, _SCOPE) == {"EXECUTABLE": resumed_id, "FORECAST": forecast_id}
    assert _lookup(retry, purpose="FORECAST").plan.id == forecast_id


def test_incumbent_compatibility_checks(tmp_path):
    services = _services(tmp_path)
    plan = _plan(services)
    head = record_accepted_incumbent(services, plan)
    original_policy = services.policies.planning
    text = replace(original_policy, content_sha=content_sha256("text-only revision"))
    services = replace(services, policies=replace(services.policies, planning=text))
    assert text.policy_id != original_policy.policy_id
    assert _lookup(services).status == "LOADED"
    changed = replace(text, semantic_sha=content_sha256("changed planning values"))
    revised = replace(services, policies=replace(services.policies, planning=changed))
    earlier = plan.previous_cutoff - timedelta(microseconds=1)
    for result, status in (
        (_lookup(revised), "INCOMPATIBLE_POLICY"),
        (_lookup(revised, cutoff=earlier, namespaces=set()), "INCOMPATIBLE_POLICY"),
        (_lookup(services, cutoff=earlier), "INCOMPATIBLE_SOURCE"),
        (_lookup(services, namespaces={"BEMS"}), "INCOMPATIBLE_SOURCE"),
    ):
        assert result.status == status
        assert result.plan is None and result.head_id == head
    with services.repositories.plans.store.transaction("publication:" + _SCOPE) as state:
        state["plans"][head]["scope"] = "OTHER"
    assert _lookup(revised).status == "INCOMPATIBLE_SCOPE"


@pytest.mark.parametrize("fault", ("no_plan", "no_stage", "corrupt", "oversize"))
def test_broken_accepted_artifact_never_falls_back(tmp_path, fault):
    services = _services(tmp_path)
    plans = services.repositories.plans
    record_accepted_incumbent(services, _plan(services))
    current = record_accepted_incumbent(services, _plan(services, "current"))
    with plans.store.transaction("publication:" + _SCOPE) as state:
        stage = state["plans"][current]["stage_id"]
        if fault == "no_plan":
            del state["plans"][current]
        elif fault == "no_stage":
            del state["stages"][stage]
        elif fault == "corrupt":
            state["stages"][stage]["gzip"] = "dHJ1bmNhdGVk"
        else:
            plans.limit = 8
    result = _lookup(services, policy_sha="0" * 64)
    assert result.status == "ARTIFACT_MISSING"
    assert result.head_id == current and result.plan is None


def test_fixture_incumbent_is_never_seeded_live(tmp_path):
    services = _services(tmp_path)
    plan = _plan(services)
    with pytest.raises(ValueError, match="FIXTURE_ONLY"):
        record_accepted_incumbent(services, replace(plan, origin="LIVE"))
    with pytest.raises(ValueError, match="FIXTURE_ONLY"):
        record_accepted_incumbent(services, plan, origin="LIVE")
    with pytest.raises(ValueError, match="FIXTURE_ONLY"):
        record_accepted_incumbent(
            replace(services, settings=replace(services.settings, mode="live")), plan
        )
    with pytest.raises(ValueError, match="FIXTURE_POLICY_MISMATCH"):
        record_accepted_incumbent(services, replace(plan, policy_sha="0" * 64))
    assert _lookup(services).status == "NO_INCUMBENT"


def test_sql_incumbent_view_query_contract(tmp_path, monkeypatch):
    """A cursor double exercises view selection and decoding, without a live database."""
    services = _services(tmp_path)
    plan = _plan(services)
    head = record_accepted_incumbent(services, plan)
    state = services.repositories.plans.store.get("publication:" + _SCOPE)
    accepted = state["plans"][head]
    stage = state["stages"][accepted["stage_id"]]
    sql = SqlStore(SqlConnectionFactory(services.settings))
    cursor = Mock()
    monkeypatch.setattr(sql, "transaction", lambda: nullcontext(cursor))
    view = sql.resolve("focus.vIncumbentAtHead")
    cursor.fetchall.return_value = [(_SCOPE, plan.purpose, head)]
    assert head_references(sql, _SCOPE) == {"EXECUTABLE": head, "FORECAST": None}
    query, params = cursor.execute.call_args.args
    assert (
        query
        == f"SELECT ScopeKey,Purpose,PlanId FROM {sql.resolve('focus.PlanHead')} WHERE ScopeKey=%s"
    )
    assert view not in query and params == (_SCOPE,)
    services = replace(services, repositories=RuntimeRepositories(sql))
    with pytest.raises(TypeError, match="FIXTURE_ONLY"):
        record_accepted_incumbent(services, plan)
    cursor.fetchone.return_value = None
    assert _lookup(services).status == "NO_INCUMBENT"
    cursor.fetchone.return_value = (
        head,
        _SCOPE,
        plan.purpose,
        stage["policy"],
        plan.policy_id,
        accepted["stage_id"],
        stage["sha"],
        accepted["key_id"],
        b64decode(stage["gzip"]),
    )
    result = _lookup(services)
    assert result.status == "LOADED" and result.plan.id == head
    assert result.plan.assignments == plan.assignments
    query, params = cursor.execute.call_args.args
    assert view in query and "PayloadGzip" in query and params == (_SCOPE, plan.purpose)
    assert _SCOPE not in query and "PlanStage" not in query
    cursor.fetchone.return_value = (*cursor.fetchone.return_value[:-1], b"broken")
    assert _lookup(services).status == "ARTIFACT_MISSING"


@pytest.mark.parametrize(
    "bad",
    [
        {"crew": ()},
        {"crew": ("007", "007")},
        {"crew": ("X" * 65,)},
        {"soi": " "},
        {"soi": "W" * 41},
        {"ordinal": -1},
        {"start_local": "24:00"},
        {"start_utc_minute": 10**30},
        {"assignment_id": digest_id("PHS", (1,))},
    ],
)
def test_reject_invalid_incumbent_identity(tmp_path, bad):
    plan = _plan(_services(tmp_path))
    with pytest.raises(ValueError):
        replace(plan.assignments[0], **bad)


def test_preserve_distinct_native_ids_and_position_identity(tmp_path):
    services = _services(tmp_path)
    plan = _plan(services)
    row = replace(plan.assignments[0], crew=("007", "7"), soi=" 001-α ")
    with pytest.raises(ValueError, match="DUPLICATE_INCUMBENT_ASSIGNMENT"):
        replace(plan, assignments=(row, row), positions=())
    with pytest.raises(ValueError, match="INVALID_INCUMBENT_POSITIONS"):
        replace(plan, positions=(-1,) * 4)
    with pytest.raises(ValueError, match="INVALID_INCUMBENT_POSITIONS"):
        replace(plan, positions=(1,))
    plan = replace(plan, assignments=(row,), positions=())
    record_accepted_incumbent(services, plan)
    accepted = _lookup(services).plan
    assert accepted.assignments == (row,) and accepted.positions == ()


@pytest.mark.parametrize(
    "key,value,status",
    [
        ("origin", "UNKNOWN", "INCOMPATIBLE_SOURCE"),
        ("origin", "LIVE", "INCOMPATIBLE_SOURCE"),
        ("day", "2026-02-29", "ARTIFACT_MISSING"),
        ("day", "20261026", "ARTIFACT_MISSING"),
        ("day", 20261026, "ARTIFACT_MISSING"),
        ("start_local", "24:01", "ARTIFACT_MISSING"),
        ("start_utc_minute", 10**30, "ARTIFACT_MISSING"),
    ],
)
def test_malformed_accepted_calendar_or_origin(tmp_path, monkeypatch, key, value, status):
    """Malformed inputs can have matching storage hashes. A valid hash alone cannot admit them."""
    services = _services(tmp_path)
    plan = _plan(services)
    doc = strict_loads(canonical_bytes(plan))
    (doc if key == "origin" else doc["assignments"][0])[key] = value
    payload = encode_payload({"incumbent": doc})
    stage = digest_id("STG", (_SCOPE, "malformed"))
    head = digest_id("PLN", (stage, payload.content_sha, "TEST-invalid"))
    sql = SqlStore(SqlConnectionFactory(services.settings))
    cursor = Mock()
    monkeypatch.setattr(sql, "transaction", lambda: nullcontext(cursor))
    cursor.fetchone.return_value = (
        head,
        _SCOPE,
        plan.purpose,
        services.policies.planning.semantic_sha,
        plan.policy_id,
        stage,
        payload.content_sha,
        "TEST-invalid",
        payload.payload_gzip,
    )
    result = _lookup(replace(services, repositories=RuntimeRepositories(sql)))
    assert result.status == status and result.plan is None and result.head_id == head
