"""No line-specific endpoint, decision, source evidence or loader authority crosses cuts."""

import secrets
from dataclasses import FrozenInstanceError, replace
from hashlib import sha256
from types import SimpleNamespace

import pytest

from focus.data import graph_template as graph
from focus.data.acquisition import AcquireResult
from focus.data.datasets import CaptureResult
from focus.data.readiness import DispositionBook
from focus.data.registry import REGISTRY
from focus.ids import digest_id
from tests.unit.test_order_delta import SCOPE, ndjson, order
from tests.unit.test_order_history import BASE, _manifest
from tests.unit.test_template import _evidence, census_for, override, planning, relation
from tools import order_refresh as exchange
from tools.template_pair import TemplatePair, _cut

NEXT = "2026-10-26T18:10:00Z"
LATER = "2026-10-27T02:40:00Z"
ORDERS = [order(line, op) for line in (1201, 1202, 1203) for op in "ABC"]


def _row(*args, **kwargs):
    return (
        dict.fromkeys(REGISTRY["pnet_dag"].projection)
        | relation(*args, **kwargs)
        | {"LOAD_TIMESTAMP": "2026-10-26T05:35:00"}
    )


ROWS = (_row("A", "B", lag=1), _row("B", "C", lag=-2))


@pytest.fixture(scope="module")
def policy():
    return planning()


def _capture(name, rows):
    return CaptureResult(name, "ROWS", tuple(rows), content_sha=sha256(ndjson(rows)).hexdigest())


def _ctx(policy, at, rows=ROWS):
    cuts = dict.fromkeys(exchange.FEEDS)
    cuts["master_task_list"] = _capture("master_task_list", ORDERS)
    cuts["pnet_dag"] = _capture("pnet_dag", rows)
    return SimpleNamespace(
        cutoff=_cut(at),
        mode="FIXTURE",
        policy=policy,
        captures=cuts,
        admission_revision=10,
        settings=SimpleNamespace(scope_key=SCOPE, mode="fixture", role="source"),
        run=SimpleNamespace(
            id=digest_id("RUN", (SCOPE, at)), mode="FIXTURE", scope=SCOPE, cutoff=_cut(at)
        ),
    )


def _proof(key, folder, *, at, prior=None, changed=False):
    first = prior is None
    frozen = {
        "scope": SCOPE,
        "generation": "GEN-A",
        "cutoff_utc": at,
        "revisions": dict.fromkeys(exchange.FEEDS, 1 if first else 2),
    }
    if not changed:
        frozen["revisions"]["pnet_dag"] = 1
    file = folder / ("prior" if first else "delta")
    file.write_bytes(ndjson(ORDERS) if first else b"")
    extra = (
        {}
        if first
        else {"lower_revision": 1, "prior": prior.proof_sha, "changes_sha": sha256(b"").hexdigest()}
    )
    proof = exchange.confirm(
        key, **frozen, first_pull_utc=at, captured_at_utc=at, census=_manifest(at, ORDERS), **extra
    )
    parts = {"full": file} if first else {"base": prior, "changes": file}
    return dict(root=folder, key=key, proof=proof, **frozen, **parts)


def _build(ctx, jobs=("ABC", "ABC", "ABC")):
    census = census_for(ctx.policy, **{f"L{i}": ("9", row) for i, row in enumerate(jobs, 1201)})
    source = ctx.run.id
    dataset = digest_id("DS", (source, "pnet_dag"))

    def ref(name, i):
        return replace(_evidence(name, i), source_run_id=source, dataset_id=dataset)

    book = DispositionBook.from_census(census)
    return graph.instantiate_template(
        census, ctx.policy, ctx.mode, ctx.captures["pnet_dag"].rows, book, ref
    ), {k: (book[k], book.reasons(k)) for k in book}


def _admission(ctx, jobs=("ABC", "ABC", "ABC"), *, outcome="PROMOTED"):
    trial = graph._source_trial.get()
    with trial.admit(ctx):
        observed = _build(ctx, jobs)
    result = AcquireResult(
        ctx.run.id, "COMPLETE", outcome, False, "SNP-" + "1" * 64, outcome == "PROMOTED", 1
    )
    trial.promoted(result)
    return observed


@pytest.fixture
def first(tmp_path, policy):
    def prepare(*, budget=65536, rows=ROWS):
        pair = TemplatePair(budget=budget)
        key = secrets.token_bytes(32)
        ctx = _ctx(policy, BASE, rows)
        with pair.cut(**_proof(key, tmp_path, at=BASE)) as (base, report, stats):
            actual = _admission(ctx)
        assert report["mode"] == "full"
        assert actual == _build(ctx)
        assert not stats.hits
        return pair, key, base, stats

    return prepare


def test_hits_rebind_to_new_evidence_and_recheck_each_endpoint(tmp_path, policy, first):
    pair, key, base, cold = first()
    assert cold.entries == cold.compiled == 2 and 0 < cold.charged_bytes < 65536
    bundle = pair._bundle
    with pytest.raises(FrozenInstanceError):
        bundle.key = ()
    with pytest.raises(TypeError):
        bundle.entries["9", "B"] = ()
    with pytest.raises(AttributeError):
        bundle.entries["9", "B"][0].lag = 5
    args = _proof(key, tmp_path, at=NEXT, prior=base)
    ctx = _ctx(policy, NEXT)
    jobs = ("ABC", "AC", "ABC")
    with pair.cut(**args) as (_, report, stats):
        observed = _admission(ctx, jobs)
    assert report["mode"] == "changes" and stats.hits == 2 and not stats.compiled
    assert observed == _build(ctx, jobs)
    (edges, _, counts), _ = observed
    assert counts["template_bridged"] == 1
    assert all(r.source_run_id == ctx.run.id for e in edges for r in e.evidence)
    assert pair._bundle is graph._direct_lookup.get() is graph._source_trial.get() is None
    with pytest.raises(ValueError, match="TEMPLATE_PAIR_CLOSED"), pair.cut(**args):
        pytest.fail("third shift reused a template")


@pytest.mark.parametrize(
    "change", ["lag", "order", "clock", "revision", "policy", "rule", "schema", "skipped"]
)
def test_same_count_changes_evict_before_reuse(tmp_path, policy, first, change):
    pair, key, base, _ = first()
    at = LATER if change == "skipped" else NEXT
    rows = ROWS
    if change == "lag":
        rows = (dict(rows[0], OFFSET_MINUTES=4), rows[1])
    elif change == "clock":
        rows = (dict(rows[0], LOAD_TIMESTAMP="2026-10-26T10:00:00"), rows[1])
    elif change == "order":
        rows = tuple(reversed(rows))
    elif change == "policy":
        policy = replace(policy, revision=policy.revision + 1)
    elif change == "rule":
        policy = override(
            policy, "edges.advisory_mandatory", not policy.bool("edges.advisory_mandatory")
        )
    ctx = _ctx(policy, at, rows)
    if change == "schema":
        ctx.captures["pnet_dag"] = replace(ctx.captures["pnet_dag"], schema_sha="b" * 64)
    with pair.cut(**_proof(key, tmp_path, at=at, prior=base, changed=change == "revision")) as (
        _,
        _,
        stats,
    ):
        observed = _admission(ctx)
    assert stats.evicted and not stats.hits and stats.compiled == 2
    assert observed == _build(ctx)
    assert pair._bundle is None


@pytest.mark.parametrize(
    "fault",
    ["role", "mode", "scope", "cut", "order", "pnet", "wrong_vector", "unsigned", "interrupted"],
)
def test_unverified_inputs_never_seed_a_later_shift(tmp_path, policy, first, fault):
    pair, key, base, _ = first()
    args = _proof(key, tmp_path, at=NEXT, prior=base)
    ctx = _ctx(policy, NEXT)
    if fault == "role":
        ctx.settings.role = "app"
    if fault == "mode":
        ctx.settings.mode = "live"
    if fault == "scope":
        ctx.run.scope = "OTHER"
    if fault == "cut":
        ctx.run.cutoff = _cut(LATER)
    if fault == "order":
        ctx.captures["master_task_list"] = _capture("master_task_list", list(reversed(ORDERS)))
    if fault == "pnet":
        ctx.captures["pnet_dag"] = replace(ctx.captures["pnet_dag"], rows=tuple(reversed(ROWS)))
    if fault == "wrong_vector":
        args["revisions"]["pnet_dag"] += 1
    if fault == "unsigned":
        args["key"] = secrets.token_bytes(32)
    with pytest.raises((ValueError, SystemExit)), pair.cut(**args):
        if fault == "interrupted":
            with graph._source_trial.get().admit(ctx):
                raise SystemExit
        _admission(ctx)
    assert pair._bundle is None and graph._source_trial.get() is graph._direct_lookup.get() is None


@pytest.mark.parametrize("budget", [1, 4096, 4550])
def test_low_budget_preserves_direct_and_general_paths(tmp_path, policy, first, budget):
    pair, key, base, stats = first(budget=budget)
    assert stats.evicted and not stats.entries and pair._bundle is None
    with pair.cut(**_proof(key, tmp_path, at=NEXT, prior=base)) as (_, _, new):
        actual = _admission(_ctx(policy, NEXT))
    assert not new.hits and actual == _build(_ctx(policy, NEXT))


def test_ambiguous_successors_are_never_cached(tmp_path, policy, first):
    rows = (*ROWS, ROWS[1])
    pair, key, base, cold = first(rows=rows)
    assert cold.fallbacks == cold.entries == 1 and ("9", "C") not in pair._bundle.entries
    with pair.cut(**_proof(key, tmp_path, at=NEXT, prior=base)) as (_, _, stats):
        ctx = _ctx(policy, NEXT, rows)
        actual = _admission(ctx)
    assert stats.hits == stats.compiled == stats.fallbacks == 1
    assert actual == _build(ctx)


@pytest.mark.parametrize("outcome", ["SUPERSEDED", "ALREADY_ADMITTED", "REJECTED"])
def test_unpromoted_or_recovered_cut_cannot_seed(tmp_path, policy, outcome):
    pair = TemplatePair()
    key = secrets.token_bytes(32)
    with pair.cut(**_proof(key, tmp_path, at=BASE)):
        _admission(_ctx(policy, BASE), outcome=outcome)
    assert not pair._bundle
