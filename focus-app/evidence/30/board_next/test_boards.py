"""Offline regression checks. No SQL, live queries, browser or new schedule required."""

from datetime import datetime, timedelta
from decimal import Decimal
from importlib import import_module
from pathlib import Path

import pytest

from focus.codec import canonical_bytes, strict_loads

archive = import_module("evidence.30.board_next.audit")
HERE = Path(__file__).resolve().parent
PROFILES = ("control", "cs722", "resident")


@pytest.fixture(scope="module", params=PROFILES)
def receipt(request):
    return request.param, archive.audit(request.param)


def test_complete_scoped_cycles(receipt):
    profile, doc = receipt
    window = doc["release_window"]
    assert window["scope"] == "RELEASED_JOBS_ONLY" and window["volume"] == "REDUCED_DEMO"
    assert window["visible_baseline"] == 2688
    assert window["visible_rework"] == (352 if profile == "control" else 209)
    assert window["awaiting_station_load"] == 2016
    assert window["station_loaded"] + 2016 == doc["fleet_counts"]["open_jobs"]
    assert doc["seed"] == doc["config"]["optimizer_seed"] == 2601027
    samples = doc["samples"]
    assert [s["recovered"] for s in samples] == [False, True, False]
    assert samples[1]["same_key_replay"]["unchanged"] is True
    for key in ("plan_id", "manifest_sha", "actions_sha", "goal_sha", "source_run_id"):
        assert len({s["executable_board"][key] for s in samples}) == 3
    for sample in samples:
        board = sample["executable_board"]
        assert board["team"] == "PROD-01" and board["persona"] == "lead-prod-01"
        assert board["required_skips"] == board["counts"]["unchecked"] == 0
        assert sample["display"]["rows"] == 50 and sample["display"]["plan_id"] == board["plan_id"]
        assert sample["receipts"]["sign_accept_forecast"]["delivery_observations"] == 50
        assert sample["receipts"]["schedule_forecast"]["dispositions"] == {
            "CONDITIONAL": window["visible_jobs"]
        }
        for purpose in ("EXECUTABLE", "FORECAST"):
            assert sample["acceleration"]["sweeps"][purpose]["rust"] > 0
            proofs = sample["validation"][purpose]
            assert set(proofs) == {"candidate", "serialized", "detached", "readback"}
            for proof in proofs.values():
                assert proof["valid"] and proof["required_skips"] == proof["violations"] == 0
                assert proof["checks"]["E_INVENTORY"] == window["visible_jobs"]
                assert proof["checks"]["E_ECONOMICS"] == 50
                assert set(proof["vacuous"]) == {"E_COMMITMENT"}


def test_cut_to_displays_and_replay(receipt):
    _, doc = receipt
    for s in doc["samples"]:
        pull = datetime.fromisoformat(s["receipts"]["acquire_admit"]["first_pull_utc"])
        cut = datetime.fromisoformat(s["window"]["data_cut_utc"])
        shift = datetime.fromisoformat(s["window"]["target_shift_start_utc"])
        assert shift == cut + timedelta(minutes=20)
        # SQL's lease clock is separate from the synthetic timeline.
        assert "ACQUISITION_CLOCK_MISMATCH" in s["window"]["flags"]
        assert s["window"]["pipeline_overhead_seconds"] is None
        assert s["report"]["engineering"]["authorized_display_utc"] is None
        for name, data, engineering in (
            ("board_display", s["executable_board"], s["executable_board"]["engineering"]),
            ("display", s["display"], s["engineering"]),
        ):
            seen = datetime.fromisoformat(data["observed_utc"])
            elapsed = (seen - min(cut, pull)) // timedelta(microseconds=1)
            assert Decimal(engineering["elapsed_seconds"]) * 1_000_000 == elapsed <= 900_000_000
            assert seen <= shift and engineering["display_by_shift_start"] is True
            timing = s["timings"][name]
            assert timing["role"] == "reader"
            assert (
                0
                <= timing["cumulative_ms"] - (seen - cut) // timedelta(milliseconds=1)
                <= timing["wall_ms"] + 1
            )
        post = s["total_ms"] - s["wall_through_browser_shutdown_ms"]
        if s["recovered"]:
            assert 0 < s["same_key_replay"]["ms"] <= post
        assert s["total_ms"] >= sum(t["wall_ms"] for t in s["timings"].values())


def test_profile_specific_board_totals(receipt):
    profile, doc = receipt
    if profile == "control":
        assert doc["commit"].startswith("6346428")
        for s in doc["samples"]:
            assert "binary_source" not in s
            lead = s["executable_board"]
            assert lead["counts"] == {"actions": 39, "blocked": 26, "dispatchable": 13, "unchecked": 0}
            assert lead["goal_units"] == 39 and lead["named_people"] == 8
            assert lead["reasons"] == {
                "INSUFFICIENT_REMAINING_TIME": 6,
                "PREDECESSOR_INCOMPLETE": 23,
                "QA_HOLD_OPEN": 6,
            }
            assert (s["frozen"]["goals"], s["frozen"]["units"]) == (92, 1074)
    else:
        assert doc["commit"].startswith("183644d" if profile == "resident" else "e355352")
        assert doc["release_window"]["cs722_position"] == 2
        assert doc["release_window"]["assumed_rework_weights"] == [1, 1, 4, 4]
        for s in doc["samples"]:
            wire = s["binary_source"]
            assert (wire["rows"], wire["inserts"], wire["blocks"]) == (161784, 42, 19)
            assert wire["batch_bytes"] == 51642454
            assert wire["upload_bytes"] == s["snapshot_storage"]["uploaded_bytes"]
            assert s["receipts"]["schedule_executable"]["dispositions"] == {
                "SCHEDULED": 2207,
                "BLOCKED": 690,
            }
            assert s["receipts"]["schedule_executable"]["objective"][
                "unplanned_open_jobs_by_reason"
            ] == {
                "PART_NOT_RECEIVED": 414,
                "PREDECESSOR_NOT_EXECUTABLE": 276,
            }
            lead = s["executable_board"]
            assert lead["counts"] == {"actions": 36, "blocked": 22, "dispatchable": 14, "unchecked": 0}
            assert lead["goal_units"] == 36 and lead["named_people"] == 8
            assert lead["reasons"] == {
                "INSUFFICIENT_REMAINING_TIME": 4,
                "PREDECESSOR_INCOMPLETE": 20,
                "QA_HOLD_OPEN": 6,
            }
            assert (s["frozen"]["goals"], s["frozen"]["units"]) == (89, 906)


@pytest.mark.parametrize("profile,other", [("control", "cs722"), ("cs722", "control")])
def test_wrong_profile_rejected(profile, other):
    with pytest.raises(ValueError, match="expected reduced native SQL handover"):
        archive.audit(profile, HERE / other / "native.json")


@pytest.mark.parametrize(
    "case, reason",
    [
        ("missing", "expected reduced native SQL handover"),
        ("role", "BENCHMARK_INVALID"),
        ("unchecked", "BENCHMARK_INVALID"),
        ("replay", "BENCHMARK_INVALID"),
        ("timeline", "overlapping worker intervals"),
        ("proof", "changed or repeated validation proof"),
        ("reasons", "inconsistent team counts"),
        ("checksum", "altered handover archive"),
    ],
)
def test_reject_corruption(tmp_path, case, reason):
    doc = strict_loads((HERE / "control/native.json").read_bytes())
    sample = doc["samples"][0]
    lead = sample["executable_board"]
    if case == "missing":
        for s in doc["samples"]:
            del s["executable_board"], s["timings"]["board_display"], s["timings"]["board_dispatch"]
    elif case == "role":
        sample["timings"]["board_display"]["role"] = "app"
    elif case == "unchecked":
        lead["counts"]["unchecked"] = 1
    elif case == "replay":
        doc["samples"][1]["same_key_replay"]["unchanged"] = False
    elif case == "timeline":
        sample["timings"]["project_forecast"]["cumulative_ms"] = sample["timings"]["schedule_forecast"][
            "cumulative_ms"
        ]
    elif case == "proof":
        sample["validation"]["FORECAST"]["detached"]["checks"]["V7"] += 1
    elif case == "reasons":
        lead["reasons"]["PREDECESSOR_INCOMPLETE"] = lead["counts"]["blocked"] + 1
    else:
        lead["actions_sha"] = "0" * 64
    staged = tmp_path / "native.json"
    staged.write_bytes(canonical_bytes(doc))
    with pytest.raises(ValueError, match=reason):
        archive.audit("control", staged)


def test_cs722_reference_requires_forecast_decisions_and_line_exposure():
    doc = strict_loads((HERE / "cs722/native.json").read_bytes())
    forecast = doc["samples"][2]["receipts"]["schedule_forecast"]
    original = forecast["decision_digest"]
    forecast["decision_digest"] = doc["decision_digest"]
    with pytest.raises(ValueError, match="CS722 forecast differs from horizon control"):
        archive._cs722(doc)
    forecast["decision_digest"] = original
    forecast["criticality"]["lines"][0]["cost_per_day_usd"]["num"] += 1
    with pytest.raises(ValueError, match="forecast daily cost exposure"):
        archive._cs722(doc)


def test_app_session_rebuilds_once_with_the_same_checked_decisions():
    from focus.simulation.benchmark_receipts import compare

    original, trial = archive.audit("cs722"), archive.audit("resident")
    assert compare(original, trial)["code"] == "CONFIG_MISMATCH"
    for old, new in zip(original["samples"], trial["samples"], strict=True):
        assert "app_reuse" not in old
        assert new["app_reuse"] == {
            "schedule_executable": {"rebuilt": 1, "schedule": 0, "dispatch": 0},
            "board_dispatch": {"rebuilt": 1, "schedule": 0, "dispatch": 1},
            "schedule_forecast": {"rebuilt": 1, "schedule": 1, "dispatch": 1},
        }
        for key in ("schedule_executable", "schedule_forecast"):
            for field in ("assignments", "duties", "decision_digest", "dispositions", "objective"):
                assert new["receipts"][key][field] == old["receipts"][key][field]
        assert new["executable_board"]["counts"] == old["executable_board"]["counts"]
        assert new["executable_board"]["reasons"] == old["executable_board"]["reasons"]
        assert new["frozen"]["units"] == old["frozen"]["units"]
