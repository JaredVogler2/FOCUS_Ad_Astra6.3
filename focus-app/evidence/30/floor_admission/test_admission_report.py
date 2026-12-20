"""Compare the entire clean calibration measurement and the six failure receipts."""

from importlib import import_module
from pathlib import Path

from focus.codec import strict_loads
from focus.config import load_settings
from focus.policy import load_policy_set
from tools.scoring_lab.report import LABEL

verify = import_module("evidence.30.floor_admission.verify")
ROOT = Path(__file__).parent


def test_validated_calibration_matches_original_report_and_rejects_missing_evidence():
    base = strict_loads((ROOT / "control-82bfd92.json").read_bytes())
    result = strict_loads((ROOT / "verified-6d7d71b.json").read_bytes())
    assert base["synthetic"] and result["synthetic"] and not base["dirty"] and not result["dirty"]
    assert base["commit"].startswith("82bfd92") and result["commit"].startswith("6d7d71b")
    assert base["label"] == LABEL and base["source"] == "sim"
    assert base["hardware"] == result["hardware"]
    data = result["data"]
    assert base.keys() == data.keys() | {"source", "label", "commit", "source_sha", "dirty", "hardware"}
    assert data == {k: base[k] for k in data}
    policy = load_policy_set(load_settings({})).grading
    assert policy.policy_key == "grading-demo-v2"
    assert data["grading_policy_sha"] == policy.semantic_sha
    assert data["grading_policy_id"] == policy.policy_id
    assert data["team_shifts"] == 42 and data["status"] == {"neutral": 24, "demonstration": 18}
    assert (
        result["database_sha"]
        == ["fa00ee08b8dd1a7a078ba0552ced7450a3bc3013c668ea5806feb9e462698da8"] * 2
    )
    assert result["blocked"] == [
        {"sql": statement, "changed": count, "error": "UNVALIDATED_SIMULATION"}
        for statement, count in zip(verify.FAILURES, [12, 12, 12, 6, 1, 12], strict=True)
    ]
