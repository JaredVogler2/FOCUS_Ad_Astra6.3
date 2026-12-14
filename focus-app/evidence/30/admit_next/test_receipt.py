"""Cross-check the archived evidence comparison independently of host speed."""

import json
from hashlib import sha256
from pathlib import Path
from statistics import median


def test_admission_pairs():
    folder = Path(__file__).parent
    receipt = json.loads((folder / "results.json").read_bytes())
    assert receipt["synthetic"] and receipt["dated"] and receipt["cs722"]
    assert receipt["aircraft"] == 1
    assert receipt["pairs"] == 6
    assert receipt["source_sha"]["driver"] == sha256((folder / "compare.py").read_bytes()).hexdigest()
    assert receipt["source_sha"]["trial"] != receipt["source_sha"]["control"]
    assert receipt["peak_rss_kib"] * 1024 <= receipt["limit_bytes"]
    assert receipt["facts"]["snapshot_bytes"] > 0
    first = receipt["warmup_counts"]["control"]
    second = receipt["warmup_counts"]["trial"]
    assert first["evidence"] == second["evidence"] == 32927
    assert first["utc"] == second["utc"] == 32585
    assert first["convert"] > second["convert"]
    for key in ("wall_ns", "cpu_ns", "refs_cpu_ns", "refs_wall_ns"):
        for variant in ("control", "trial"):
            rows = receipt["samples"][variant]
            assert len(rows) == receipt["pairs"]
            assert min(row[key] for row in rows) > 0
            assert median(row[key] for row in rows) == receipt["medians"][variant][key]
        pairs = zip(receipt["samples"]["control"], receipt["samples"]["trial"], strict=True)
        assert receipt["trial_wins"][key] == sum(b[key] < a[key] for a, b in pairs)
