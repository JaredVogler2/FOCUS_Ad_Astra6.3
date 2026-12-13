import gzip
import hashlib
import json
import resource
import sys
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import process_time
from types import SimpleNamespace

from focus.codec import canonical_bytes, strict_loads
from focus.data.capture_journal import _decode, _encode
from focus.data.datasets import REGISTRY, FixtureDatasetReader


def measure():
    name = "master_task_list"
    spec = REGISTRY[name]
    source = strict_loads(Path("fixtures/inputs/manufacturing_demo/master_task_list.json").read_bytes())
    row = source["rows"][0]
    at = datetime(2026, 10, 26, 10, tzinfo=UTC)
    with TemporaryDirectory() as root:
        rows = [
            dict(
                row,
                LINE_NUMBER=1200 + i % 3,
                SHOP_ORDER_IDENTIFIER="XX" + str(i % 5000 if "--duplicates" in sys.argv else i),
                RECORD_KEY=i,
            )
            for i in reversed(range(20000))
        ]
        source["rows"] = rows
        Path(root, "master_task_list.json").write_bytes(canonical_bytes(source))
        del rows, source
        t = process_time()
        capture = FixtureDatasetReader().capture(spec, Path(root), at)
        t1 = process_time()
        assert len(capture.rows) == 20000
        data = _encode(capture)
        t2 = process_time()
        raw = gzip.decompress(data)
        assert hashlib.sha256(raw).hexdigest() == capture.content_sha
        ds = SimpleNamespace(
            id="d",
            run_id="r",
            source_object=spec.source_object,
            name=name,
            mandatory=spec.required,
            schema_sha=capture.schema_sha,
            receipt_status="ROWS",
            rows_captured=len(capture.rows),
            query_sha=capture.query_sha,
            content_sha=capture.content_sha,
            captured_at=at,
        )
        item = SimpleNamespace(
            dataset=ds,
            receipt=canonical_bytes(
                {
                    "source_run_id": "r",
                    "dataset_id": "d",
                    "schema_version": 1,
                    "columns": spec.projection,
                    "observed_schema": capture.observed_schema,
                    "receipt": capture.receipt,
                    "conversions": capture.conversions,
                    "error_code": None,
                    "error_detail": None,
                    "errors": [],
                }
            ),
        )
        t3 = process_time()
        decoded = _decode(item, "r", raw)
        end = process_time()
        assert capture == decoded
        size = sys.getsizeof(decoded.rows[0]) + (
            sys.getsizeof(decoded.rows[0]._values)
            if hasattr(decoded.rows[0], "_values")
            else sys.getsizeof(dict.fromkeys(spec.projection))
        )
        print(
            json.dumps(
                {
                    "hash": capture.content_sha,
                    "compressed_hash": hashlib.sha256(data).hexdigest(),
                    "capture": t1 - t,
                    "encode": t2 - t1,
                    "decode": end - t3,
                    "container_bytes": size,
                    "peak_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                }
            )
        )


measure()
