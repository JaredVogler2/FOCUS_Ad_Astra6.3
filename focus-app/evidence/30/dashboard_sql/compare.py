"""Paired signed-in reads. Only the stream used by the rollup changes between requests."""

import json
import sys
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from focus.data import performance_store
from focus.web.app import create_app

from ..grade_sql import compare as quarter


def compare_reads(cfg, reader):
    pairs = []
    for i in range(5):
        pair = {}
        for light in (False, True) if i % 2 == 0 else (True, False):
            label = "summary" if light else "original"
            client = create_app(services=quarter.service(cfg, "web", reader)).test_client()
            quarter.require(
                client.post("/auth/demo-login", data={"persona": "manager"}).status_code == 303, "login"
            )
            stream = performance_store._sql_summary if light else performance_store._sql_rows
            with patch.object(performance_store, "_sql_summary", stream):
                pair[label] = quarter.measure(client, quarter.READS["quarter"], times=2)
                body = client.get(
                    quarter.ENDPOINT, query_string={**quarter.READS["quarter"][0], "by": "day"}
                ).json["data"]
                pair[label]["body_sha"] = sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
            print(i, label, pair[label]["elapsed_ns"][0], flush=True)
        quarter.require(pair["summary"]["body_sha"] == pair["original"]["body_sha"], "changed response")
        pairs.append(pair)
    return pairs


if __name__ == "__main__":
    actual = quarter.create_app

    def instrument(*args, **kwargs):
        svc = kwargs["services"]
        if not pairs:
            pairs.extend(compare_reads(svc.settings, svc.repositories.plans.store))
        return actual(*args, **kwargs)

    pairs = []
    with patch.object(quarter, "create_app", instrument):
        results = quarter.run()
    results["pairs"] = pairs
    results["comparison_sha"] = sha256(Path(__file__).read_bytes()).hexdigest()
    Path(sys.argv[1]).write_text(json.dumps(results, sort_keys=True, indent=2) + "\n")
