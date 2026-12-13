"""A87. Exercise the Stage 19 host routes with the Stage 26 display binding checks."""

from __future__ import annotations

import json
import sys
from base64 import b64decode
from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.config import load_settings
from focus.data import (
    incumbent_store,
    payloads,
    publication_store,
    runtime_store,
    snapshot_builder,
    staging_snapshot,
)
from focus.data.fixture_store import FixtureStore
from focus.data.plan_store import Plans
from focus.data.read_models import FixtureReadModels
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.publication import projections, serializer, signing
from focus.validation import decode, stored
from focus.web.app import create_app
from focus.web.security import DEMO_PERSONAS, public_scope
from tests.integration.test_publication_service import role, seed

# Observe function bodies, including pre-bound aliases. No repository reads are mocked.
_FORBIDDEN = (
    serializer.decode_plan,
    serializer.read_document,
    decode.decode_candidate,
    decode.decode_candidate_object,
    stored.load_cut,
    staging_snapshot.load_staging_snapshot,
    snapshot_builder.rebuild_from_run,
    snapshot_builder.build_snapshot,
    Sources.read_run,
    Sources.read_datasets,
    Snapshots._get,
    Snapshots._sql_read,
    Plans.head,
    Plans.read_candidate,
    Plans.read_snapshot,
    Plans.read_stage,
    Plans._inflate,
    publication_store.signer_bytes,
    incumbent_store.accepted_artifact,
    payloads.decode_base64,
    payloads.decode_gzip,
    payloads._inflate,
    signing.KeyProvider.get,
    signing.sign,
    signing.verify,
)
_HEADERS = (FixtureReadModels._heads, FixtureReadModels.plan_binding)


@contextmanager
def _monitor(worker_hashes):
    monitor = sys.monitoring
    tool = next(i for i in (3, 4) if monitor.get_tool(i) is None)
    names = {fn.__code__: fn.__qualname__ for fn in (*_FORBIDDEN, *_HEADERS)}
    names[payloads.decode_payload.__code__] = "decode_payload_other"
    calls = Counter(dict.fromkeys(names.values(), 0))

    def hit(code, _offset):
        # Worker metadata uses the same generic JSON integrity check. Distinguish
        # the exact request and result hashes of this completed run, by caller.
        if (
            code is payloads.decode_payload.__code__
            and sys._getframe(2).f_code is runtime_store._payload.__code__
        ):
            digest = sys._getframe(1).f_locals["expected_sha"]
            if digest in worker_hashes:
                calls[worker_hashes[digest]] += 1
                return
        calls[names[code]] += 1

    monitor.use_tool_id(tool, "focus-a87")
    try:
        monitor.register_callback(tool, monitor.events.PY_START, hit)
        for code in names:
            monitor.set_local_events(tool, code, monitor.events.PY_START)
        yield calls
    finally:
        for code in names:
            monitor.set_local_events(tool, code, 0)
        monitor.register_callback(tool, monitor.events.PY_START, None)
        monitor.free_tool_id(tool)


def _manifest(services, done):
    """Run under worker and signer identities before preparing web services."""
    assert done.current and done.plan_id and done.manifest_sha
    scope = services.settings.scope_key
    plans = services.repositories.plans
    plan = publication_store.accepted_plan(plans, scope, done.plan_id)
    expected, actual, matches = projections.verify(services, plan.id)
    assert matches and expected == actual == done.manifest_sha == plan.projection_manifest_sha
    record = plans.store.get("publication:" + scope)["models"][plan.id]["manifest"]
    assert record["sha"] == actual and record["counts"] == done.counts
    key = signing.KeyProvider(role(services, "signer").settings, services.policies.planning).get()
    assert key.key_id == record["key_id"] == plan.key_id
    signature = b64decode(record["signature"], validate=True)
    assert signing.verify(signing.display_envelope(plan.id, actual), signature, key)
    assert not signing.verify(signing.display_envelope(plan.id, "0" * 64), signature, key)
    return {
        "plan_id": plan.id,
        "counts": record["counts"],
        "signed_manifest_sha": record["sha"],
        "stored_rows_sha": actual,
        "signature_verified_by_signer": True,
        "changed_hash_refused": True,
    }


def _exercise(app, requests, persona, snap, done, worker):
    client = app.test_client()
    token = None

    def call(endpoint, status=200, **options):
        rule = next(rule for rule in app.url_map.iter_rules() if rule.endpoint == endpoint)
        (method,) = rule.methods - {"OPTIONS", "HEAD"}
        path = rule.rule.replace("<run_id>", worker).replace("<path:filename>", "mark.svg")
        path = path.replace("<pipeline_id>", "PIP-" + "a" * 64).replace(
            "<source_run_id>", snap.source_run_id
        )
        if method == "POST" and token:
            options["headers"] = {"X-CSRF-Token": token}
        with client.open(path, method=method, **options) as response:
            requests[rule.rule][str(response.status_code)] += 1
            assert response.status_code == status, (persona, path, response.status_code)
            assert b'"gzip":' not in response.data and b'"signature":' not in response.data
            return response.get_json() if response.is_json else response.data

    if persona:
        call("login", 303, json={"persona": persona})
    for endpoint in ("landing", "live", "docs", "openapi", "static"):
        call(endpoint)
    for endpoint, layout in (("dashboard", "ios"), ("classic", "classic")):
        page = call(endpoint, 200 if persona else 302)
        if persona:
            assert f'data-layout="{layout}"'.encode() in page

    # The signer verified the signature before this request. The web verifies
    # the bound manifest, counts and validation header without that key.
    readiness = call("ready")
    assert readiness["status"] == "ready" and readiness["reasons"] == []
    context = call("get_context")
    assert context["status"] == "ready"
    data = context["data"]
    if persona:
        assert data["scope"] == public_scope(DEMO_PERSONAS[persona])
        assert data["source"]["run_id"] == snap.source_run_id
        head = data["plans"]["EXECUTABLE"]
        assert head["plan_id"] == done.plan_id and head["head_version"] == done.head_version
        assert head["manifest_ok"] and data["capabilities"]["executable_plan"]
        token = data["csrf_token"]
        assert token
    else:
        assert not data["identity"]["authenticated"] and "plans" not in data
    operator = persona in {"manager", "operator", "excusal"}
    code = 200 if operator else 404 if persona else 401
    pipeline_reader = operator or persona == "ie"
    source_reader = pipeline_reader or persona in {"quality", "supply"}
    call("get_pipeline_run", 404 if pipeline_reader else 403 if persona else 401)
    call("get_source_run", 200 if source_reader else 403 if persona else 401)
    history = call("get_run", code)
    if operator:
        assert history["data"]["run_id"] == worker
    if persona:
        # This completed worker cannot be cancelled, including by the manager.
        call("cancel_run", 409 if operator else 404, json={})

    for name, arguments in (("get_context", {}), ("get_run", {"run_id": worker})):
        query = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        msg = call("mcp", json=query)
        if name == "get_context":
            view = msg["result"]["structuredContent"]["data"]
            assert view["csrf_token"] is None and view.get("plans") == data.get("plans")
        elif operator:
            assert msg["result"]["structuredContent"] == history
        else:
            assert msg["error"]["data"]["error"]["code"] == history["error"]["code"]
    if persona:
        call("logout", 303, json={})


def audit(root):
    services, snap, _, prepared, done = seed(root)
    manifest = _manifest(services, done)
    worker = prepared.expected.worker_run_id
    assert worker
    run = services.repositories.worker_runs.get(worker, scope_key=snap.scope, requested_by=None)
    worker_hashes = {
        run.request_sha: "worker_request",
        sha256(run.result_receipt).hexdigest(): "worker_receipt",
    }
    cfg = load_settings(
        {"FOCUS_ROLE": "web", "FOCUS_RUNTIME_DIR": str(root.resolve()), "FOCUS_MCP_ENABLED": "true"}
    )
    assert cfg.sign_key_ref is None and cfg.signing_secret is None
    with _monitor(worker_hashes) as calls:
        app = create_app(cfg, clock=services.clock)
        # The expanded API matrix is exercised in test_no_artifact_decode.py.
        original = {
            "landing",
            "live",
            "docs",
            "openapi",
            "static",
            "dashboard",
            "classic",
            "ready",
            "get_context",
            "get_run",
            "get_source_run",
            "get_pipeline_run",
            "mcp",
            "cancel_run",
            "login",
            "logout",
        }
        requests = {
            rule.rule: Counter() for rule in app.url_map.iter_rules() if rule.endpoint in original
        }
        for persona in (None, *DEMO_PERSONAS):
            _exercise(app, requests, persona, snap, done, worker)
    assert all(requests.values())
    assert calls["FixtureReadModels._heads"] == calls["FixtureReadModels.plan_binding"] > 0
    assert (
        calls["worker_request"]
        == calls["worker_receipt"]
        == 2 * requests["/api/v1/runs/<run_id>"]["200"]
    )
    assert not calls["decode_payload_other"], calls
    assert all(calls[fn.__qualname__] == 0 for fn in _FORBIDDEN), calls
    return {
        "case": "A87",
        "scope": "Stage 19 publication with Stage 26 display binding",
        "manifest": manifest,
        "counted_calls": calls,
        "responses_by_route_and_status": requests,
        "requests": sum(sum(row.values()) for row in requests.values()),
        "personas": list(DEMO_PERSONAS),
        "anonymous": True,
        "web_reports_binding_verified": True,
        "web_reports_signature_verified": False,
    }


def test_a87_web_never_decodes_payloads(tmp_path):
    audit(tmp_path)


if __name__ == "__main__":
    with TemporaryDirectory() as root:
        print(json.dumps(audit(Path(root)), indent=2, sort_keys=True))


def test_bounded_atomic_fixture_headers(tmp_path, monkeypatch):
    import pytest

    from focus.data import fixture_store
    from focus.data.sql import SqlError
    from focus.ids import digest_id

    store = FixtureStore(tmp_path)
    scope = "aircraft-demo"
    slot = "publication:" + scope
    assert store.publication_headers(scope) == {} and store.revision_id(slot) is None
    assert not store.publication_headers("different")

    def commit(version):
        with store.transaction(slot) as state:
            identity = digest_id("PLN", ("fixture", version))
            state["opaque"] = "z" * 1_000_000
            state["heads"] = {
                "EXECUTABLE": {
                    "plan_id": identity,
                    "version": version,
                    "accepted_at": "2026-10-26T10:00:00Z",
                }
            }
            state["plans"] = {identity: {"projection_manifest_sha": "a" * 64}}
            state["models"] = {identity: {"manifest": {"sha": "a" * 64}}}
        return identity

    first = commit(1)
    revision = store.revision_id(slot)
    pointer = store._folder(slot) / "HEAD"
    assert pointer.stat().st_size < 4096
    write = fixture_store._write

    def fail_before_swap(path, raw, *, immutable):
        if path.name == "HEAD":
            raise OSError("interrupted")
        write(path, raw, immutable=immutable)

    with monkeypatch.context() as patch:
        patch.setattr(fixture_store, "_write", fail_before_swap)
        with pytest.raises(SqlError, match="REPOSITORY_UNAVAILABLE"):
            commit(2)
    assert store.revision_id(slot) == revision
    assert store.publication_headers(scope)["EXECUTABLE"]["plan_id"] == first
    second = commit(2)
    assert store.revision_id(slot)[0] == 2
    with monkeypatch.context() as patch:
        patch.setattr(fixture_store, "_read", lambda *_: pytest.fail("read publication body"))
        patch.setattr(fixture_store, "file_digest", lambda *_: pytest.fail("hashed publication body"))
        assert store.publication_headers(scope)["EXECUTABLE"]["plan_id"] == second
    original = pointer.read_bytes()
    for corrupt in (original.replace(second.encode(), first.encode()), b" " * 4097):
        pointer.write_bytes(corrupt)
        with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
            store.publication_headers(scope)
    pointer.write_bytes(original)
    path = pointer.parent / (fixture_store.strict_loads(original)["sha"] + ".json")
    path.write_bytes(b"damaged")
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        store.revision_id(slot)
    path.unlink()
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        store.publication_headers(scope)
