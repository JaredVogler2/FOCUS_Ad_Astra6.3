"""Positive control for the S2 absence, using only new synthetic certificate evidence."""

import json
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from focus.codec import canonical_bytes

trial = import_module("evidence.17.fleet.trial")
real_inputs = trial.inputs
SPARE = "FX-A2-007"


def inputs(cutoff, zone, completed, absent):
    fixture, facts = real_inputs(cutoff, zone, completed, absent)
    if absent:
        assert absent == "FX-A2-001"
        rows = fixture.datasets["mechanic_certs"]["rows"]
        assert {
            r["BEMS_ID"]
            for r in rows
            if r["BEMS_ID"].startswith("FX-A2-") and r["CERT_CODE"] == "SKILL"
        } == {f"FX-A2-{i:03}" for i in range(1, 5)}
        base = next(r for r in rows if r["BEMS_ID"] == SPARE and r["CERT_CODE"] == "BASE")
        assert not any(r["BEMS_ID"] == SPARE and r["CERT_CODE"] == "SKILL" for r in rows)
        fresh = dict(base, CERT_CODE="SKILL", LAST_CERT_DATE="2026/10/26")
        rows.append(fresh)
        facts["extra_certification"] = fresh
    return fixture, facts


def run(root):
    negative = json.loads(Path(__file__).with_name("mechanic.json").read_bytes())
    with patch.object(trial, "inputs", inputs):
        result = trial.trial(root, "mechanic")
    record = json.loads(canonical_bytes(result))
    for field in ("absence", "accepted_prior", "progress_digest", "profile"):
        assert record[field] == negative[field]
    for field in ("source_run", "snapshot", "decision_digest"):
        assert record["full"][field] == negative["full"][field]
    assert record["repair"]["facts"] == {
        **negative["repair"]["facts"],
        "extra_certification": record["repair"]["facts"]["extra_certification"],
    }
    repair = record["repair"]
    assert repair["scheduling"]["dispositions"] == {"SCHEDULED": 788, "VERIFIED_COMPLETE": 12}
    assert repair["economics"]["unknown_completions"] == 0
    assert (
        repair["economics"]["known_subtotal_cents"]
        == record["full"]["economics"]["known_subtotal_cents"]
    )
    assert repair["planning"]["kept"] == repair["planning"]["hints"] == 950
    assert len(record["commitment_changes"]) == 8
    affected = [row for row in record["affected"] if row["outcome"] != "MERGED"]
    assert len(affected) == len({row["line"] for row in affected}) == 8
    assert all(
        row["outcome"] == "CREW_CHANGED"
        and SPARE in row["new_crew"]
        and row["new_start"] == row["previous_start"]
        for row in affected
    )
    return result


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        print(canonical_bytes(run(Path(tmp))).decode())
