"""Can readiness records upload while the same immutable admission is encoded?"""

import json
import os
import sys
import traceback
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns
from unittest.mock import patch

from focus import frame_kernel
from focus.codec import canonical_bytes, strict_loads
from focus.data import acquisition, snapshot_builder, sql
from focus.data.source_store import _GAP_FIELDS, Sources
from focus.data.sql_store import SqlStore
from focus.simulation.benchmark_failures import error_code
from focus.simulation.benchmark_receipts import peak_rss_mb
from tools import benchmark_cycle as cycle
from tools.benchmark_cycle import _require

from ..set_insert.compare import _owner
from ..transport_next.compare import run
from .join import measure


class Cancel(Exception):
    """Expected rollback of a private transaction, including every gap insert."""


class Rollback(SqlStore):
    @contextmanager
    def transaction(self):
        with super().transaction() as cur:
            owner = _owner(cur)
            yield cur
            _require(owner == _owner(cur))
            raise Cancel


def readback(store, rid, gaps):
    columns = ",".join(_GAP_FIELDS)
    with store.transaction() as cur:
        cur.execute(
            f"SELECT GapSeq,{columns} FROM {store.resolve('focus.ReadinessGap')} WHERE SourceRunId=%s ORDER BY GapSeq",
            (rid,),
        )
        for seq, gap in enumerate(gaps, 1):
            _require(
                cur.fetchone()
                == (
                    seq,
                    gap.code,
                    gap.scope,
                    gap.effect,
                    gap.detail,
                    gap.dataset,
                    gap.decision_ref,
                    gap.line,
                    gap.entity_key,
                ),
                "GAP_CHANGED",
            )
        _require(cur.fetchone() is None, "GAP_COUNT_CHANGED")


def compare(params):
    _require(
        params["step"] == "acquire_admit"
        and params["role"] == "source"
        and params["options"]["size"] == 1
    )
    params["options"].update(engine="native", binary_source=True)
    original = acquisition._admit_and_publish
    tests = []
    evidence = {}

    def trial(handle, stage, request):
        _require(not tests and handle.run.status == "CAPTURING" and handle.run.mode == "FIXTURE")
        deps = handle.deps
        source = deps.repo
        store = source.store
        _require(isinstance(store, SqlStore) and store.factory.settings.role == "source")
        rid = handle.run.id

        def admission(*args):
            admitted = snapshot_builder._admit_readback(*args)
            gaps = admitted.gaps
            _require(admitted.reconciliation.ok and type(gaps) is tuple and len(gaps) > 10000)
            soft = Sources(Rollback(store.factory, store.catalog))

            def write():
                with sql.observe_bulk_inserts() as received, sql.binary_insert_trial() as counts:
                    try:
                        soft.put_gaps(rid, gaps)
                    except Cancel:
                        pass
                    else:
                        raise ValueError("ROLLBACK_MISSING")
                (batch,) = received
                _require(
                    batch["table"] == "focus.ReadinessGap"
                    and counts["rows"] == batch["rows"] == len(gaps)
                    and counts["inserts"] == batch["batches"] > 1
                )
                return counts

            def prepare():
                with frame_kernel.initial_writer():
                    snap = snapshot_builder.build_snapshot(admitted, max_bytes=deps.snapshots.limit)
                _require(snap.gaps is gaps)
                rows = acquisition.projection_rows(snap)
                with frame_kernel.initial_writer():
                    manifest = acquisition.projection_manifest(rows)
                return {
                    "snapshot": snap.id,
                    "manifest": manifest.sha256,
                    "bytes": len(snap.payload.raw),
                }

            for parallel in (False, True, True, False):
                value, proof, timing = measure(prepare, write, parallel=parallel)
                _require(not source.read_gaps(rid) and source.read_run(rid).status == "CAPTURING")
                tests.append(
                    {
                        "parallel": parallel,
                        "timing": timing,
                        "inputs": value,
                        "write": proof,
                        "remaining": 0,
                    }
                )
                _require(tests[0]["inputs"] == value and tests[0]["write"] == proof)
            evidence.update(rid=rid, gaps=gaps)
            return admitted

        with patch.object(acquisition, "_admit_readback", admission):
            result = original(handle, stage, request)
        _require(result.snapshot_id == tests[0]["inputs"]["snapshot"] and result.head_version == 1)
        manifest = strict_loads(source.read_evidence(rid).manifest)
        _require(manifest["snapshot"]["projection_manifest_sha"] == tests[0]["inputs"]["manifest"])
        start = perf_counter_ns()
        readback(store, rid, evidence.pop("gaps"))
        evidence["readback_ns"] = perf_counter_ns() - start
        return result

    with (
        patch.object(snapshot_builder, "_DENSE_JOBS", 1),
        patch.object(snapshot_builder, "_SHARED_JOBS", 1),
        patch.object(acquisition, "_admit_and_publish", trial),
    ):
        data, inserts = cycle._worker(params)
    (actual,) = (x for x in inserts if x["table"] == "focus.ReadinessGap")
    _require(
        len(tests) == 4
        and data["fleet_counts"]["all_jobs"] == 4688
        and actual["rows"] == tests[0]["write"]["rows"]
        and actual["json_bytes"] == tests[0]["write"]["batch_bytes"]
    )
    return {
        "trials": tests,
        "committed": actual,
        "fleet": data["fleet_counts"],
        "readback_ns": evidence["readback_ns"],
        "peak_mib": peak_rss_mb(),
        "files": {
            f: sha256(Path(__file__).with_name(f).read_bytes()).hexdigest()
            for f in ("run.sh", "join.py", "compare.py")
        },
    }


if __name__ == "__main__":
    if os.environ.get("FOCUS_ROLE") == "source":
        try:
            result = compare(strict_loads(sys.stdin.buffer.read()))
        except Exception as exc:  # noqa: BLE001 - sanitize driver errors
            result = {
                "error": error_code(exc)
                + " "
                + " ".join(
                    f"{Path(f.filename).name}-{f.lineno}"
                    for f in traceback.extract_tb(exc.__traceback__)
                )
            }
        sys.stdout.buffer.write(canonical_bytes(result) + b"\n")
    else:
        print(json.dumps(run(module="evidence.30.parallel_sql.compare"), indent=2, sort_keys=True))
