"""Cross-check both plan purposes against the preceding archived 30-team case."""

import json
from hashlib import sha256
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent


def test_paired_search_preserves_all_decisions_and_native_use():
    report = json.loads((HERE / "results.json").read_bytes())
    prior = json.loads((HERE.parent / "slot_next/results.json").read_bytes())["cases"]["demand"]
    assert report["synthetic"] is True and report["base"] == "34efed7"
    assert report["driver_sha"] == sha256((HERE / "compare.py").read_bytes()).hexdigest()
    assert report["spec"] == {**prior["spec"], "team_count": 30}
    assert report["policy"] == prior["policy_sha256"]
    assert report["snapshot"] == prior["snapshot"]
    assert report["fleet"] == prior["fleet"]
    assert set(report["solves"]) == {"EXECUTABLE", "FORECAST"}
    arms = ["before", "after"]
    for purpose, solve in report["solves"].items():
        order = arms if purpose == "EXECUTABLE" else arms[::-1]
        assert [s["arm"] for s in solve["samples"]] == order
        assert all(s["wall_ns"] > 0 and s["cpu_ns"] > 0 for s in solve["samples"])
        matched = solve["matched"]
        facts = matched["facts"]
        assert facts == prior["full_native_trial"][purpose]["matched"]
        assert facts["required_skips"] == facts["violations"] == 0
        assert facts["checks"]["V2"] == report["fleet"]["edges"]
        assert facts["checks"]["E_INVENTORY"] == report["fleet"]["all_jobs"]
        assert facts["checks"]["E_ECONOMICS"] == 50
        assert matched["usage"]["used"] == "native" and not matched["usage"]["fallbacks"]
    decoder = report["decoder"]
    assert decoder["attempts"] == decoder["bookings"] == prior["decoder_python"]["placements"]
    before, after = (decoder["counts"][arm] for arm in arms)
    assert before["sweeps"] == after["sweeps"] == decoder["usage"]["calls"]["rust"]
    assert not decoder["usage"]["fallbacks"]
    assert before["members"] > after["members"] > 0
    assert before["bundle_intervals"] > after["bundle_intervals"] > 0
    samples = decoder["samples"]
    assert [s["arm"] for s in samples] == (arms + arms[::-1]) * 2
    for arm in arms:
        for metric in ("cpu_ns", "wall_ns"):
            times = [s[metric] for s in samples if s["arm"] == arm]
            assert min(times) > 0 and median(times) == decoder["medians"][arm][metric]
