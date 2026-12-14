"""One non-concurrent V3 fixture. Never install these overrides in an application."""

import json
import os
import resource
from dataclasses import replace
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data import dense_snapshot, publication_store, snapshot_builder, staging_snapshot
from focus.data.fixture_store import FixtureStore
from focus.data.sql import SqlError
from focus.ids import require_id
from focus.publication import service
from tests.integration.test_pipeline_flow import progress, setup, worker

PURPOSES = ("EXECUTABLE", "FORECAST")


def require(ok):
    if not ok:
        raise SqlError("STAGING_STUDY_MISMATCH")


class Pair:
    """Exactly one stager, process, pipeline, store and ordered pair. A failed read consumes it."""

    def __init__(self, svc, pid):
        require(svc.settings.mode == "fixture" and svc.settings.role == "stager")
        self.store = svc.repositories.plans.store
        require(isinstance(self.store, FixtureStore))
        self.svc = svc
        self.policies = svc.policies
        self.scope = svc.settings.scope_key
        self.process = os.getpid()
        self.pipeline = require_id(pid, "PIP")
        self.next = "EXECUTABLE"
        self.saved = None

    def close(self):
        self.next = self.saved = None

    def load(self, svc, sid, pipeline, purpose):
        saved, expected = self.saved, self.next
        self.close()
        require_id(sid, "SNP")
        require(
            expected is not None
            and expected == purpose
            and pipeline == self.pipeline
            and self.process == os.getpid()
            and svc is self.svc
            and self.policies is svc.policies
            and self.store is svc.repositories.plans.store
            and svc.settings.scope_key == self.scope
            and svc.settings.role == "stager"
            and svc.settings.mode == "fixture"
        )
        if saved:
            require(sid == saved[0].id)
        # One fresh scoped read per call, including decompression, transport
        # integrity, source manifest, source run and complete artifact header.
        rows = staging_snapshot._rows(svc.repositories, self.scope, sid)
        header, raw, run, policy, manifest = rows
        require(type(raw) is bytes and type(manifest) is bytes)
        binding = canonical_bytes((header, run, policy))
        if saved:
            cut, original, seal = saved
            require(binding == original and manifest == seal and raw == cut.payload.raw)
            return cut
        # Feed the exact observed tuple to the real decoder. A second read here
        # could pin a different revision from the one that passed validation.
        with patch.object(staging_snapshot, "_rows", return_value=rows):
            cut = staging_snapshot.load_staging_snapshot(svc, sid)
        require(dense_snapshot.wire_encoding(raw) == dense_snapshot.SHARED)
        self.saved = (cut, binding, manifest)
        self.next = "FORECAST"
        return cut


def prepare(root):
    ctx = setup(root, "stager-v3")
    with (
        patch.object(snapshot_builder, "_DENSE_JOBS", 1),
        patch.object(snapshot_builder, "_SHARED_JOBS", 1),
    ):
        progress(ctx, "source")
    stage = worker(ctx, "stager")
    sid = strict_loads(stage.steps()[0].receipt)["snapshot_id"]
    return ctx, stage, sid


def exercise(ctx, stage, sid):
    svc = stage.services
    plans = svc.repositories.plans
    pair = Pair(svc, stage.pid)
    summaries = {}
    try:
        for purpose in PURPOSES:
            name = "stage_readback_" + purpose.lower()
            progress(ctx, "app")

            def read(services, snapshot_id, *, name=name, purpose=purpose):
                lease = next(s.lease for s in stage.steps() if s.name == name)
                require(
                    lease
                    and lease.role == "stager"
                    and lease.attempts == 1
                    and lease.step == name
                    and lease.owner == stage.owner
                    and lease.scope == stage.scope
                    and lease.identifier == stage.pid
                    and not lease.completion_only
                )
                stage.store.check_lease(lease)
                require(snapshot_id == sid)
                return pair.load(services, snapshot_id, lease.identifier, purpose)

            with patch.object(service, "load_staging_snapshot", side_effect=read) as loaded:
                result = stage.run_role(step=name)
            require(
                result["status"] == "ok" and result["completed"] == [name] and loaded.call_count == 1
            )
            receipt = strict_loads(next(s.receipt for s in stage.steps() if s.name == name))
            proof = plans.validation(stage.scope, receipt["readback_validation_id"])
            # Cold independent comparator on the actual stage, before the signer moves the head.
            record = publication_store.find_stage(plans, stage.scope, stage_id=receipt["stage_id"])
            require(record.purpose == purpose)
            back = plans.read_stage(stage.scope, record.id)
            _, binding = service._document(svc, record, back)
            cold = staging_snapshot.load_staging_snapshot(svc, sid)
            control = service.validate_artifact(
                back,
                kind="READBACK",
                expected=replace(binding, stage_id=record.id),
                snapshot=cold,
                policy=cold.policy,
                incumbent=service._prior(svc, cold, purpose),
            )
            require(control == proof and proof.valid and proof.kind == "READBACK")
            require(record.id == proof.stage_id and record.sha == proof.content_sha)
            require(not proof.required_skips and not proof.violations and proof.snapshot_sha == sid[4:])
            summaries[purpose] = {
                "stage": record.id,
                "candidate": proof.candidate_id,
                "proof": proof.id,
                "receipt_sha": content_sha256(proof),
                "plan_bytes_sha": record.sha,
                "coverage": {k: v.status for k, v in proof.coverage.items()},
                "violations": len(proof.violations),
                "required_skips": proof.required_skips,
                "matches_fresh_readback": True,
            }
            del cold
            progress(ctx, "signer")
        require(pair.saved is None)
        for key in ("stage", "candidate", "proof"):
            require(len({s[key] for s in summaries.values()}) == 2)
        progress(ctx, "app", "retention")
        require(stage.status()["state"] == "completed")
        return summaries
    finally:
        pair.close()


def timed(fn):
    start, cpu = perf_counter_ns(), process_time_ns()
    result = fn()
    return result, {
        "wall_ms": (perf_counter_ns() - start) / 1e6,
        "cpu_ms": (process_time_ns() - cpu) / 1e6,
    }


def measure(stage, sid, mode):
    svc = stage.services
    if mode == "trial":

        def start():
            pair = Pair(svc, stage.pid)
            return pair, pair.load(svc, sid, stage.pid, "EXECUTABLE")

        (pair, a), initial = timed(start)
        b, repeated = timed(lambda: pair.load(svc, sid, stage.pid, "FORECAST"))
    else:
        a, initial = timed(lambda: staging_snapshot.load_staging_snapshot(svc, sid))
        b, repeated = timed(lambda: staging_snapshot.load_staging_snapshot(svc, sid))
    require(a == b and (a is b) == (mode == "trial"))
    return [initial, repeated], len(a.payload.raw), dict(a.counts)


def compare(root, repeats=8):
    ctx, stage, sid = prepare(root)
    proofs = exercise(ctx, stage, sid)
    samples = []
    for i in range(repeats):
        row = {}
        for mode in ("control", "trial") if i % 2 == 0 else ("trial", "control"):
            row[mode], size, counts = measure(stage, sid, mode)
        samples.append(row)
    values = {}
    for metric in ("wall_ms", "cpu_ms"):
        for arm in ("control", "trial"):
            values[arm + "_" + metric] = {
                "pair": median(sum(r[metric] for r in row[arm]) for row in samples),
                "second": median(row[arm][1][metric] for row in samples),
            }
    return {
        "fixture_only": True,
        "transport": dense_snapshot.SHARED,
        "snapshot": sid,
        "payload_bytes": size,
        "counts": counts,
        "pipeline_readbacks": proofs,
        "median_loader_only": values,
        "samples": samples,
        "process_peak_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


if __name__ == "__main__":
    with TemporaryDirectory() as root:
        print(json.dumps(compare(Path(root)), indent=2))
