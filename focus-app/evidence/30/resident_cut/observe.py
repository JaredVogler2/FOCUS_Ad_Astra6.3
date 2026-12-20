"""Diagnostic counters outside the domain objects, leases, database and signed receipts."""

import os
import sys
from collections import Counter
from contextlib import ExitStack, contextmanager
from functools import wraps
from pathlib import Path
from time import process_time_ns
from traceback import extract_tb
from unittest.mock import patch

from focus.codec import canonical_bytes, strict_loads
from focus.data import (
    capture_journal,
    graph,
    plan_store,
    snapshot_builder,
    snapshot_store,
    source_store,
)
from focus.simulation.benchmark_failures import error_code
from focus.simulation.benchmark_receipts import peak_rss_mb
from tools import benchmark_cycle as cycle
from tools import benchmark_session as session


@contextmanager
def instrument():
    counts = Counter()
    producer = {}

    def increment(function, name):
        @wraps(function)
        def call(*args, **kwargs):
            counts[name] += 1
            return function(*args, **kwargs)

        return call

    original_insert = source_store.Sources.put_dataset
    digests = {}

    def capture(repo, ds, data, **kwargs):
        cycle._require(ds.name not in digests)
        digests[ds.name] = [
            ds.rows_captured,
            ds.receipt_status,
            ds.query_sha,
            ds.schema_sha,
            ds.content_sha,
        ]
        return original_insert(repo, ds, data, **kwargs)

    dispatch = cycle._dispatch
    worker = cycle._worker
    cpu = process_time_ns()

    def admitted(services, params):
        # Called after the existing role, scoped connection and database grants check.
        if (
            params["role"] == "source"
            and params["step"] == "acquire_admit"
            and not params.get("replay")
        ):
            from .prepare import producer_pair

            enabled = params["options"]["template_arm"]
            with producer_pair(params["scope"], enabled, producer):
                producer["before_sql"] = dict(counts)
                counts.clear()
                with patch.object(source_store.Sources, "put_dataset", capture):
                    result = dispatch(services, params)
                cycle._require(
                    len(digests) == 46 and digests["master_task_list"][-1] == producer["content_sha"]
                )
                producer["current_feeds"] = digests
                cycle._require(result["fleet_counts"]["all_jobs"] == producer["orders"])
                return result
        return dispatch(services, params)

    def measured(*args, **kwargs):
        nonlocal cpu
        data, inserts = worker(*args, **kwargs)
        metrics = {"calls": dict(counts), "process_ns": process_time_ns() - cpu}
        if producer:
            metrics["producer"] = producer
        cpu = process_time_ns()
        counts.clear()
        return dict(data, outside_receipt=metrics), inserts

    with ExitStack() as patches:
        for module, attr, label in (
            (source_store.Sources, "read_datasets", "journal_reads"),
            (source_store, "decode_gzip", "capture_inflates"),
            (snapshot_store, "decode_gzip", "snapshot_inflates"),
            (plan_store, "decode_gzip", "plan_store_inflates"),
            (snapshot_store.Snapshots, "_read_bound", "bounds"),
            (snapshot_store._AppReplay, "recheck", "rechecks"),
            (snapshot_builder, "rebuild_from_run", "rebuilds"),
            (capture_journal, "_decode", "capture_decodes"),
            (cycle, "load_policy_set", "policy_sets"),
            (graph, "instantiate_template", "graphs"),
        ):
            patches.enter_context(patch.object(module, attr, increment(getattr(module, attr), label)))
        patches.enter_context(patch.object(cycle, "_dispatch", admitted))
        patches.enter_context(patch.object(cycle, "_worker", measured))
        yield


def single():
    with instrument():
        try:
            data, inserts = cycle._worker(strict_loads(sys.stdin.buffer.read()))
            response = {"data": data, "inserts": inserts}
        except Exception as exc:  # noqa: BLE001 - redact login, source details and any SQL
            response = {
                "error": error_code(exc),
                "frames": [(Path(f.filename).name, f.lineno) for f in extract_tb(exc.__traceback__)],
            }
        sys.stdout.buffer.write(canonical_bytes(dict(response, peak_rss_mb=peak_rss_mb())))


def resident():
    cycle._require(os.environ.get("FOCUS_ROLE") == "app")
    with instrument():
        session._main()


if __name__ == "__main__":
    single()
