"""Read-only dependency drilldown over a sealed manufacturing_demo snapshot."""

from dataclasses import replace
from datetime import timedelta

import pytest

from focus.cli import main
from focus.clock import FIXTURE_CLOCK
from focus.codec import strict_loads
from focus.config import load_settings
from focus.data import graph_cli
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.graph_encoding import encode_job_edges
from focus.data.graph_types import EdgeType, JobEdge
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.policy import load_policy_set

NEXT5 = "1305/DEMO-1305-NEXT5"


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    root = tmp_path_factory.mktemp("graph")
    cfg = load_settings({"FOCUS_ROLE": "source", "FOCUS_RUNTIME_DIR": str(root)})
    store = FixtureStore(root / cfg.scenario_id)
    deps = Dependencies(
        cfg, load_policy_set(cfg), Sources(store, clock=FIXTURE_CLOCK), Snapshots(store)
    )
    cut = FIXTURE_CLOCK.now() - timedelta(minutes=20)
    result = acquire_admit(AcquireRequest("fixture", cfg.scope_key, cut, "gate-11-cli"), deps)
    assert result.status == "COMPLETE"
    return cfg, result.snapshot_id


@pytest.fixture
def call(demo, monkeypatch, capsys):
    cfg, sid = demo

    def invoke(*args, exit_code=0, snapshot=sid, **overrides):
        monkeypatch.setattr(graph_cli, "load_settings", lambda: replace(cfg, **overrides))
        assert main(["snapshot-graph", "--snapshot", snapshot, *args, "--json"]) == exit_code
        captured = capsys.readouterr()
        assert not captured.err and "DEMO-A1-" not in captured.out
        return strict_loads(captured.out)

    return invoke


def test_line_and_job_explain_the_same_captured_release(call, demo):
    line = call("--line", "1305")
    job = call("--job", NEXT5, role="app")
    for key in (
        "snapshot_id",
        "cutoff",
        "source_run_id",
        "policy_id",
        "line",
        "labels",
        "release_milestones",
        "shortages",
        "edges",
    ):
        assert job[key] == line[key]
    assert line["snapshot_id"] == demo[1] and line["line"] == 1305
    assert len(line["dispositions"]) == 3 and line["cycles"] == []
    (selected,) = job["dispositions"]
    assert selected["soi"] == "DEMO-1305-NEXT5"
    assert "PREDECESSOR_NOT_EXECUTABLE: 1305/DEMO-1305-ROOT5" in selected["executable_only"]
    (edge,) = job["edges"]
    assert edge["succ_job"] == selected["job_id"] and edge["hard"]
    assert job["labels"][edge["pred_job"]] == "DEMO-1305-ROOT5"
    (release,) = job["release_milestones"]
    (part,) = job["shortages"]
    assert release["id"] == part["release_id"] and part["record_id"] == 50501
    assert release["native_key"] == "R:PART:50501" and release["status"] == "CONDITIONAL"
    assert release["forecast_at"] == "2026-10-28T04:00:00Z" and release["ready_at"] is None
    assert {job["labels"][i] for i in release["scope_keys"]} == {"DEMO-1305-CHILD5", "DEMO-1305-ROOT5"}


def test_rework_links_and_continuation_diagnostics_are_scoped(call):
    line = call("--line", "1303")
    assert [e["rule"] for e in line["edges"]] == ["REWORK_INJECTED"] * 2
    assert {r["defect_origin_team"] for r in line["rework_links"]} == {"PROD-A", "SUPPLIER-DEMO"}
    child = call("--job", "1303/DEMO-1303-PU3")
    assert set(child["labels"].values()) == {"DEMO-1303-PU3", "DEMO-1303-ROOT3"}
    assert len(child["edges"]) == len(child["rework_links"]) == len(child["dispositions"]) == 1
    assert not child["release_milestones"] and not child["shortages"]
    root = call("--job", "1304/DEMO-1304-ROOT4")
    assert {d["code"] for d in root["diagnostics"]} == {
        "IN_PROGRESS_CONTINUATION_HOLD",
        "SEQUENCE_VIOLATION",
    }


def test_access_is_checked_before_snapshot_read(call, monkeypatch):
    def forbidden(*args):
        pytest.fail("read graph before scope authorization")

    monkeypatch.setattr(Snapshots, "get", forbidden)
    for overrides in ({"role": "web"}, {"mode": "live"}, {"scope_key": "other"}):
        denied = call("--job", NEXT5, exit_code=3, **overrides)
        assert denied["code"] == "SNAPSHOT_UNAVAILABLE" and "labels" not in denied


def test_bad_input_and_exact_native_key(call):
    for args in (
        (),
        ("--line", "1305", "--job", NEXT5),
        ("--line", "01305"),
        ("--line", "2147483648"),
        ("--job", "1305"),
        ("--job", "1305/   "),
        ("--job", "1.0/SOI"),
        ("--job", NEXT5, "--unknown"),
    ):
        assert call(*args, exit_code=2)["code"] == "INVALID_ARGUMENTS"
    assert call("--line", "1305", snapshot="bad", exit_code=2)["code"] == "INVALID_ARGUMENTS"
    assert call("--line", "99999", exit_code=2)["code"] == "LINE_NOT_FOUND"
    assert call("--job", NEXT5 + " ", exit_code=2)["code"] == "JOB_NOT_FOUND"


def test_upstream_release_walk_respects_completion_advisories_direction_and_cycles():
    def edge(pred, succ, hard=True, kind=EdgeType.FS):
        mode = "SAME_START" if kind is EdgeType.CONCURRENT else None
        return JobEdge(pred, succ, 1, kind, 0, hard, "TEMPLATE", kind, None, mode, None, ())

    edges = (
        edge("material", "partner"),
        edge("partner", "target", kind=EdgeType.CONCURRENT),
        edge("partner", "material"),
        edge("advisory", "target", False),
        edge("past", "anchor"),
        edge("anchor", "target"),
        edge("target", "downstream"),
    )
    ids = ("material", "partner", "target", "advisory", "past", "anchor", "downstream")
    jobs = [
        {
            "job_id": job,
            "soi": job,
            "line": 1,
            "disposition": "VERIFIED_COMPLETE" if job == "anchor" else "ADMITTED",
        }
        for job in ids
    ]
    releases = [
        {"line": 1, "scope_keys": [job]} for job in ("material", "advisory", "past", "downstream")
    ]
    graph = {
        "job_edges": encode_job_edges(edges, ids),
        "topo_order": ids,
        "rework_links": [],
        "cycles": [["partner", "material"]],
        "release_milestones": releases,
        "diagnostics": [],
    }
    parts = {"shortages": [], "diagnostics": []}
    payload = {
        "census": {"jobs": jobs},
        "sections": {"graph": graph, "parts": parts},
        "source_run_id": "test",
        "cutoff_utc": "2026-10-26T10:00:00Z",
        "policy_id": "test",
    }
    target = graph_cli.selected_graph(payload, 1, "target")
    assert target["release_milestones"] == [releases[0]]
    assert len(target["edges"]) == 4 and any(not e["hard"] for e in target["edges"])
    assert set(target["labels"]) == {
        "target",
        "partner",
        "material",
        "advisory",
        "anchor",
        "downstream",
    }
    assert not graph_cli.selected_graph(payload, 1, "anchor")["release_milestones"]
