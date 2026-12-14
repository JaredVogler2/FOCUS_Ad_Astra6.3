"""Check archived observations without rerunning placement or timing the test host."""

import json
from hashlib import sha256
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
RECEIPT = json.loads((HERE / "results.json").read_bytes())
ARMS = ["before", "after"]
CLOCKS = ("cpu_ns", "wall_ns")


def test_pinned_drivers_and_inputs():
    source = RECEIPT["source"]
    assert RECEIPT["synthetic"] is True and RECEIPT["hashseed"] == 42
    assert source["base"] == "5d2f9f924a41dfb5ee509f171c24cf9ad8d847a9"
    paired = HERE.parent / "immediate_next/compare.py"
    assert source["driver_sha256"] == sha256((HERE / "compare.py").read_bytes()).hexdigest()
    assert source["paired_driver_sha256"] == sha256(paired.read_bytes()).hexdigest()
    assert source["before"].keys() == source["after"].keys()
    assert [p for p in source["before"] if source["before"][p] != source["after"][p]] == [
        "focus/engine/max/optimizer/slots.py"
    ]
    cases = RECEIPT["cases"]
    assert set(cases) == {"shared", "demand"}
    assert cases["shared"]["snapshot"] != cases["demand"]["snapshot"]
    assert cases["shared"]["policy_sha256"] == cases["demand"]["policy_sha256"]
    assert cases["shared"]["spec"]["team_count"] == 1
    assert cases["demand"]["spec"] == {**cases["shared"]["spec"], "team_count": None}
    assert sum(case["trial"]["calls"]["rust"] for case in cases.values()) == 137738


def _durations(samples, order):
    assert [s["arm"] for s in samples] == order
    assert all(s[k] > 0 for s in samples for k in CLOCKS)
    return {arm: {k: median(s[k] for s in samples if s["arm"] == arm) for k in CLOCKS} for arm in ARMS}


def _seconds(durations):
    return " | ".join(" → ".join(f"{durations[arm][k] / 1e9:.3f}" for arm in ARMS) for k in CLOCKS)


def test_saved_statistics_reproduce_both_tables():
    rows = (HERE / "README.md").read_text(encoding="utf-8").splitlines()
    for name, label in (("shared", "1 team"), ("demand", "30 teams")):
        case = RECEIPT["cases"][name]
        decoder = case["decoder_python"]
        timings = _durations(decoder["samples"], (ARMS + ARMS[::-1]) * 2)
        assert timings == decoder["median_ns"]
        attempts = decoder["attempts"]
        assert attempts["before"] > attempts["after"] == decoder["placements"]
        counts = f"{attempts['before']:,} → {attempts['after']:,} | {decoder['placements']:,}"
        assert f"| {label} | {counts} | {_seconds(timings)} |" in rows
        for purpose, trial in case["full_native_trial"].items():
            order = ARMS if purpose == "EXECUTABLE" else ARMS[::-1]
            times = _durations(trial["samples"], order)
            facts = trial["matched"]
            counts = f"{facts['assignments']:,} | {facts['unpriced']}"
            assert f"| {label} | {purpose.title()} | {counts} | {_seconds(times)} |" in rows


def test_recorded_paired_decisions_and_independent_checks():
    # The paired driver writes a single matched record only after both arms agree.
    # Pin all four records, including PATH pairs, FINAL proofs, decisions and exact cents.
    matched_sha = {
        "shared": "a086b01dcb0129bc126cfb9d2167a7b95719992e902a0e800bf42ebf4362bb50",
        "demand": "e994305be67c1fbc47223a5f108b9a9fd66ebf3c9ca5901f10d55ff8ae30d729",
    }
    for name, case in RECEIPT["cases"].items():
        fleet, trial = case["fleet"], case["trial"]
        assert trial["used"] == "native" and trial["protocol"] == 3
        assert trial["fallbacks"] == 0 and trial["calls"]["rust"] > 0
        matched = {p: t["matched"] for p, t in case["full_native_trial"].items()}
        assert set(matched) == {"EXECUTABLE", "FORECAST"}
        for purpose, facts in matched.items():
            checks = facts["checks"]
            assert facts["violations"] == facts["required_skips"] == 0
            assert len(facts["retained"]) == 2
            assert facts["dispositions"] == checks["E_INVENTORY"] == fleet["all_jobs"] == 5794
            assert checks["V2"] == fleet["edges"]
            assert checks["E_ECONOMICS"] == fleet["aircraft"] == 50
            assert checks["E_CAPABILITY"] == facts["assignments"]
            assert checks["V6"] == facts["duties"]
            assert facts["unpriced"] == (38 if purpose == "EXECUTABLE" else 0)
        payload = json.dumps(matched, sort_keys=True, separators=(",", ":")).encode()
        assert sha256(payload).hexdigest() == matched_sha[name]
