"""Fixture-only stager reuse. Run both publications and attack the binding at its boundaries."""

import json
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from statistics import median

import pytest

from focus.data.sql import SqlError
from focus.publication import service

study = import_module("evidence.30.stager_next.compare")
receipt = json.loads(Path(__file__).with_name("receipt.json").read_text())


@pytest.fixture(scope="module")
def admitted(tmp_path_factory):
    return study.prepare(tmp_path_factory.mktemp("stager-v3"))


def test_pipeline_checks_distinct_plans_and_cold_receipts(admitted, monkeypatch):
    _, stage, sid = admitted
    seen = []
    original = service.validate_artifact

    def checked(*args, **kwargs):
        if kwargs["kind"] == "READBACK":
            seen.append((kwargs["expected"].purpose, kwargs["snapshot"]))
        return original(*args, **kwargs)

    monkeypatch.setattr(service, "validate_artifact", checked)
    proofs = study.exercise(*admitted)
    assert sid == receipt["snapshot"] and set(proofs) == set(study.PURPOSES)
    assert [purpose for purpose, _ in seen] == ["EXECUTABLE"] * 2 + ["FORECAST"] * 2
    assert seen[0][1] is seen[2][1] and len({id(cut) for _, cut in seen}) == 3
    assert all(seen[0][1] == cut for _, cut in seen)
    for purpose, proof in proofs.items():
        assert (
            proof["matches_fresh_readback"] and not proof["required_skips"] and not proof["violations"]
        )
        assert proof["coverage"] == receipt["pipeline_readbacks"][purpose]["coverage"]
        assert stage.services.repositories.plans.head(stage.scope, purpose)
    for field in ("proof", "stage", "candidate", "receipt_sha", "plan_bytes_sha"):
        assert len({proof[field] for proof in proofs.values()}) == 2


@pytest.mark.parametrize(
    "damage",
    [
        "scope",
        "run_scope",
        "run_clock",
        "header",
        "count_type",
        "manifest",
        "policy",
        "gzip",
        "payload",
    ],
)
def test_fresh_read_rejects_tampering_and_cannot_be_retried(admitted, monkeypatch, damage):
    _, stage, sid = admitted
    svc = stage.services
    pair = study.Pair(svc, stage.pid)
    pair.load(svc, sid, stage.pid, "EXECUTABLE")
    get = pair.store.get

    def corrupt(slot):
        data = get(slot)
        if slot == "artifact:" + sid:
            if damage == "scope":
                data["scope"] += " "
            if damage == "header":
                data["fields"]["CensusJobs"] += 1
            if damage == "count_type":
                assert data["fields"]["BlockedJobs"] == 1
                data["fields"]["BlockedJobs"] = True
            if damage == "gzip":
                data["gzip"] = "YQ=="
        if slot.startswith("source:"):
            if damage == "run_scope":
                data["run"]["scope"] += " "
            if damage == "run_clock":
                data["run"]["capture_end"] = "2031-01-01T00:00:00Z"
            if damage == "manifest":
                data["manifest"]["admission_revision"] = 9
            if damage == "policy":
                data["policy_id"] = "POL-" + "2" * 64
        return data

    rows = study.staging_snapshot._rows

    def changed(*args):
        header, raw, *rest = rows(*args)
        return header, raw + b" ", *rest

    if damage == "payload":
        monkeypatch.setattr(study.staging_snapshot, "_rows", changed)
    else:
        monkeypatch.setattr(pair.store, "get", corrupt)
    with pytest.raises((SqlError, ValueError)):
        pair.load(svc, sid, stage.pid, "FORECAST")
    assert pair.saved is pair.next is None
    monkeypatch.undo()
    with pytest.raises(SqlError):
        pair.load(svc, sid, stage.pid, "FORECAST")


@pytest.mark.parametrize("fault", ["process", "service", "pipeline", "snapshot", "purpose", "closed"])
def test_reject_rebinding(admitted, fault):
    _, stage, sid = admitted
    svc, pid, purpose = stage.services, stage.pid, "FORECAST"
    pair = study.Pair(svc, pid)
    pair.load(svc, sid, pid, "EXECUTABLE")
    if fault == "process":
        pair.process += 1
    if fault == "service":
        svc = replace(svc)
    if fault == "pipeline":
        pid = "PIP-" + "a" * 64
    if fault == "snapshot":
        sid = "SNP-" + "b" * 64
    if fault == "purpose":
        purpose = "EXECUTABLE"
    if fault == "closed":
        pair.close()
    with pytest.raises(SqlError):
        pair.load(svc, sid, pid, purpose)
    assert pair.next is pair.saved is None


def test_stager_only_and_single_use(admitted):
    ctx, stage, sid = admitted
    with pytest.raises(SqlError):
        study.Pair(study.worker(ctx, "app").services, stage.pid)
    svc = stage.services
    pair = study.Pair(svc, stage.pid)
    cut = pair.load(svc, sid, stage.pid, "EXECUTABLE")
    assert pair.load(svc, sid, stage.pid, "FORECAST") is cut
    assert pair.next is pair.saved is None
    with pytest.raises(SqlError):
        pair.load(svc, sid, stage.pid, "FORECAST")


@pytest.mark.parametrize("fault", ["PLAN_HEAD_MOVED", "READBACK_BYTES_DIFFER", "LEASE_LOST"])
def test_forecast_fault_blocks_publication(tmp_path, monkeypatch, fault):
    ctx, stage, sid = study.prepare(tmp_path)
    plans = stage.services.repositories.plans
    original = service.lookup_incumbent
    read_stage = plans.read_stage
    check_lease = stage.store.check_lease
    changed = []

    def move(svc, scope, purpose, **kwargs):
        result = original(svc, scope, purpose, **kwargs)
        if svc is stage.services and purpose == "FORECAST":
            changed.append(True)
            return replace(result, head_id="PLN-" + "a" * 64)
        return result

    def damaged(scope, stage_id):
        raw = read_stage(scope, stage_id)
        record = study.publication_store.find_stage(plans, scope, stage_id=stage_id)
        if record.purpose == "FORECAST":
            changed.append(True)
            return raw + b" "
        return raw

    def expire(lease):
        check_lease(lease)
        if lease.step == "stage_readback_forecast":
            changed.append(True)
            raise SqlError("LEASE_LOST")

    if fault == "PLAN_HEAD_MOVED":
        monkeypatch.setattr(service, "lookup_incumbent", move)
    elif fault == "LEASE_LOST":
        monkeypatch.setattr(stage.store, "check_lease", expire)
    else:
        monkeypatch.setattr(plans, "read_stage", damaged)
    with pytest.raises(SqlError):
        study.exercise(ctx, stage, sid)
    assert changed == [True]
    assert plans.head(stage.scope, "EXECUTABLE")
    assert plans.head(stage.scope, "FORECAST") is None
    row = next(s for s in stage.steps() if s.name == "stage_readback_forecast")
    if fault == "LEASE_LOST":
        assert row.status == "running" and row.receipt is None
    else:
        assert row.error_code == fault


def test_recompute_archive():
    assert receipt["fixture_only"] and receipt["transport"] == "focus-digest-3"
    assert len(receipt["samples"]) == 8
    for i, row in enumerate(receipt["samples"]):
        assert list(row) == (["trial", "control"] if i % 2 else ["control", "trial"])
        assert all(len(times) == 2 for times in row.values())
    for arm in ("trial", "control"):
        for key in ("wall_ms", "cpu_ms"):
            pairs = [[v[key] for v in sample[arm]] for sample in receipt["samples"]]
            assert all(first > 0 and second > 0 for first, second in pairs)
            assert receipt["median_loader_only"][arm + "_" + key] == {
                "pair": median(a + b for a, b in pairs),
                "second": median(b for _, b in pairs),
            }
