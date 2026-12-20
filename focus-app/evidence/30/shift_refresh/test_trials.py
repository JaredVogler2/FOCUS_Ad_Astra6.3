"""Require equivalence at every order, typed column, frozen target and before-image."""

from dataclasses import replace
from datetime import date
from importlib import import_module
from types import SimpleNamespace

import pytest

from focus.data.datasets import CaptureResult, _Rows
from focus.data.scope import CensusJob, StatusClass
from focus.data.snapshot_builder import JobFacts
from focus.data.source_values import row_bytes
from focus.data.work_projection import _census_jobs_rows
from focus.ids import JobKey
from tools.benchmark_cycle import current_goals

o = import_module("evidence.30.shift_refresh.orders")
d = import_module("evidence.30.shift_refresh.derived")
v = import_module("evidence.30.shift_refresh.verify")


def capture(scenario):
    orders = o.producer(389, scenario)
    result = _Rows(o._SPEC)
    for k in sorted(orders):
        result.add(orders[k], ())
    return CaptureResult(
        o._SPEC.name,
        "ROWS",
        tuple(result.rows),
        o._SPEC.projection,
        content_sha=result.hasher.hexdigest(),
    )


def run(folder, scenario, arm, out=None):
    cut = o.CUTOFF if scenario == "prior" else o.NEXT
    return o.refresh(
        out or capture(scenario),
        scope="synthetic",
        root=folder,
        clock=SimpleNamespace(cut=cut, now=lambda: cut),
        first_pull=cut,
        size=389,
        scenario=scenario,
        arm=arm,
    )


@pytest.mark.parametrize("scenario", ["quiet", "high"])
@pytest.mark.parametrize("arm", o.ARMS)
def test_consecutive_shift_matches_every_order_byte(tmp_path, scenario, arm):
    _, before = run(tmp_path, "prior", "prior")
    fresh = capture(scenario)
    actual, receipt = run(tmp_path, scenario, arm, fresh)
    assert [row_bytes(x) for x in fresh.rows] == [row_bytes(x) for x in actual.rows]
    assert receipt["content_sha"] == fresh.content_sha != before["content_sha"]
    if arm == "full":
        assert actual is fresh and receipt["mode"] == "direct_sql"
        return
    assert actual is not fresh and actual.rows[0] is not fresh.rows[0]
    assert receipt["mode"] == o.MODES[arm] and receipt["approved_stage_receipt"] is False
    edit = receipt["changes"]
    assert edit["deleted"] == edit["inserted"] == 3
    assert edit["backdated"] and edit["new_line"] == 1250 and edit["departed_line"] == 1251
    assert edit["unchanged"] + edit["updated"] == 386
    assert edit["updated"] == 2 if scenario == "quiet" else edit["updated"] > 200
    assert (receipt["payload_bytes"] > receipt["full_bytes"]) == (arm == o.RECOVERY)


@pytest.mark.parametrize("arm", ["changes", "reuse", o.RECOVERY])
def test_wrong_census_is_not_a_fallback(tmp_path, arm):
    run(tmp_path, "prior", "prior")
    expected = "INPUT_DIGEST_MISMATCH" if arm == o.RECOVERY else "CENSUS_MISMATCH"
    with pytest.raises(ValueError, match=expected):
        run(tmp_path, "quiet", arm, capture("high"))


def test_same_count_missing_backdated_correction_is_rejected(tmp_path, monkeypatch):
    run(tmp_path, "prior", "prior")
    original = o.producer
    target = capture("quiet")
    key = o._key(*o.RETRO)

    def skip(size, scenario):
        entries = original(size, scenario)
        if scenario == "quiet":
            entries[key] = original(size, "prior")[key]
        return entries

    monkeypatch.setattr(o, "producer", skip)
    with pytest.raises(ValueError, match="MISSING_CHANGE_CASE"):
        run(tmp_path, "quiet", "changes", target)


def snapshot(prior):
    jobs, facts = {}, {}
    for ordinal, line in enumerate([1201, 1202, 1251 if prior else 1250]):
        ident = str(line)
        key = JobKey("DEMO", "787", line, "SOI", None, None, date(2026, 10, 1), None)
        index = ordinal if prior else 2 - ordinal
        jobs[ident] = CensusJob(
            key, ident, 1, StatusClass.OPEN, "OPEN", (), ordinal=index, status="AVAILABLE"
        )
        description = "revised" if not prior and line == 1202 else "first"
        facts[ident] = JobFacts(description, (index,), o.CUTOFF, None, None)
    return SimpleNamespace(
        scope="synthetic",
        namespace="FIXTURE",
        cutoff=o.CUTOFF if prior else o.NEXT,
        id="prior" if prior else "active",
        master_dataset_id="ds1" if prior else "ds2",
        census=SimpleNamespace(by_id=jobs, jobs={j.key: j for j in jobs.values()}),
        job_facts=facts,
        policy=SimpleNamespace(semantic_sha="a" * 64),
    )


def cache(folder):
    o._write_state(folder / "exchange.key", b"k" * 32)
    before = snapshot(True)
    writer = d.Trial(folder, "prior", None)
    writer.order_sha = "b" * 64
    ids = list(before.census.by_id)
    assert list(writer.rows(before, ids)) == list(_census_jobs_rows(before, ids))
    reader = d.Trial(folder, "reuse", writer.summary)
    reader.order_sha = "c" * 64
    return reader


def test_reuse_typed_dates_and_rebind_ordinals(tmp_path):
    reader = cache(tmp_path)
    current = snapshot(False)
    for ids in (list(current.census.by_id), list(reversed(current.census.by_id))):
        rows = list(reader.rows(current, ids))
        assert rows == list(_census_jobs_rows(current, ids))
        assert reader.summary["reused"] == 1 and reader.summary["recomputed"] == 2
        assert dict(rows)[("active", "1201")]["SourceEvidenceRef"] == "ds2#2"
    assert len(reader.passes) == 2


@pytest.mark.parametrize(
    "bad", ["payload", "key", "policy", "scope", "snapshot", "orders", "missing", "ordinals"]
)
def test_untrusted_derivation_cannot_supply_a_row(tmp_path, bad):
    reader = cache(tmp_path)
    current = snapshot(False)
    path = tmp_path / "prior.rows"
    if bad == "payload":
        path.write_bytes(path.read_bytes().replace(b'"first"', b'"other"'))
    elif bad == "key":
        (tmp_path / "exchange.key").write_bytes(b"x" * 32)
    elif bad == "policy":
        current.policy.semantic_sha = "d" * 64
    elif bad == "scope":
        current.scope = "other"
    elif bad == "snapshot":
        reader.previous["snapshot_id"] = "other"
    elif bad == "orders":
        reader.previous["order_sha"] = "e" * 64
    elif bad == "ordinals":
        current.job_facts["1201"] = replace(current.job_facts["1201"], ordinals=())
    else:
        path.rename(tmp_path / "missing")
    with pytest.raises(ValueError):
        next(reader.rows(current, list(current.census.by_id)))


def test_frozen_history_binds_prior_and_rejects_extra_or_missing_versions():
    prior = {"EXECUTABLE": {"plan_id": "a", "goals_sha": "h"}}
    first = (SimpleNamespace(version=1, plan_id="a", receipt={"goals_sha": "h"}), ())
    second = (SimpleNamespace(version=2, plan_id="b"), ())
    assert current_goals([first]) == first
    assert current_goals([second, first], prior) == second
    for pair in ([first], [second], [first, second, second]):
        with pytest.raises(ValueError):
            current_goals(pair, prior)
    first[0].receipt["goals_sha"] = "changed"
    with pytest.raises(ValueError):
        current_goals([first, second], prior)


@pytest.mark.parametrize(
    "change", ["decision_sha", "checks", "lead_sha", "search", "deadline", "recovery"]
)
def test_difference_or_expiry_denies_timing_claim(change):
    ref = {
        "jobs": 389,
        "scenario": "quiet",
        "commit": "a",
        "arm": "full",
        "comparisons": {"checks": "v", "lead_sha": "l", "decision_sha": "d"},
        "search": {"E": {"repeatable": True, "moves": 1}},
    }
    current = {**ref, "arm": "changes", "comparisons": dict(ref["comparisons"])}
    assert v.compare(ref, current)["eligible_for_timing"]
    if change in current["comparisons"]:
        current["comparisons"][change] = "wrong"
    elif change == "recovery":
        current["arm"] = o.RECOVERY
    else:
        current["search"] = {"E": {"repeatable": change != "deadline", "moves": 2}}
    assert not v.compare(ref, current)["eligible_for_timing"]


def test_trial_observes_the_actual_mapping_and_shared_frame_providers(tmp_path):
    from focus.data.work_projection import census_jobs

    current = snapshot(False)
    trial = cache(tmp_path)
    ids = list(current.census.by_id)
    expected = dict(_census_jobs_rows(current, ids))
    with trial.observe():
        assert census_jobs(current) == expected
        assert dict(census_jobs.iter_rows(current, ids)) == expected
    assert len(trial.passes) == 2
    assert trial.summary["reused"] == 1
    assert census_jobs(current) == expected
    assert len(trial.passes) == 2


@pytest.mark.parametrize("scenario", ["quiet", "high", "prior"])
def test_independent_reference_matches_pilot(scenario):
    scale = import_module("evidence.30.shift_refresh.scale")
    result, counts = scale.reference(389, scenario)
    assert result.content_sha == capture(scenario).content_sha
    assert counts == {"aircraft": 50, "baseline": 336, "rework": 53}
