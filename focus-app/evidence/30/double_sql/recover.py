"""Requery the same synthetic input on a new server and interrupt executable signing once."""

import json
import sys
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tools.benchmark_replica import sample_config

from . import compare


def run(out):
    replica = compare.replica

    @contextmanager
    def independent_scope(root):
        with replica(root) as (cfg, *rest):
            yield (sample_config(cfg, 1), *rest)

    with (
        patch.object(compare, "replica", independent_scope),
        patch.dict(compare.OPTIONS, sample=1),
    ):
        doc = compare.run(out)
    sample = doc["sample"]
    compare._require(sample["recovered"] is True and sample["same_key_replay"]["unchanged"] is True)
    doc["recovery_driver_sha"] = sha256(Path(__file__).read_bytes()).hexdigest()
    return doc


if __name__ == "__main__":
    print(json.dumps(run(Path(sys.argv[1])), indent=2, sort_keys=True))
