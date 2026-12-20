"""Reconcile the independent source-only replay without attributing a display or SQL time."""

from datetime import datetime
from importlib import import_module
from pathlib import Path

from focus.codec import strict_loads
from focus.simulation.released_fleet import expected_window

s = import_module("evidence.30.shift_refresh.scenario")
ROOT = Path(__file__).with_name("primary-input")
CAPTURED = {
    "prior": "ddcca2d0d6fac34444ba98650e3ac86f51df878017cbde2cfd8aa29e53b8951a",
    "quiet": "2573c63b06ba165d1b2f005c19b46a62f744bf9d586c0837e595d6cc4c7fb1a5",
    "high": "9add8bb3ccb4042d1c736afb290924e6f073343fa3110a8ddb2f8dc3814ae27a",
}


def read(scenario, arm, mode):
    obs = strict_loads((ROOT / f"{scenario}-{arm}.json").read_bytes())
    assert obs["scope"] == "master orders only"
    assert obs["synthetic"] is True and obs["display_verified"] is False
    assert (obs["scenario"], obs["arm"], obs["aircraft"]) == (scenario, arm, 50)
    inventory = expected_window(s.PRIMARY)
    assert obs["baseline"] == inventory["visible_baseline"] == 124706
    assert obs["rework"] == inventory["visible_rework"] == 10294
    r = obs["receipt"]
    assert r["rows"] == obs["baseline"] + obs["rework"] == s.PRIMARY
    assert r["content_sha"] == CAPTURED[scenario] and r["mode"] == mode
    if arm != "full":
        t = datetime.fromisoformat
        cut = s.CUTOFF if scenario == "prior" else s.NEXT
        assert t(r["cutoff_utc"]) == cut
        assert t(r["start_utc"]) == min(cut, t(r["first_pull_utc"]))
        assert t(r["captured_at_utc"]) >= max(cut, t(r["first_pull_utc"]))
        assert r["approved_stage_receipt"] is False and r["other_full_reads"] == 44
        assert r["revision"] == (1 if scenario == "prior" else 2)
        assert r["generation"] == "synthetic-shift-v1"
        assert (
            min(r[k] for k in ("producer_us", "apply_and_check_us", "reconstruct_us", "proof_bytes"))
            > 0
        )
    return r


def test_three_order_populations_and_damaged_stream_recovery():
    source = strict_loads((ROOT / "checkout.json").read_bytes())
    assert source["commit"] == "e492c137989f8b6c62bb7d298e72f888d00fa366"
    assert source["dirty"] is source["display_verified"] is False
    assert source["jobs"] == s.PRIMARY and source["synthetic"] is True
    prior = read("prior", "prior", "full")
    assert prior["changes"] is None and prior["payload_bytes"] == prior["full_bytes"] == 60529409
    for case, count, full, delta in (
        ("quiet", 2, 60529452, 487786),
        ("high", 80553, 61339442, 48102495),
    ):
        control = read(case, "full", "direct_sql")
        valid = read(case, "changes", "changes")
        recovered = read(case, "bad-delta", "full_recovery")
        assert control["content_sha"] == valid["content_sha"] == recovered["content_sha"]
        assert (
            valid["changes"]
            == recovered["changes"]
            == {
                "backdated": True,
                "departed_line": 1251,
                "new_line": 1250,
                "inserted": 744,
                "deleted": 744,
                "updated": count,
                "unchanged": s.PRIMARY - 744 - count,
                "withdrawn": s.WITHDRAWN,
            }
        )
        assert valid["full_bytes"] == recovered["full_bytes"] == full
        assert valid["payload_bytes"] == delta
        assert recovered["payload_bytes"] == full + delta
        assert valid["proof_bytes"] == recovered["proof_bytes"] == 1724


def test_initial_snapshot_is_not_a_shift_verdict_and_unstaffed_boards_stay_failed():
    review = import_module("evidence.30.shift_refresh.verify")
    prior = review.verify(strict_loads((ROOT.parent / "pilot-2.initial.json").read_bytes()))
    assert prior["clocks"]["cycle"] == "initial" and prior["clocks"]["lead_900s"] is None
    assert prior["timeline"]["lead"]["elapsed_us"] == 147518576
    assert prior["clocks"]["forecast_us"] == 80001000
    assert prior["clocks"]["forecast_from_start_us"] == 228529000
    assert prior["timeline"]["manager"]["elapsed_us"] == 239160312
    assert not prior["search"]["EXECUTABLE"]["repeatable"]
    failures = strict_loads((ROOT.parent / "pilot-2.failure.json").read_bytes())
    assert failures["jobs"] == prior["jobs"] == s.PILOT
    assert failures["commit"] == prior["commit"] and failures["display_verified"] is False
    assert len(failures["cycles"]) == 8
    for scenario, reused in (("high", 152), ("quiet", 384)):
        signatures = set()
        for arm in ("full", "changes", "reuse", "bad-delta"):
            entry = failures["cycles"][scenario + "-" + arm]
            assert entry["error"] == "BOARD_CREW_MISSING" and entry["step"] == "board_dispatch"
            obs = entry["source"]
            assert obs["feeds"] == 46 and obs["reused"] + obs["recomputed"] == s.PILOT
            assert obs["reused"] == (reused if arm == "reuse" else 0)
            signatures.add((obs["derived_sha"], obs["exchange"]["content_sha"]))
        assert len(signatures) == 1


def test_failed_turnover_audits_never_enter_normal_comparisons():
    review = import_module("evidence.30.shift_refresh.verify")
    prior = review.verify(strict_loads((ROOT.parent / "pilot-3.initial.json").read_bytes()))
    failures = strict_loads((ROOT.parent / "pilot-3.failure.json").read_bytes())
    diagnostics = strict_loads((ROOT.parent / "pilot-3.diagnostic.json").read_bytes())
    assert failures["commit"] == prior["commit"] == diagnostics["commit"]
    assert not failures["display_verified"] and not diagnostics["verified_cycle"]
    assert prior["clocks"]["lead_900s"] is None and prior["clocks"]["cycle"] == "initial"
    assert prior["timeline"]["lead"]["elapsed_us"] == 158514243
    assert prior["timeline"]["manager"]["elapsed_us"] == 241996348
    assert prior["clocks"]["forecast_from_start_us"] == 231990000
    assert len(failures["cycles"]) == 8
    for row in failures["cycles"].values():
        assert row["error"] == "DELIVERY_RECEIPT_MISSING" and row["step"] == "audit"
        assert not row["partial_board"]["verified_cycle"]
        board = row["partial_board"]["frame"]
        assert board["checked"] == board["counts"]["dispatchable"] == 1
        assert board["required_skips"] == 0 and board["team"] == "PROD-09"
        assert board["prior_forecast"]["head_version"] == 1
    assert sum(row[3] for row in diagnostics["delivery"]["rows"] if row[0] == 2) == 51
    assert sum(row[2] for row in diagnostics["forecast"]["rows"]) == 389
