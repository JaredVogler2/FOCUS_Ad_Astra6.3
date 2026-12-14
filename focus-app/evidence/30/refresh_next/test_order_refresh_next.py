"""Check the retained 50-aircraft receipt and run both import paths on one aircraft."""

import json
from importlib import import_module
from pathlib import Path

probe = import_module("evidence.30.refresh_next.measure")
HERE = Path(__file__).parent


def _verify(doc, prior, inserted, updated, deleted):
    assert doc["synthetic"] is True and doc["fingerprints"] == probe._fingerprints()
    inputs = doc["inputs"]
    base, full, changes = (inputs[k] for k in ("base", "full", "changes"))
    assert base["rows"] == prior and full["rows"] == prior + inserted - deleted
    assert changes == {
        **full,
        "base_cutoff_utc": base["cutoff_utc"],
        "base_sha": base["content_sha"],
        "changes_sha": changes["changes_sha"],
    }
    assert all(min(v.values()) > 0 for v in inputs["timings"].values())
    for trial in doc["trials"]:
        assert all(min(v.values()) > 0 for v in trial["timings"].values())
        steps = trial["result"]
        assert set(steps) == {
            "initialize",
            "apply",
            "reimport",
            "reconcile",
            "export_prior",
            "export_fresh",
            "export_changed",
        }
        for step, result in steps.items():
            expected = base if step in {"initialize", "export_prior"} else full
            assert result["approved_stage_receipt"] is False
            assert all(result[k] == expected[k] for k in ("content_sha", "cutoff_utc", "rows"))
        assert steps["initialize"]["inserted"] == prior
        assert steps["reimport"]["inserted"] == full["rows"]
        assert [steps["apply"][k] for k in ("inserted", "updated", "deleted")] == [
            inserted,
            updated,
            deleted,
        ]
        assert trial["versions"] == {"active": full["rows"], "retained": prior + inserted + updated}
        assert trial["readback_sha"] == {
            "export_changed": full["content_sha"],
            "export_fresh": full["content_sha"],
            "export_prior": base["content_sha"],
        }
        sizes = trial["bytes"]
        assert sizes["export_changed"] == sizes["export_fresh"] == inputs["bytes"]["full"]
        assert sizes["export_prior"] == inputs["bytes"]["prior"]
        assert 0 < sizes["initialize"] <= sizes["apply"] == sizes["reconcile"]
        assert sizes["reimport"] > 0


def test_fifty_aircraft_receipt():
    doc = json.loads((HERE / "results.json").read_bytes())
    reference = json.loads((HERE.parent / "delta_next" / "mixed.json").read_bytes())
    assert doc["aircraft"] == 50
    assert [t["full_first"] for t in doc["trials"]] == [False, True, False]
    assert doc["inputs"]["changes"] == reference["confirmation"]
    assert doc["inputs"]["bytes"] == {
        "prior": reference["sizes"]["prior"],
        "changes": reference["sizes"]["changes"],
        "full": reference["sizes"]["orders"],
    }
    assert doc["inputs"]["full"]["content_sha"] == (
        "9dd246e675d1ac63c8977a1199f56a046781c4395915326ff7f20fe0fb925004"
    )
    _verify(doc, 204675, 9225, 500, 3)


def test_live_single_aircraft_cut_and_history(tmp_path):
    doc = probe.run(tmp_path, aircraft=1, repeats=1)
    _verify(doc, 4575, 75, 50, 1)
