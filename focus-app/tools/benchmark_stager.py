"""Two isolated SQL staging steps for one disposable cut. No other role enters this process."""

import os
import re
from time import perf_counter_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, strict_loads
from focus.data import staging_snapshot
from focus.data.sql_store import SqlStore
from focus.ids import require_id
from focus.publication import service
from focus.simulation.benchmark_failures import error_code
from tools.benchmark_session import StagerSession, _check, _read, _respond


class _Pair:
    """Keep one independently decoded artifact until one fresh, equal scoped SQL read."""

    def __init__(self, svc, pipeline):
        self.pipeline = require_id(pipeline, "PIP")
        self.svc = svc
        self.store = svc.repositories.plans.store
        self.policies = svc.policies
        self.pid = os.getpid()
        self.scope = svc.settings.scope_key
        self.index = 0
        self.saved = None
        self.timings = {}

    def read(self, step, pipeline, svc, sid):
        prior = self.saved
        self.saved = None
        i = self.index
        self.index = 2  # A failed read or out-of-order request consumes the pair.
        _check(
            i in (0, 1)
            and StagerSession.steps[i] == step
            and pipeline == self.pipeline
            and os.getpid() == self.pid
            and svc is self.svc
            and svc.policies is self.policies
            and svc.settings.scope_key == self.scope
            and self.scope
            and svc.settings.mode == "fixture"
            and svc.settings.role == "stager"
            and svc.repositories.plans.store is self.store
            and isinstance(self.store, SqlStore)
        )
        require_id(sid, "SNP")
        start = perf_counter_ns()
        observed = staging_snapshot._rows(svc.repositories, self.scope, sid)
        header, raw, run, policy, manifest = observed
        _check(type(raw) is bytes and type(manifest) is bytes and run.scope == self.scope)
        bound = canonical_bytes((header, run, policy))
        fetched = perf_counter_ns()
        if i == 0:
            _check(prior is None)
            # Decode exactly the observed tuple through the normal stager checks.
            # This override is private to the single-threaded benchmark child.
            with patch.object(staging_snapshot, "_rows", return_value=observed):
                cut = staging_snapshot.load_staging_snapshot(svc, sid)
            _check(cut.id == sid and cut.payload.raw == raw)
            self.saved = (cut, bound, manifest)
            self.index = 1
        else:
            _check(prior is not None)
            cut, original, old_manifest = prior
            _check(
                cut.id == sid
                and original == bound
                and old_manifest == manifest
                and cut.payload.raw == raw
            )
        self.timings = {
            "snapshot": sid,
            "bytes": len(raw),
            "reused": bool(i),
            "read_ns": fetched - start,
            "verify_ns": perf_counter_ns() - fetched,
        }
        return cut


def _main():
    from tools.benchmark_cycle import _services, _worker

    step = StagerSession.steps[0]
    try:
        base = _read()
        _check(base.pop("step") == step and os.environ.get("FOCUS_ROLE") == "stager")
        login, password = base.pop("login"), base.pop("password")
        _check(re.fullmatch("trial30_[0-9a-f]{32}", login), "DISPOSABLE_REPLICA_REQUIRED")
        StagerSession.verify(base)
        base.update(login=login, role="stager")
        fixed = canonical_bytes(base)
        services = _services(dict(base, step=step, password=password))
        del password, base
        pair = _Pair(services, strict_loads(fixed)["pipeline_id"])
        for index, step in enumerate(StagerSession.steps):
            if index:
                _check(_read() == {"step": step})
            params = dict(strict_loads(fixed), step=step, through_validation=False)
            pair.timings = {}

            def read(svc, sid, step=step, pipeline=params["pipeline_id"]):
                return pair.read(step, pipeline, svc, sid)

            with patch.object(service, "load_staging_snapshot", read):
                data, inserts = _worker(params, services=services)
            _check(pair.timings and pair.timings["reused"] is bool(index))
            _respond(step, {"data": data, "inserts": inserts, "reuse": pair.timings})
    except Exception as exc:  # noqa: BLE001 - only an allowlisted code crosses the worker boundary
        _respond(step, {"error": error_code(exc)})


if __name__ == "__main__":
    _main()
