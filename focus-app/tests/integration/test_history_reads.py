"""Performance HTTP reads use current projections, independent of the size of retained evidence."""

from dataclasses import replace
from datetime import timedelta
from fractions import Fraction

import pytest

from focus.codec import content_sha256
from focus.data.fixture_store import FixtureStore
from focus.data.history_store import JobOutcome
from focus.data.sql import SqlError
from focus.performance import history
from focus.web.performance_api import (
    get_performance_history,
    get_performance_jobs,
    get_performance_rollup,
)
from tests.integration.test_performance_rollup import DAY, LEAD, SHIFT, _save, svc
from tests.unit.test_evaluation_history import _proposal

__all__ = ["svc"]


def _reader(svc):
    return replace(svc, settings=replace(svc.settings, role="web"))


def test_only_detail_requests_read_evidence_and_only_for_the_selected_revision(svc, monkeypatch):
    old = _save(svc)
    current = _save(svc, done=300)
    other = _save(svc, "PROD-B", done=100)
    reader = _reader(svc)
    store = svc.repositories.plans.store
    scope = svc.settings.scope_key
    slot = "history:" + scope
    original = FixtureStore.get

    def no_journal(self, key):
        assert not key.startswith("history:")
        return original(self, key)

    monkeypatch.setattr(FixtureStore, "get", no_journal)
    # Damage only detailed evidence. Permanent current rows and revisions remain
    # available. An explicit detail request must detect the changed bytes.
    folder = store._folder(slot)
    (folder / (old.evidence_sha + ".rows")).unlink()
    (folder / (other.evidence_sha + ".rows")).unlink()
    assert history.canonical(reader, "PROD-A", SHIFT) == current
    assert history.evidence(reader, current)["shift"]["production_day"] == DAY.isoformat()
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        history.evidence(reader, old)
    filters = {"level": "team", "date": DAY}
    assert get_performance_rollup(reader, LEAD, **filters)["official"]["score"] == 75
    assert get_performance_jobs(reader, LEAD, **filters)["totals"]["done"] == 300
    assert [r["revision"] for r in get_performance_history(reader, LEAD)["series"]] == [2, 1]
    assert list(store.display_history(scope + " ", "evaluations")) == []
    with pytest.raises(SqlError, match="OBJECT_NOT_ALLOWLISTED"):
        list(store.display_history(scope, "evidence"))


def test_jobs_are_sorted_across_pages_and_skip_unrelated_days(svc, monkeypatch):
    evaluation, evidence = _proposal(svc, "PROD-A")
    jobs = tuple(
        JobOutcome("Z" if i % 2 else "A", None, "no_plan", Fraction(1), False, line_number=1301)
        for i in range(1024)
    )
    data = dict(evidence, shift=replace(evidence["shift"], jobs=jobs))
    history.append(svc, replace(evaluation, evidence_sha=content_sha256(data)), data)
    reader = _reader(svc)
    store = reader.repositories.plans.store
    slot = "history:" + reader.settings.scope_key
    refs = store.display_index(slot, reader.settings.scope_key)["tables"]["jobs"]
    pages = list(store._records(slot, refs))
    assert [r["count"] for r in pages] == [256, 256, 256, 256]
    reads = []
    from focus.data import fixture_display

    checked = fixture_display._checked

    def counted(folder, ref, *args):
        if ref in pages:
            reads.append(ref["sha"])
        return checked(folder, ref, *args)

    monkeypatch.setattr(fixture_display, "_checked", counted)
    assert list(history.jobs(reader, DAY + timedelta(days=1), None)) == []
    assert not reads
    stream = history.jobs(reader, DAY, DAY)
    assert next(stream).job.soi == "A"
    assert reads == [pages[0]["sha"]]
    assert [r.job.soi for r in stream] == ["A"] * 511 + ["Z"] * 512
    assert reads == [p["sha"] for p in pages]
    result = get_performance_jobs(reader, LEAD, level="team", date=DAY, limit=1)
    assert [j["soi"] for j in result["jobs"]] == ["A"]
    assert result["jobs"][0]["no_plan"] == 512
    assert result["totals"]["no_plan"] == 1024 and result["totals"]["groups"] == 2
