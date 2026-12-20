"""Check direct reuse against an independent canonical reconstruction for both real cuts."""

import secrets
from dataclasses import replace
from hashlib import sha256

from focus.clock import FixedClock
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.datasets import FixtureDatasetReader
from focus.data.fixture_store import FixtureStore
from focus.data.fullscale_fixture import FleetSpec, build_fleet
from focus.data.projections import projection_manifest, projection_rows
from focus.data.registry import REGISTRY
from focus.data.scale_fixture import CUTOFF
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.source_values import row_bytes
from focus.policy import load_policy_set
from tools import order_refresh
from tools.template_pair import TemplatePair, _next_cut


def test_real_source_pair_compares_canonical_reconstruction_and_projection_ledger(tmp_path):
    original = load_settings({"FOCUS_ROLE": "source"})
    cfg = replace(original, app_root=tmp_path)
    policies = load_policy_set(original)
    plan = policies.planning
    store = FixtureStore(tmp_path / "store")
    snapshots = Snapshots(store)
    pair = TemplatePair()
    key = secrets.token_bytes(32)
    cut = CUTOFF
    previous = base = None
    spec = FleetSpec(
        aircraft=4,
        baseline_tasks=24,
        rework_tasks=14,
        horizon_days=60,
        team_count=4,
        release_lead_days=30,
        etrac_dates="complete",
    )
    refs = []
    for index in (1, 2):
        clock = FixedClock(cut)
        sources = Sources(store, clock=clock)
        request = AcquireRequest(
            "fixture", cfg.scope_key, cut, f"paired-{index}", scenario=f"pair_{index}"
        )
        top = cfg.app_root / "fixtures" / "inputs" / request.scenario
        build_fleet(spec, cutoff=cut).write(top)
        # A stable producer revision has an unchanged observation clock at the next pull.
        # The new receipt, load of every row and freshness tests still apply.
        network = top / "pnet_dag.json"
        current = strict_loads(network.read_bytes())
        if index == 1:
            initial = current["rows"]
        else:
            assert [dict(r, LOAD_TIMESTAMP=None) for r in current["rows"]] == [
                dict(r, LOAD_TIMESTAMP=None) for r in initial
            ]
            network.write_bytes(canonical_bytes(dict(current, rows=initial)))
        rows = FixtureDatasetReader(clock=clock, scope_key=cfg.scope_key).capture(
            REGISTRY["master_task_list"], top, cut
        )
        assert rows.status == "ROWS"
        stamp = cut.isoformat().replace("+00:00", "Z")
        full = tmp_path / f"full-{index}"
        full.write_bytes(b"".join(row_bytes(row) + b"\n" for row in rows.rows))
        target = {
            "scope": cfg.scope_key,
            "generation": "fixture-pair",
            "cutoff_utc": stamp,
            "revisions": {**dict.fromkeys(order_refresh.FEEDS, index), "pnet_dag": 1},
        }
        census = {
            "scope": cfg.scope_key,
            "dataset": "master_task_list",
            "cutoff_utc": stamp,
            "rows": len(rows.rows),
            "content_sha": rows.content_sha,
        }
        prior = {}
        args = {"full": full}
        if previous is not None:
            delta = tmp_path / "delta"
            edits = []
            for old, now in zip(previous, rows.rows, strict=True):
                if old != now:
                    edits.append(
                        canonical_bytes(
                            {
                                "line": old["LINE_NUMBER"],
                                "soi": old["SHOP_ORDER_IDENTIFIER"],
                                "before_sha": sha256(row_bytes(old)).hexdigest(),
                                "row": now,
                                "op": "UPDATE",
                            }
                        )
                        + b"\n"
                    )
            delta.write_bytes(b"".join(edits))
            prior = {
                "prior": base.proof_sha,
                "lower_revision": 1,
                "changes_sha": sha256(delta.read_bytes()).hexdigest(),
            }
            args = {"base": base, "changes": delta}
        proof = order_refresh.confirm(
            key, **target, first_pull_utc=stamp, captured_at_utc=stamp, census=census, **prior
        )
        with pair.cut(tmp_path, key, proof, **target, **args) as (base, report, stats):
            result = acquire_admit(request, Dependencies(cfg, policies, sources, snapshots))
            assert result.status == "COMPLETE" and result.outcome == "PROMOTED"
        assert report["mode"] == ("full" if index == 1 else "changes")
        assert stats.entries > 0 and stats.charged_bytes <= pair.budget
        assert (stats.hits > 0) == (index == 2)
        previous = rows.rows
        # The independent replay cannot see either trial context.
        checked = rebuild_from_run(
            result.run_id, sources, plan, request.code_ref, settings=cfg, policy_set=policies
        )
        committed = snapshots.get_scoped(cfg.scope_key, result.snapshot_id)
        assert checked.payload.raw == committed.payload.raw
        assert checked.counts == committed.counts and len(checked.census.lines) == 4
        assert checked.gaps_summary == result.gaps_summary
        projections = projection_manifest(projection_rows(checked))
        assert projections.sha256 == committed.projection_manifest_sha
        snapshots.verify(result.snapshot_id, projections)
        refs.append(
            {
                ref.source_run_id
                for edge in checked.sections["graph"].topology.edges
                for ref in edge.evidence
                if edge.rule == "SOURCE_PNET"
            }
        )
        assert refs[-1] == {result.run_id}
        cut = _next_cut(cut, plan)
    assert refs[0].isdisjoint(refs[1]) and pair._bundle is None
