"""An optional single-winner tee must not confer trust on a second object or proof."""

from dataclasses import dataclass, replace
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace

import pytest

from focus import plan_wire
from focus.codec import CodecError, canonical_bytes
from focus.engine import final_capture, schedule_cli
from focus.engine.final_capture import FinalCapture
from focus.engine.max.optimizer import orchestrator
from focus.engine.max.optimizer.orchestrator import SchedulingError
from focus.engine.model import EngineContext
from focus.ids import digest_id
from focus.validation import plan as validator
from tests.integration.validator_cases import prepare


@pytest.fixture(scope="module")
def cut(tmp_path_factory):
    return prepare(tmp_path_factory.mktemp("capture-source"))[1]


def solve(cut, purpose, *, prototype=False):
    worker = SimpleNamespace(
        run_id=digest_id("WRK", ("synthetic", purpose)), scope_key=cut.scope, budget_seconds=30
    )
    ctx = EngineContext.build(cut, cut.policy, purpose)
    optimizer = orchestrator.MaxOptimizer(
        ctx,
        max_moves=0,
        max_repairs=0,
        clock=lambda: 0,
        solver_enabled=False,
        worker_run_id=worker.run_id,
    )
    capture = FinalCapture(worker, 32 << 20)
    run, plan, proof = orchestrator._verified(
        optimizer, optimizer.run(), cut.cutoff, probe=prototype, _capture=capture
    )
    assert proof.valid and not proof.violations and not proof.required_skips and run.retained
    assert (capture.buffer is None) is prototype
    return SimpleNamespace(worker=worker, cut=cut, run=run, plan=plan, proof=proof, capture=capture)


@pytest.fixture(scope="module")
def result(cut):
    doc = solve(cut, "EXECUTABLE")
    doc.capture.close()
    return doc


def collect(doc, cap=32 << 20):
    sink = FinalCapture(doc.worker, cap)
    assert sink.start(doc.plan, doc.cut, doc.plan.purpose) is sink
    check = validator.validate(doc.cut, doc.cut.policy, doc.plan, _capture=sink)
    assert check == doc.proof
    sink.bind(check)
    return sink


def take(doc, capture, limit=512 << 20):
    return capture.take(doc.worker, doc.plan, doc.proof, doc.cut, doc.plan.purpose, limit)


class Store:
    """Independent record of both durable read calls, including retained PATH candidates."""

    def __init__(self, limit=512 << 20, damage=None):
        self.limit = limit
        self.written = {}
        self.validations = {}
        self.read = []
        self.damage = damage

    def put_candidate(self, scope, payload, row):
        key = "CND-" + sha256(payload.raw).hexdigest()
        self.written[(scope, key)] = (payload.raw, row)
        return key

    def read_candidate(self, scope, key):
        self.read.append((scope, key))
        data = self.written[(scope, key)][0]
        return data[:-1] if self.damage == "candidate" else data

    def record_validation(self, scope, proof, at):
        self.validations[(scope, proof.id)] = proof

    def validation(self, scope, key):
        self.read.append((scope, key))
        return None if self.damage == "proof" else self.validations[(scope, key)]


def persist(doc, store, capture=None, **values):
    schedule_cli.persist(
        store,
        values.get("worker", doc.worker),
        values.get("run", doc.run),
        doc.plan,
        values.get("proof", doc.proof),
        doc.cut.cutoff,
        snapshot=doc.cut,
        purpose=values.get("purpose", doc.plan.purpose),
        _capture=capture,
    )


@pytest.mark.parametrize("purpose", ["EXECUTABLE", "FORECAST"])
@pytest.mark.parametrize("framed", [False, True])
def test_same_bytes_full_receipt_and_durable_readback_for_all_paths(monkeypatch, cut, purpose, framed):
    if framed:
        monkeypatch.setattr(plan_wire, "MIN_JOBS", 1)
        monkeypatch.setattr(plan_wire, "_FRAME_BYTES", 1024)
    doc = solve(cut, purpose)
    control = Store()
    persist(doc, control)
    key = doc.worker.scope_key, doc.plan.id
    raw = control.written[key][0]
    assert raw.startswith(plan_wire.CANDIDATE_START) is framed
    assert doc.capture.buffer.getvalue() == raw
    assert doc.capture.length == len(raw)
    hashes = schedule_cli._hashes
    visits = []

    def encode(candidate, **kwargs):
        visits.append(candidate.id)
        return hashes(candidate, **kwargs)

    monkeypatch.setattr(schedule_cli, "_hashes", encode)
    trial = Store()
    persist(doc, trial, doc.capture)
    assert visits == [p.id for p, _ in doc.run.retained]
    assert trial.written == control.written and trial.validations == control.validations
    assert trial.read == control.read and len(trial.read) == 2 * (len(visits) + 1)
    assert doc.capture.consumed and doc.capture.buffer is doc.capture.leaves is None
    with pytest.raises(SchedulingError, match="CAPTURE_ALREADY_USED"):
        take(doc, doc.capture)


def test_candidate_gate_only_no_path_probe_or_detached_serialization(cut, result):
    probe = solve(cut, "FORECAST", prototype=True)
    assert probe.capture.buffer is probe.capture.leaves is None
    for kind in ("PATH", "DISPATCH", "DETACHED", "READBACK"):
        with pytest.raises(ValueError, match="UNEXPECTED_CANDIDATE_CAPTURE"):
            validator.validate(cut, cut.policy, result.plan, kind=kind, _capture=probe.capture)
    with pytest.raises(ValueError, match="UNEXPECTED_CANDIDATE_CAPTURE"):
        validator._validate(
            cut,
            cut.policy,
            result.plan,
            artifact_sha=result.proof.content_sha,
            artifact_candidate_id=result.plan.id,
            _capture=probe.capture,
        )


@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_cap_falls_back_without_truncating_digest_or_granting_more_storage(result, delta):
    with BytesIO() as stream:
        pair = validator._hashes(result.plan, payload_stream=stream)
        data = stream.getvalue()
    sink = collect(result, len(data) + delta)
    if delta < 0:
        assert sink.buffer is sink.leaves is None and sink.length == 0
        control = Store()
        persist(result, control, sink)
        assert control.written[(result.cut.scope, result.plan.id)][0] == data
    else:
        assert take(result, sink, len(data)) == (*pair, data)
    for capture in (None, collect(result, len(data) + delta)):
        with pytest.raises(CodecError, match="PAYLOAD_TOO_LARGE"):
            persist(result, Store(limit=len(data) - 1), capture, run=replace(result.run, retained=[]))


@pytest.mark.parametrize("damage", ["length", "byte", "truncated", "digest", "receipt", "binding"])
def test_malformed_captures_never_reach_final_insert(result, damage):
    sink = collect(result)
    if damage == "length":
        sink.length += 1
    elif damage == "byte":
        sink.buffer.seek(0)
        sink.buffer.write(b"X")
    elif damage == "truncated":
        sink.buffer.truncate(sink.length - 1)
    elif damage == "digest":
        sink.digests = (sink.digests[0], "0" * 64)
    elif damage == "receipt":
        sink.proof = b"{}"
    else:
        sink.binding = sink.binding[:-1] + ("foreign encoding",)
    store = Store()
    with pytest.raises(SchedulingError, match="CANDIDATE_HASH_MISMATCH"):
        persist(result, store, sink)
    assert (result.cut.scope, result.plan.id) not in store.written
    assert sink.consumed and sink.buffer is sink.leaves is None


@pytest.mark.parametrize("field", ["purpose", "worker", "scope", "coverage", "proof", "stage"])
def test_whole_batch_before_any_insert(result, field):
    sink = collect(result)
    args = {}
    proof = result.proof
    if field == "purpose":
        args["purpose"] = "FORECAST"
    elif field in ("scope", "worker"):
        args["worker"] = SimpleNamespace(
            **{**vars(result.worker), ("scope_key" if field == "scope" else "run_id"): "other"}
        )
    elif field == "coverage":
        args["proof"] = replace(
            proof,
            coverage={k: v for k, v in proof.coverage.items() if k != "V9"},
            check_counts={k: v for k, v in proof.check_counts.items() if k != "V9"},
        )
    elif field == "proof":
        args["proof"] = replace(proof, policy_sha="a" * 64)
    else:
        args["proof"] = replace(proof, stage_id=digest_id("STG", ("bad",)), kind="READBACK")
    for option in (None, sink):
        store = Store()
        with pytest.raises(SchedulingError, match="VALIDATION_LINEAGE_MISMATCH"):
            persist(result, store, option, **args)
        assert not store.written and not store.validations
    sink.close()


@pytest.mark.parametrize("case", ["start", "duty", "price", "commitments", "worker", "alias"])
def test_frozen_root_alone_cannot_authorize_changed_nested_data(result, case):
    plan = result.plan
    if case == "start":
        row = plan.assignments[0]
        field = "start"
        changed = row.start + timedelta(minutes=1)
    elif case == "duty":
        row = plan.duties[0]
        field = "regular_minutes"
        changed = row.regular_minutes + 1
    elif case == "price":
        row = plan.aircraft_outcomes[0]["cost"]
        field = "delay_minutes"
        changed = 999999
    elif case == "commitments":
        row, field, changed = plan, "commitment_results", ("new",)
    elif case == "worker":
        row, field, changed = plan, "receipt", {**plan.receipt, "worker_run_id": "wrong"}
    else:
        row, field, changed = plan, "receipt", dict(plan.receipt)
    before = getattr(row, field)
    sink = collect(result)
    try:
        object.__setattr__(row, field, changed)
        with pytest.raises(SchedulingError, match="CANDIDATE_HASH_MISMATCH"):
            take(result, sink)
    finally:
        object.__setattr__(row, field, before)
    assert sink.buffer is sink.leaves is None


def test_unsupported_opaque_record_and_excess_guard_space_keep_reference_encoder(result, monkeypatch):
    @dataclass(frozen=True, slots=True)
    class NotImmutable:
        data: list

    opaque = NotImmutable(["first"])
    plan = type(result.plan)._seal(
        **{
            **{
                f: getattr(result.plan, f)
                for f in final_capture._FIELDS[type(result.plan)]
                if f not in ("sha", "id")
            },
            "receipt": {**result.plan.receipt, "opaque": opaque},
        }
    )
    original = canonical_bytes(plan)
    opaque.data.append("changed")
    assert canonical_bytes(plan) != original
    sink = FinalCapture(result.worker, 32 << 20)
    assert sink.start(plan, result.cut, plan.purpose) is None
    monkeypatch.setattr(final_capture, "_MAX_REFERENCES", 1)
    assert sink.start(result.plan, result.cut, plan.purpose) is None
    assert sink.buffer is sink.leaves is None
    store = Store()
    persist(result, store, sink)
    assert result.proof in store.validations.values()


@pytest.mark.parametrize(
    "damage,code", [("candidate", "CANDIDATE_READBACK_FAILED"), ("proof", "VALIDATION_READBACK_FAILED")]
)
def test_interrupted_final_persistence_still_requires_independent_readback(result, damage, code):
    for option in (None, collect(result)):
        with pytest.raises(SchedulingError, match=code):
            persist(result, Store(damage=damage), option, run=replace(result.run, retained=[]))
    assert option.consumed and option.buffer is None


@pytest.mark.parametrize("cap", [-1, 0, False, "4096"])
def test_no_implicit_or_unbounded_limit(result, cap):
    with pytest.raises(ValueError, match="INVALID_CAPTURE_LIMIT"):
        FinalCapture(result.worker, cap)
    services = SimpleNamespace(settings=SimpleNamespace(mode="live"))
    with pytest.raises(SchedulingError, match="FIXTURE_MODE_REQUIRED"):
        schedule_cli.execute_worker(services, result.worker, _capture_limit=1024)
