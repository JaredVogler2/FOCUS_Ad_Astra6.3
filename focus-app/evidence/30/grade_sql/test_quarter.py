"""Independently sum scoped standard minutes and check both signed-in API results."""

from hashlib import sha256
from importlib import import_module
from pathlib import Path
from statistics import median

from focus.codec import strict_loads

study = import_module("evidence.30.grade_sql.compare")
HERE = Path(__file__).resolve().parent


def test_quarter():
    doc = strict_loads((HERE / "receipt.json").read_bytes())
    assert doc["synthetic"] is True and doc["seed_ns"] > 0
    assert doc["driver_sha"] == sha256((HERE / "compare.py").read_bytes()).hexdigest()
    assert doc["process_kib_peak"] >= doc["process_kib_before"] > 0
    reads = doc["reads"]
    assert reads.keys() == study.READS.keys()
    assert len({r["stamp"] for r in reads.values()}) == 1
    assert reads["quarter"]["team_shifts"] == 8280 and reads["quarter"]["job_groups"] == 2760
    assert reads["quarter"]["score"] == "75.0" and reads["one_shift"]["score"] == "75.1"
    for name, facts in reads.items():
        expected = study.reference(*study.READS[name])
        assert expected.items() <= facts.items()
        assert facts["response_bytes"] > 0 and facts["jobs_bytes"] > 0
        for key, med in (("elapsed_ns", "repeat_median_ns"), ("jobs_ns", "jobs_repeat_median_ns")):
            vals = facts[key]
            assert len(vals) == 4 and min(vals) > 0 and median(vals[1:]) == facts[med]
    revised = doc["revised_shift"]
    assert revised["stamp"] != reads["one_shift"]["stamp"] and revised["score"] == "71.7"
    assert study.reference(*study.READS["one_shift"], revised=True).items() <= revised.items()
    assert doc["other_team_status"] == 403
    assert (
        study.reference(*study.READS["team_quarter"], revised=True).items()
        <= doc["lead_quarter"].items()
    )
