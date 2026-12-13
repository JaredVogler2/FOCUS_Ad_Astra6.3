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
        denied = call("--job", NEXT5, "--phases", exit_code=3, **overrides)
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
        ("--job", NEXT5, "--phases=true"),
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
    assert graph_cli.selected_graph(payload, 1, "target", phases=True) == {
        "status": "unavailable",
        "code": "PHASES_NOT_AVAILABLE",
    }


def test_phase_drilldown_shows_root3_gates_and_parallel_effort(call):
    args = ("--job", "1303/DEMO-1303-ROOT3")
    plain = call(*args)
    assert "phases" not in plain and "totals" not in plain
    result = call(*args, "--phases", role="app")
    assert all(result[k] == v for k, v in plain.items())
    (selected,) = result["dispositions"]
    assert set(result["inspections"]) == {selected["job_id"]}
    trigger = result["inspections"][selected["job_id"]]
    assert trigger["ip_hold_status"] == "SOURCED" and trigger["final_required"]
    assert trigger["raw_counts"]["IN_PROCESS_QUALITY_INSP"] == 2
    assert trigger["other_buyoffs"] == ["ODAUNITMEMBER"]
    phases = result["phases"]
    assert all(p["job"] == selected["job_id"] and p["line"] == 1303 for p in phases)
    assert [p["sequence_in_job"] for p in phases] == list(range(8))
    assert [
        (p["kind"], p["ordinal"], p["elapsed_minutes"], p["standard_person_minutes"]) for p in phases
    ] == [
        ("WORK", 0, 40, 80),
        ("IP_QA", 0, 20, 20),
        ("WORK", 1, 40, 80),
        ("IP_QA", 1, 25, 25),
        ("WORK", 2, 20, 40),
        ("FINAL_QA", 0, 45, 45),
        ("OTHER_BUYOFF", 0, 20, 20),
        ("RELEASE", 0, 0, 0),
    ]
    assert [
        (p["hold_after_work_minutes"], p["hold_evidence"]) for p in phases if p["kind"] == "IP_QA"
    ] == [(40, "FIXTURE-OP-0040"), (80, "FIXTURE-OP-0080")]
    assert phases[6]["is_parallel_branch"] and phases[6]["buyoff_kind"] == "ODAUNITMEMBER"
    assert phases[7]["role_demands"] == []
    for p in phases[:-1]:
        (role,) = p["role_demands"]
        if p["kind"] == "WORK":
            assert (role["role"], role["team"], role["count"]) == ("MECHANIC", "PROD-B", 2)
        else:
            assert (role["role"], role["team"], role["count"]) == ("INSPECTOR", "QA", 1)
    assert result["totals"] == {
        "counts": {
            "jobs": 1,
            "phases": 8,
            "chain_edges": 8,
            "phase_dependencies": 2,
            "work_placeholders": 0,
            "by_kind": {"WORK": 3, "IP_QA": 2, "FINAL_QA": 1, "OTHER_BUYOFF": 1, "RELEASE": 1},
        },
        "work_minutes": 100,
        "work_standard_person_minutes": 200,
        "ip_qa_minutes": 45,
        "final_qa_minutes": 45,
        "qa_minutes": 90,
        "other_buyoff_minutes": 20,
        "summed_phase_minutes": 210,
        "standard_person_minutes": 310,
    }
    seq = {p["id"]: i for i, p in enumerate(phases)}
    assert {(seq[e["pred"]], seq[e["succ"]], e["rule"]) for e in result["chain_edges"]} == {
        *((i, i + 1, "PHASE_CHAIN") for i in range(5)),
        (4, 6, "QA_PARALLEL_BRANCH"),
        (5, 7, "AND_RELEASE"),
        (6, 7, "AND_RELEASE"),
    }
    assert all(e["hard"] and e["type"] == "FS" and e["lag_minutes"] == 0 for e in result["chain_edges"])
    gates = result["phase_dependencies"]
    assert all(e["rule"] == "REWORK_INJECTED" and seq[e["succ"]] == 0 for e in gates)
    peers = result["phase_neighbors"]
    assert set(peers) == {e["pred"] for e in gates}
    assert {(result["labels"][p["job"]], p["kind"]) for p in peers.values()} == {
        ("DEMO-1303-NC3", "RELEASE"),
        ("DEMO-1303-PU3", "RELEASE"),
    }


def test_line_phase_totals_only_cover_selected_jobs_and_release_gates(call):
    line = call("--line", "1305", "--phases")
    assert line["totals"]["counts"]["jobs"] == 3
    assert set(line["labels"]) == {p["job"] for p in line["phases"]}
    assert line["phase_neighbors"] == {}
    (release,) = line["release_milestones"]
    ids = {p["id"]: p["job"] for p in line["phases"]}
    gated = [e for e in line["phase_dependencies"] if e["rule"] == "PART_RELEASE"]
    assert {e["pred"] for e in gated} == {release["id"]}
    assert {ids[e["succ"]] for e in gated} == set(release["scope_keys"])
    root = call("--job", "1304/DEMO-1304-ROOT4", "--phases")
    assert root["totals"]["work_minutes"] == 60
    assert root["phase_dependencies"][0]["succ"] == root["phases"][0]["id"]
    anchor = call("--job", "1301/DEMO-1301-DONE1", "--phases")
    (complete,) = anchor["phases"]
    assert complete["kind"] == "RELEASE" and complete["status"] == "COMPLETE"
    assert anchor["totals"]["work_minutes"] == anchor["totals"]["standard_person_minutes"] == 0
    missing = call("--job", "1306/DEMO-1306-TST6B", "--phases")["totals"]
    assert missing["counts"]["work_placeholders"] == 1
    assert missing["work_minutes"] is missing["standard_person_minutes"] is None
