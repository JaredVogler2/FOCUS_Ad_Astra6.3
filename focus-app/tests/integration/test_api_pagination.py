"""A162. Keyset pages, scoped immutable cache and paired performance revisions."""

from dataclasses import replace

from focus.web.app import create_app
from focus.web.serializers import ProjectionCache
from tests.integration.test_no_artifact_decode import published_web  # noqa: F401
from tests.integration.test_performance_rollup import DAY, SHIFT, _save, svc  # noqa: F401


def _client(web, name="manager"):
    client = create_app(services=replace(web, settings=replace(web.settings, role="web"))).test_client()
    assert client.post("/auth/demo-login", data={"persona": name}).status_code == 303
    return client


def _reply(client, path, code=None, **filters):
    response = client.get("/api/v1/" + path, query_string=filters)
    if code is not None:
        assert response.status_code == (409 if code == "CURSOR_STALE" else 400)
        assert response.json["error"]["code"] == code
        return
    assert response.status_code == 200, response.json
    return response.json


def test_cursor_bound_to_subject_scope_and_revision(published_web):  # noqa: F811
    web, _ = published_web
    client = _client(web)
    first = _reply(client, "jobs", limit=3)
    token = first["next_cursor"]
    assert token and len(token) <= 2048
    expected = _reply(client, "jobs")["data"]["jobs"]
    page, jobs = first, []
    while True:
        jobs.extend(page["data"]["jobs"])
        if not page["next_cursor"]:
            break
        assert len(jobs) < len(expected)
        page = _reply(client, "jobs", limit=3, cursor=page["next_cursor"])
    assert jobs == expected and len({r["job_id"] for r in jobs}) == len(jobs)
    for name in ("lead-prod-a", "operator"):
        _reply(_client(web, name), "jobs", "CURSOR_SCOPE_MISMATCH", cursor=token)
    _reply(client, "jobs", "CURSOR_SCOPE_MISMATCH", line=1301, cursor=token)
    _reply(
        client,
        "jobs",
        "BAD_CURSOR",
        cursor=token[:-3] + ("x" if token[-3] != "x" else "y") + token[-2:],
    )
    # Reproduce the version advance performed by the plan-head compare-and-swap.
    store = web.repositories.plans.store
    with store.transaction("publication:" + web.settings.scope_key) as state:
        state["heads"]["EXECUTABLE"]["version"] += 1
    _reply(client, "jobs", "CURSOR_STALE", cursor=token)
    assert _reply(client, "jobs", limit=3)["next_cursor"] != token


def test_revision_stamp_cache(svc):  # noqa: F811
    _save(svc)
    client = _client(svc)
    params = {"level": "team", "node": "PROD-A", "date": DAY.isoformat()}
    first = _reply(client, "performance/rollup", **params)
    cache = client.application.extensions["focus_projections"]
    assert (cache.hits, cache.misses) == (0, 1)
    assert _reply(client, "performance/rollup", **params) == first
    assert (cache.hits, cache.misses) == (1, 1)
    client.post("/auth/demo-login", data={"persona": "lead-prod-a"})
    _reply(client, "performance/rollup", **params)
    assert (cache.hits, cache.misses) == (1, 2)
    _save(svc, number=2, b=100, done=100)
    second = _reply(client, "performance/rollup", **params)
    assert (cache.hits, cache.misses) == (1, 3)
    assert second["data"]["team_shifts"] == 2
    assert second["data"]["revision_stamp"] != first["data"]["revision_stamp"]
    assert (
        second["data"]["revision_stamp"]
        == _reply(client, "performance/jobs", **params)["data"]["revision_stamp"]
    )


def test_pooled_rollup_is_canonical(svc):  # noqa: F811
    _save(svc)
    _save(svc, "PROD-B", b=100, done=100)
    client = _client(svc)
    filters = {"level": "superintendent", "node": "SOUTH", "period": "week", "date": DAY.isoformat()}
    result = _reply(client, "performance/rollup", **filters)
    assert float(result["data"]["official"]["score"]) == 60
    pooled = _reply(client, "performance", shift_id=SHIFT)["data"]
    assert pooled["team"] is None and {r["team"] for r in pooled["goals"]} == {"PROD-A", "PROD-B"}
    assert float(pooled["pooled"]["score"]) == 60
    _save(svc, number=2, gap=True)
    incomplete = _reply(client, "performance/rollup", **filters)
    assert incomplete["status"] == "unknown"
    assert incomplete["data"]["official"]["score"] is None
    partial = incomplete["data"]["partial"]
    assert float(partial["score"]) == 60 and partial["label"] == "PARTIAL"


def test_projection_cache_immutable_byte_and_entry_bounds():
    cache = ProjectionCache(2, byte_budget=120)
    original = {"scores": [41, 42]}
    cache.put(b"a", original)
    cache.put(b"b", original)
    cache.get(b"a")["scores"].clear()
    cache.put(b"c", original)
    assert cache.get(b"a") == original
    assert cache.get(b"b") is None
    cache.put(b"d", {"text": "d" * 95})
    assert cache.get(b"a") is None and cache.get(b"c") is None
    cache.put(b"big", {"text": "z" * 150})
    assert cache.get(b"big") is None and cache.retained <= 120


def test_scoped_revision_ledger_survives_paging(svc):  # noqa: F811
    previous = _save(svc)
    current = _save(svc, done=300)
    _save(svc, "PROD-B", done=100)
    client = _client(svc, "lead-prod-a")
    first = _reply(client, "history", limit=1)
    assert first["data"]["corrections"] == 1
    (old,) = first["data"]["revisions"]
    assert old["evaluation_id"] == previous.evaluation_id
    assert not old["current"] and float(old["score"]) == 50.0
    next_page = _reply(client, "history", cursor=first["next_cursor"], limit=1)
    (new,) = next_page["data"]["revisions"]
    assert new["evaluation_id"] == current.evaluation_id
    assert new["current"] and float(new["score"]) == 75.0
    assert new["supersedes"] == old["evaluation_id"]
    assert not next_page.get("next_cursor")
    assert "PROD-B" not in str((first, next_page))


def test_performance_job_pages_have_distinct_caches_and_one_history_revision(svc):  # noqa: F811
    _save(svc, soi="A")
    _save(svc, number=2, soi="C")
    _save(svc, "PROD-B", soi="B")
    client = _client(svc, "lead-prod-a")
    selection = {"level": "team", "node": "PROD-A", "period": "day", "date": DAY.isoformat()}

    def read(number):
        return _reply(client, "performance/jobs", **selection, limit=1, job_page=number)["data"]

    first = read(1)
    second = read(2)
    assert first == read(1) and second == read(2)
    assert first["totals"] == second["totals"] and first["totals"]["groups"] == 2
    assert [r["soi"] for page in (first, second) for r in page["jobs"]] == ["A", "C"]
    grade = _reply(client, "performance/rollup", **selection)["data"]
    assert first["revision_stamp"] == second["revision_stamp"] == grade["revision_stamp"]
    assert read(3)["jobs"] == []
    _save(svc, number=3, soi="AA")
    revised = read(2)
    assert revised["revision_stamp"] != second["revision_stamp"]
    assert revised["jobs"][0]["soi"] == "AA" and revised["totals"]["groups"] == 3
    for k in ("0", "-1", "1.1", "1000001", " "):
        assert (
            client.get("/api/v1/performance/jobs", query_string=dict(selection, job_page=k)).status_code
            == 400
        )
    assert (
        client.get("/api/v1/performance/rollup", query_string=dict(selection, job_page=1)).status_code
        == 400
    )
    assert (
        client.get(
            "/api/v1/performance/jobs", query_string=dict(selection, node="PROD-B", job_page=2)
        ).status_code
        == 403
    )


def test_concurrent_period_requests_share_a_query_and_recheck_revision(svc, monkeypatch):  # noqa: F811
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from focus.web import serializers

    _save(svc)
    first = _client(svc)
    app = first.application
    second = app.test_client()
    assert second.post("/auth/demo-login", data={"persona": "manager"}).status_code == 303
    filters = {"period": "day", "date": DAY.isoformat()}
    original = serializers._serialize
    waiting = Event()
    entered = Event()
    calls = []

    def blocked(*args, **kwargs):
        calls.append(1)
        entered.set()
        assert waiting.wait(timeout=5)
        return original(*args, **kwargs)

    monkeypatch.setattr(serializers, "_serialize", blocked)
    with ThreadPoolExecutor(max_workers=2) as pool:
        left = pool.submit(_reply, first, "performance/rollup", **filters)
        assert entered.wait(timeout=5)
        cache = app.extensions["focus_projections"]
        (gate,) = cache._pending.values()
        wait = gate.wait

        def observe_wait(timeout=None):
            waiting.set()
            return wait(timeout)

        monkeypatch.setattr(gate, "wait", observe_wait)
        right = pool.submit(_reply, second, "performance/rollup", **filters)
        assert right.result(timeout=10)["data"] == left.result(timeout=10)["data"]
    assert len(calls) == cache.waiters == cache.misses == cache.hits == 1
    assert not cache._pending

    # If an evaluation changes while an identical reader waits, the key which
    # was computed before it slept is stale. Even a cached body is unsafe.
    from contextlib import contextmanager

    @contextmanager
    def crossed_revision(key):
        _save(svc, number=2)
        yield True

    monkeypatch.setattr(cache, "coalesce", crossed_revision)
    _reply(second, "performance/rollup", code="CURSOR_STALE", **filters)


def test_failed_or_unrelated_requests_never_strand_followers():
    import pytest

    cache = ProjectionCache(2)
    with pytest.raises(ValueError, match="No data"), cache.coalesce(b"a") as waited:
        assert not waited
        with cache.coalesce(b"b") as other:
            assert not other
            assert len(cache._pending) == 2
            with cache.coalesce(b"c") as overflow:
                assert not overflow and len(cache._pending) == 2
        raise ValueError("No data")
    assert not cache._pending
    with cache.coalesce(b"a") as waited:
        assert not waited
        assert cache.get(b"a") is None


def test_sql_job_neighbors_share_only_one_authorized_revision(svc, monkeypatch):  # noqa: F811
    from focus.web import read_model_guard, serializers

    _save(svc)
    client = _client(svc)
    calls = []
    # Exercise real request validation, cache keys and response slicing against
    # the fixture revision clock. SQL ranking is checked by test_performance_pages.
    monkeypatch.setattr(read_model_guard, "SqlReadModels", read_model_guard.FixtureReadModels)
    serialize = serializers._serialize

    def records(ctx, op, params, *args):
        result = serialize(ctx, op, dict(params, job_page=1), *args)
        size = params.get("limit", 50)
        offset = size * (params.get("job_page", 1) - 1)
        calls.append((size, offset))
        job = result["data"]["jobs"][0]
        result["data"]["jobs"] = [dict(job, soi=str(i)) for i in range(offset, min(offset + size, 163))]
        result["data"]["totals"]["groups"] = 163
        return result

    monkeypatch.setattr(serializers, "_serialize", records)
    params = {"level": "team", "node": "PROD-A", "date": DAY.isoformat(), "group": "job_aircraft"}

    def read(**query):
        data = _reply(client, "performance/jobs", **params, **query)["data"]
        assert data["totals"]["groups"] == 163
        return [int(j["soi"]) for j in data["jobs"]]

    assert read() == list(range(50))
    assert read(job_page=2) == list(range(50, 100))
    assert read(job_page=1, limit=100) == list(range(100))
    assert calls == [(100, 0)]
    assert read(job_page=4) == list(range(150, 163))
    assert read(job_page=3, limit=50) == list(range(100, 150))
    assert calls[-1] == (100, 100) and len(calls) == 2
    assert read(job_page=6) == [] and calls[-1] == (100, 200)
    assert read(job_page=2, limit=3) == [3, 4, 5] and calls[-1] == (3, 3)
    assert read(job_page=2, outcome="missed") == list(range(50, 100))
    assert len(calls) == 5
    _save(svc, number=2)
    assert read(job_page=2) == list(range(50, 100)) and len(calls) == 6
    client.post("/auth/demo-login", data={"persona": "lead-prod-a"})
    assert read(job_page=2) == list(range(50, 100)) and len(calls) == 7
    assert (
        client.get("/api/v1/performance/jobs", query_string=dict(params, node="PROD-B")).status_code
        == 403
    )
    assert len(calls) == 7
