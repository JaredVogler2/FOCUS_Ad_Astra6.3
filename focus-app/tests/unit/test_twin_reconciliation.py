"""A65/A168. Exercise real signed projections with exact shift and station evidence."""

from dataclasses import replace
from datetime import date, timedelta
from fractions import Fraction
from shutil import copytree

import pytest

from focus.analytics.twin import behind_station, build_twin, inputs, twin_key
from focus.codec import canonical_bytes, content_sha256, decode_canonical, strict_loads
from focus.commands import demo_clock
from focus.config import load_settings
from focus.data.history_store import TeamShift
from focus.data.sql import SqlError
from focus.data.twin_store import read_twin
from focus.performance import history
from focus.runtime import build_services
from tests.analytics_demo import prepare


@pytest.fixture(scope="module")
def published(tmp_path_factory):
    directory = tmp_path_factory.mktemp("signed-twin")
    prepare(directory)
    return directory


@pytest.fixture
def evaluator(published, tmp_path):
    path = copytree(published, tmp_path / "twin")
    cfg = load_settings({"FOCUS_RUNTIME_DIR": str(path), "FOCUS_ROLE": "evaluator"})
    return build_services(cfg, clock=demo_clock(cfg, True))


def _read(evaluator, teams=None, **params):
    scope = evaluator.settings.scope_key
    store = evaluator.repositories.plans.store
    binding = inputs.inputs(evaluator, scope)[1] if "twin_key" not in params else None
    return read_twin(store, scope, teams, binding, params, evaluator.clock.now())


def _exact(value):
    return Fraction(value["num"], value["den"])


def test_twin_layers_and_reconciliation(evaluator):
    assert _read(evaluator) is None
    result = build_twin(evaluator)
    assert result.ok and all(check["ok"] for check in result.checks)
    assert {
        "recognition_base",
        "planned_equals_b0",
        "duty_equals_ledger",
        "observed_equals_evaluations",
    } <= {c["code"] for c in result.checks}
    data = _read(evaluator)
    totals = data["totals"]
    assert _exact(totals["OBSERVED"]["cp"]) == 242
    assert _exact(totals["OBSERVED"]["b"]) == 1248
    assert _exact(totals["PLANNED"]["person_minutes"]) == 1713
    assert totals["PLANNED"]["duty_minutes"] == 1758
    assert totals["PLANNED"]["virtual_duty_minutes"] == 0
    assert totals["FORECAST"]["virtual_duty_minutes"] == 90
    assert totals["UNKNOWN"]["jobs"] == 1
    for layer, summary in totals.items():
        cells = [r for r in data["cells"] if r["layer"] == layer]
        assert sum(_exact(r["person_minutes"]) for r in cells) == _exact(summary["person_minutes"])
        assert sum(r["duty_minutes"] for r in cells) == summary["duty_minutes"]
        assert all(sum(r["duty_by_kind"].values()) == r["duty_minutes"] for r in cells)
        assert all("_ids" not in r for r in cells)
        lines = [r for r in data["inventory_by_line"] if r["layer"] == layer]
        assert sum(r["jobs"] for r in lines) == 19
        assert all(sum(r["states"].values()) == r["jobs"] for r in lines)
        assert sum(_exact(r["person_minutes"]) for r in lines) == _exact(summary["person_minutes"])
    lead = _read(evaluator, ("PROD-A",), date="2026-10-26", shift=1)
    assert _exact(lead["totals"]["OBSERVED"]["cp"]) == 240
    assert _exact(lead["totals"]["OBSERVED"]["b"]) == 730
    assert _exact(lead["frozen_recognition"]["total"]["base"]) == 110
    assert all(r["team"] == "PROD-A" for r in lead["cells"] + lead["frozen_recognition"]["by_cell"])
    assert not _read(evaluator, ("PROD-A",), team="PROD-B")["cells"]
    line = _read(evaluator, line="1303")
    assert {r["line"] for r in line["cells"]} == {1303}
    assert {r["line"] for r in line["behind_station"]["rows"]} == {1303}
    assert result == build_twin(evaluator)
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        build_twin(replace(evaluator, settings=replace(evaluator.settings, role="app")))


def test_twin_failed_check_is_unknown(evaluator, monkeypatch):
    original = inputs.evaluations

    def corrupt(*args):
        for ev, evidence in original(*args):
            evidence["unit_facts"][0]["standard_person_minutes"]["num"] += 1
            yield ev, evidence

    monkeypatch.setattr(inputs, "evaluations", corrupt)
    result = build_twin(evaluator)
    assert not result.ok and not result.cells
    view = _read(evaluator)
    assert not view["reconciliation"]["ok"] and "cells" not in view
    assert {"code": "observed_equals_evaluations", "ok": False} in result.checks


def test_twin_keys_are_revisions(evaluator):
    initial = build_twin(evaluator)
    ident = initial.identity
    assert initial.twin_key == twin_key(
        ident.source_run_id,
        ident.plan_id,
        ident.forecast_plan_id,
        ident.policy_id,
        ident.evaluation_set_sha,
    )
    ev = history.rows(evaluator)[0].evaluation
    data = history.evidence(evaluator, ev)
    data["shift"] = decode_canonical(canonical_bytes(data["shift"]), TeamShift)
    data["job_names"] = {**data["job_names"], "test": "Correction"}
    revised = replace(ev, evidence_sha=content_sha256(data))
    saved = history.append(evaluator, revised, data)
    assert saved.version == ev.revision + 1
    assert _read(evaluator) is None
    current = build_twin(evaluator)
    assert current.ok and initial.twin_key != current.twin_key
    assert _read(evaluator, twin_key=initial.twin_key)["twin_key"] == initial.twin_key
    assert _read(evaluator)["twin_key"] == current.twin_key


def test_executable_before_forecast(evaluator):
    scope = evaluator.settings.scope_key
    store = evaluator.repositories.plans.store
    with store.transaction("publication:" + scope) as doc:
        forecast = doc["heads"].pop("FORECAST")
    partial = build_twin(evaluator)
    assert partial.ok and partial.identity.forecast_plan_id is None
    assert _read(evaluator)["totals"]["FORECAST"]["person_minutes"] is None
    with store.transaction("publication:" + scope) as doc:
        doc["heads"]["FORECAST"] = forecast
    assert _read(evaluator) is None
    full = build_twin(evaluator)
    assert full.ok and full.identity.forecast_plan_id == forecast["plan_id"]
    assert full.twin_key != partial.twin_key
    assert _read(evaluator, twin_key=partial.twin_key)["forecast_plan_id"] is None


def test_twin_served_without_full_load(evaluator, monkeypatch):
    result = build_twin(evaluator)

    def forbidden(*args, **kwargs):
        raise AssertionError("A projection request tried to reload planning data")

    plans = evaluator.repositories.plans
    for name in ("read_snapshot", "read_candidate"):
        monkeypatch.setattr(plans, name, forbidden)
    monkeypatch.setattr(inputs, "evaluations", forbidden)
    monkeypatch.setattr(inputs, "plan_rows", forbidden)
    monkeypatch.setattr(inputs, "census", forbidden)
    before = _read(evaluator)
    assert before["twin_key"] == result.twin_key
    with plans.store.transaction("twin:" + evaluator.settings.scope_key) as data:
        next(iter(data["cells"].values()))["Jobs"] += 1
    after = _read(evaluator)
    assert not after["reconciliation"]["ok"]
    assert "cells" not in after


def test_display_day_does_not_revalue_frozen_goals(evaluator):
    build_twin(evaluator)
    before = _read(evaluator)
    for days, factor in [(-1, 0), (0, 0), (2, Fraction(2, 5)), (3, Fraction(3, 5)), (5, 1), (7, 1)]:
        stamp = date(2026, 10, 28) + timedelta(days=days)
        view = _read(evaluator, date=str(stamp))
        gate = next(
            row
            for row in view["behind_station"]["rows"]
            if row["line"] == 1301 and row["station"] == "0744"
        )
        assert gate["age_days"] == days and _exact(gate["factor"]) == factor
    assert _read(evaluator)["frozen_recognition"] == before["frozen_recognition"]
    stopped = dict(gate, cap_days=5, stopped="2026-10-30")
    assert behind_station(stopped, stamp)["factor"] == Fraction(2, 5)
    missing = dict(stopped, gate_date=None, effective_gate_date=None)
    assert behind_station(missing, stamp)["factor"] is None


def test_publication_and_evaluation_retries_converge(evaluator):
    from types import SimpleNamespace

    from focus.pipeline_evaluate import queue_twin
    from focus.workers import run_once

    seen = []
    requests = []
    for _ in range(3):
        run = run_once(evaluator, "evaluator")
        assert run and run.kind == "twin_build" and run.status == "completed"
        requests.append(tuple(strict_loads(run.request_payload)))
        seen.append(strict_loads(run.result_receipt)["twin_key"])
    assert requests.count(("plan_id",)) == 2 and requests.count(("revision_sha",)) == 1
    assert len(set(seen)) == 1 and seen[0] == _read(evaluator)["twin_key"]

    # A different result set at the same cut must wake the evaluator. Input
    # ordering, exact retries and an empty batch never add extra work.
    rows = [
        SimpleNamespace(evaluation=SimpleNamespace(evaluation_id="EVL-" + c * 64)) for c in ("a", "b")
    ]
    for batch in (rows, rows[::-1], rows[:1], []):
        queue_twin(evaluator, batch)
    assert all(run_once(evaluator, "evaluator").status == "completed" for _ in range(2))
    assert run_once(evaluator, "evaluator") is None
