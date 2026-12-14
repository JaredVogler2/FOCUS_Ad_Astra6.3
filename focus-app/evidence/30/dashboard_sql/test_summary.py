"""Recheck paired cold and repeat SQL responses independently of elapsed time."""

from hashlib import sha256
from importlib import import_module
from pathlib import Path

from focus.codec import strict_loads

STUDY = import_module("evidence.30.grade_sql.compare")
HERE = Path(__file__).resolve().parent


def test_summary_response_parity():
    record = strict_loads((HERE / "receipt.json").read_bytes())
    assert record["synthetic"] and record["seed_ns"] > 0
    assert record["comparison_sha"] == sha256((HERE / "compare.py").read_bytes()).hexdigest()
    assert record["driver_sha"] == sha256(Path(STUDY.__file__).read_bytes()).hexdigest()
    assert len(record["pairs"]) == 5
    expected = STUDY.reference(*STUDY.READS["quarter"])
    for trial in record["pairs"]:
        assert trial.keys() == {"summary", "original"}
        assert trial["summary"]["body_sha"] == trial["original"]["body_sha"]
        for result in trial.values():
            assert expected.items() <= result.items()
            assert result["stamp"] == record["reads"]["quarter"]["stamp"]
            assert len(result["elapsed_ns"]) == 2 and min(result["elapsed_ns"]) > 0
            assert result["repeat_median_ns"] == result["elapsed_ns"][1]
            assert result["response_bytes"] == trial["original"]["response_bytes"]
    for name, spec in STUDY.READS.items():
        assert STUDY.reference(*spec).items() <= record["reads"][name].items()
    assert record["revised_shift"]["stamp"] != record["reads"]["one_shift"]["stamp"]
    assert record["revised_shift"]["score"] == "71.7"
    assert record["lead_quarter"]["score"] == "74.6" and record["other_team_status"] == 403
