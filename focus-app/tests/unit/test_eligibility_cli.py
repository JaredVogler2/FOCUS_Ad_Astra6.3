"""Cut-specific qualification results with keys only and no leaked fields."""

from dataclasses import replace
from datetime import timedelta

import pytest

from focus.cli import main
from focus.clock import FIXTURE_CLOCK
from focus.codec import strict_loads
from focus.config import load_settings
from focus.data import eligibility_cli
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sql import SqlConnectionFactory
from focus.policy import load_policy_set
from tests.support.eligibility import build_projection

ROOT5 = "1305/DEMO-1305-ROOT5"
WHEN = ["--start", "2026-10-29T10:00:00Z", "--end", "2026-10-29T12:00:00Z"]


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    root = tmp_path_factory.mktemp("eligibility")
    cfg = load_settings({"FOCUS_ROLE": "source", "FOCUS_RUNTIME_DIR": str(root)})
    store = FixtureStore(root / cfg.scenario_id)
    deps = Dependencies(
        cfg, load_policy_set(cfg), Sources(store, clock=FIXTURE_CLOCK), Snapshots(store)
    )
    cut = FIXTURE_CLOCK.now() - timedelta(minutes=20)
    result = acquire_admit(AcquireRequest("fixture", cfg.scope_key, cut, "gate-08"), deps)
    assert result.status == "COMPLETE"
    projection = build_projection(FixtureStore(root / "projected"))
    return cfg, result.snapshot_id, projection


@pytest.fixture
def call(demo, monkeypatch, capsys):
    cfg, sid, projection = demo

    def invoke(command, *args, exit_code=0, projected=False, **overrides):
        config = projection.settings if projected else cfg
        identity = projection.snapshot.id if projected else sid
        monkeypatch.setattr(eligibility_cli, "load_settings", lambda: replace(config, **overrides))
        assert main(["eligibility", command, "--snapshot", identity, *args, "--json"]) == exit_code
        captured = capsys.readouterr()
        assert not captured.err and "DEMO-A1-" not in captured.out and "query_sha" not in captured.out
        return strict_loads(captured.out)

    return invoke


def test_reason_proof_and_exact_native_key(call):
    args = ["--person", "DEMO-A1-08", "--job", ROOT5, *WHEN]
    denied = call("explain", *args, exit_code=1)
    assert denied["decision"] == "denied"
    assert denied["reason"] == "missing (B:NOT_HELD OR C:REVOKED)"
    assert len(denied["qualification_sha"]) == 64
    args[1] = "DEMO-A1-05"
    allowed = call("explain", *args)
    assert allowed["decision"] == "allowed" and len(allowed["holding_ids"]) == 2
    assert allowed["qualification_sha"] != denied["qualification_sha"]
    args[3] = ROOT5 + " "
    assert call("explain", *args, exit_code=2)["code"] == "JOB_NOT_FOUND"


def test_unknown_is_not_an_exemption(call):
    args = ["--person", "DEMO-A1-08", *WHEN, "--job"]
    missing = call("explain", *args, "1306/DEMO-1306-TST6B", exit_code=1)
    assert missing["decision"] == "unknown" and missing["qualification_sha"] is None
    cleared = call("explain", *args, "1306/DEMO-1306-PSC6")
    assert cleared["code"] == "AFFIRMATIVELY_NONE" and cleared["check"] == "CERTIFICATES_ONLY"


def test_person_and_admitted_shift_data(call):
    detail = call("person", "--person", "DEMO-A1-08")
    assert detail["slots"] and not detail["slots_deferred"]
    assert (
        next(h for h in detail["holdings"] if h["cert"] == "C")["revoked_at"] == "2026-10-25T04:00:00Z"
    )
    assert call("person", "--person", "unknown", exit_code=2)["code"] == "PERSON_NOT_FOUND"
    args = ["--job", ROOT5, "--date", "2026-10-26", "--shift", "1"]
    # The actual cut has a shortage at ROOT5. Qualification never waives receipt.
    executable = call("job", *args)
    assert len(executable["shifts"]) == 1 and not executable["shifts"][0]["people"]
    forecast = call("job", *args, "--purpose", "FORECAST")
    assert len(forecast["shifts"][0]["people"]) == 3
    for overrides in ({"role": "web"}, {"scope_key": "other"}):
        assert (
            call("person", "--person", "DEMO-A1-08", exit_code=3, **overrides)["code"]
            == "ELIGIBILITY_UNAVAILABLE"
        )


def test_bad_window_and_unavailable_phase(call):
    args = ["--person", "DEMO-A1-05", "--job", ROOT5]
    for start in ("2026-10-29", "2026-10-29T10:00:00", "2026-10-29T12:00:00Z", "2026-10-32T12:00:00Z"):
        assert (
            call("explain", *args, "--start", start, *WHEN[2:], exit_code=2)["code"]
            == "INVALID_ARGUMENTS"
        )
    assert call("explain", *args, *WHEN, "--phase", "WORK:1", exit_code=2)["code"] == "PHASE_NOT_FOUND"
    assert (
        call("explain", *args, *WHEN, "--phase", "WORK:1", projected=True)["code"] == "CERT_BUNDLE_HELD"
    )


def test_synthetic_explanation_is_forecast_only(call):
    checked = call(
        "explain",
        "--job",
        "1306/DEMO-1306-MHE6",
        "--person",
        "VIRTUAL-MHE-S1-01",
        "--start",
        "2026-10-26T10:00:00Z",
        "--end",
        "2026-10-26T11:00:00Z",
        projected=True,
    )
    assert checked["decision"] == "allowed" and checked["forecast_only"]


def test_filtered_projected_jobs_and_person_slots(call):
    args = ["--job", ROOT5, "--date", "2026-10-26", "--shift", "1"]
    result = call("job", *args, projected=True)
    assert len(result["shifts"]) == 1 and len(result["shifts"][0]["people"]) == 3
    assert call("job", *args, "--compare-sql", exit_code=3, projected=True)["status"] == "unavailable"
    detail = call("person", "--person", "DEMO-A1-05", projected=True)
    assert any(slot["job_id"] == result["job_id"] for slot in detail["slots"])


def test_inspector_slots_use_the_phase_bundle_on_the_admitted_cut(call):
    root = "1303/DEMO-1303-ROOT3"
    args = ["--job", root, "--date", "2026-10-26", "--shift"]
    shifts = []
    for shift in ("1", "2"):
        result = call("job", *args, shift)
        qa = [slot for slot in result["shifts"] if slot["role"] == "INSPECTOR"]
        assert len(qa) == 4  # two IP holds, final and parallel ODA buyoff
        assert all(slot["team"] == "QA" and slot["crew_count"] == 1 for slot in qa)
        assert all(len(slot["people"]) == 2 for slot in qa)
        shifts.append({p["person"] for slot in qa for p in slot["people"]})
    assert shifts[0].isdisjoint(shifts[1])
    interval = ["--job", root, "--phase", "IP_QA:0", *WHEN]
    assert call("explain", "--person", "DEMO-Q1-01", *interval)["decision"] == "allowed"
    assert call("explain", "--person", "DEMO-A1-05", *interval, exit_code=1)["decision"] == "denied"


def test_historical_cut_does_not_recompute_missing_slots(call, monkeypatch):
    monkeypatch.setattr(eligibility_cli, "_projection_ready", lambda *args: False)
    assert call("job", "--job", ROOT5, exit_code=3)["code"] == "ELIGIBILITY_DEFERRED"
    result = call("person", "--person", "DEMO-A1-05")
    assert result["slots_deferred"] and result["slots"] is None


def test_unverified_catalog_stops_sql_comparison_before_connect(monkeypatch, tmp_path, capsys):
    cfg = load_settings(
        {
            "FOCUS_ROLE": "source",
            "FOCUS_SQL_HOST": "127.0.0.1",
            "FOCUS_SQL_PORT": "16393",
            "FOCUS_SQL_DATABASE": "FOCUS_VERIFY",
            "FOCUS_SQL_USER": "fixture",
            "FOCUS_SQL_PASSWORD": "unused",
        }
    )
    # An incomplete schema deployment cannot be resolved by the local catalog.
    monkeypatch.setattr(eligibility_cli, "load_settings", lambda: replace(cfg, app_root=tmp_path))
    monkeypatch.setattr(SqlConnectionFactory, "connect", lambda _: pytest.fail("unexpected SQL access"))
    argv = ["eligibility", "job", "--snapshot", "SNP-" + "0" * 64, "--job", ROOT5, "--compare-sql"]
    assert main(argv) == 3
    result = strict_loads(capsys.readouterr().out)
    assert result["status"] == "unavailable" and result["code"] == "SCHEMA_DRIFT"
