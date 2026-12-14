"""Repeat the six typed inventory comparisons against the pre-change revision."""

import json
import os
import resource
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from ..chunks import compare as inventory
from .compare import BASE, LIMIT, require


def main():
    require(os.environ.get("PYTHONHASHSEED") == "42" and __debug__)
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    resource.setrlimit(resource.RLIMIT_AS, (LIMIT, LIMIT))
    with patch.object(inventory, "BASE", BASE):
        results = inventory.run()
    for name in ("inventory.py", "compare.py"):
        driver = Path(__file__).with_name(name)
        results["source_sha256"][str(driver.relative_to(inventory.ROOT))] = sha256(
            driver.read_bytes()
        ).hexdigest()
    print(json.dumps(results, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
