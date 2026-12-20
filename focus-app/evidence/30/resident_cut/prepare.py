"""Two real synthetic cuts. Confirm orders separately from each exchange."""

import secrets
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

from focus.clock import FixedClock
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.datasets import FixtureDatasetReader
from focus.data.fixture_store import FixtureStore
from focus.data.fullscale_fixture import FleetSources, FleetSpec, build_fleet
from focus.data.scale_fixture import CUTOFF, SEED
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.source_values import canonical_row, capture_converter
from focus.policy import load_policy_set
from tools import order_refresh
from tools.benchmark_cycle import _require
from tools.order_delta import _SPEC, _key
from tools.template_pair import TemplatePair, _next_cut

from ..verified_refresh.study import _stamp, _write

# A recorded observation in this fixture's local source clock, seven hours
# before this trial's cut. All three arms check actual freshness on this clock.
PREVIOUS = CUTOFF - timedelta(hours=7)
SPEC = FleetSpec(
    aircraft=50,
    seed=SEED,
    baseline_tasks=64,
    rework_tasks=40,
    release_lead_days=30,
    horizon_days=90,
    cs722_profile=True,
    rework_weights=(1, 1, 4, 4),
    etrac_dates="complete",
)


@contextmanager
def stable_network():
    generate = FleetSources._generate
    stamp = build_fleet(SPEC, cutoff=PREVIOUS)._refresh
    _require(stamp is not None)

    def source(self, name):
        _require(self.spec == SPEC and self._refresh in (stamp, None))
        if name == "pnet_dag":
            yield from self.workload.iter_pnet_rows(load_timestamp=stamp)
        else:
            yield from generate(self, name)

    with patch.object(FleetSources, "_generate", source):
        yield


def _producer(t):
    convert = capture_converter()
    orders = {}
    for raw in build_fleet(SPEC, cutoff=t).iter_rows("master_task_list"):
        row, issues = canonical_row(_SPEC, raw, convert=convert)
        key = _key(row["LINE_NUMBER"], row["SHOP_ORDER_IDENTIFIER"])
        _require(not issues and key not in orders)
        orders[key] = row
    return orders


def _prepare(folder, cfg, key, t, prior=None, base=None):
    earlier = t == PREVIOUS
    rows = _producer(t)
    transfer = folder / ("full" if earlier else "changes")
    exchange = _write(transfer, rows, prior)
    # Independent extraction from a new fixture and ordered reader. None of the
    # transferred rows, producer buffers or history databases feed this count.
    name = "prior" if earlier else "target"
    inputs = cfg.app_root / "fixtures/inputs" / name
    fixture = build_fleet(SPEC, cutoff=t)
    if earlier:
        fixture.write(inputs)
    else:
        from focus.codec import canonical_bytes

        inputs.mkdir(parents=True)
        (inputs / "master_task_list.json").write_bytes(
            canonical_bytes(fixture.datasets["master_task_list"])
        )
    view = FixtureDatasetReader(clock=FixedClock(t), scope_key=cfg.scope_key).capture(_SPEC, inputs, t)
    _require(view.status == "ROWS" and not view.errors and len(view.rows) == len(rows))
    stamp = _stamp(t)
    scope = cfg.scope_key
    census = {
        "dataset": _SPEC.name,
        "scope": scope,
        "cutoff_utc": stamp,
        "rows": len(view.rows),
        "content_sha": view.content_sha,
    }
    frozen = {
        "scope": scope,
        "generation": "paired-1",
        "cutoff_utc": stamp,
        "revisions": {**dict.fromkeys(order_refresh.FEEDS, 1 if earlier else 2), "pnet_dag": 1},
    }
    updates = {} if earlier else {"prior": base.proof_sha, "changes_sha": exchange, "lower_revision": 1}
    proof = order_refresh.confirm(
        key, **frozen, census=census, first_pull_utc=stamp, captured_at_utc=stamp, **updates
    )
    params = {"full": transfer} if earlier else {"base": base, "changes": transfer}
    return rows, {"root": folder, "key": key, "proof": proof, **frozen, **params}


@contextmanager
def producer_pair(scope, warm, metrics):
    """Charge even the prior fixture setup. It cannot be counted as a latency saving."""
    _require(type(warm) is bool)
    with TemporaryDirectory() as root, stable_network():
        folder = Path(root)
        settings = load_settings(
            {"FOCUS_MODE": "fixture", "FOCUS_ROLE": "source", "FOCUS_SCOPE_KEY": scope}
        )
        policies = load_policy_set(settings)
        cfg = replace(settings, app_root=folder)
        _require(_next_cut(PREVIOUS, policies.planning) == CUTOFF)
        pair = TemplatePair()
        key = secrets.token_bytes(32)
        start = perf_counter_ns()
        prior, first = _prepare(folder, cfg, key, PREVIOUS)
        with pair.cut(**first) as (base, _, before):
            store = FixtureStore(folder / "local")
            snapshots = Snapshots(store)
            sources = Sources(store, clock=FixedClock(PREVIOUS))
            result = acquire_admit(
                AcquireRequest("fixture", scope, PREVIOUS, "fixture-pair-prior", scenario="prior"),
                Dependencies(cfg, policies, sources, snapshots),
            )
            _require(result.outcome == "PROMOTED" and before.entries > 0, "PRIOR_CUT_NOT_ADMITTED")
        metrics["prior"] = asdict(before)
        current = perf_counter_ns()
        _, second = _prepare(folder, cfg, key, CUTOFF, prior, base)
        if not warm:
            pair.close()
        with pair.cut(**second) if warm else _cold(second) as (_, report, counts):
            _require(report["mode"] == "changes")
            metrics.update(
                previous_ns=current - start,
                exchange_ns=perf_counter_ns() - current,
                orders=report["rows"],
                prior_orders=len(prior),
                content_sha=report["content_sha"],
                change_bytes=(folder / "changes").stat().st_size,
                delta_sha=sha256((folder / "changes").read_bytes()).hexdigest(),
            )
            yield
            metrics["target"] = asdict(counts) if warm else None
            if warm:
                _require(counts.hits > 0 and not counts.evicted, "TEMPLATE_HIT_REQUIRED")


@contextmanager
def _cold(args):
    base, report = order_refresh.refresh(**args)
    yield base, report, None


if __name__ == "__main__":
    metrics = {}
    with producer_pair("SITE=DEMO;PROGRAM=787:dated-722-demo-50-2601027:1:0", False, metrics):
        pass
    print(metrics)
