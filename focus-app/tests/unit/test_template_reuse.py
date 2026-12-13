"""Reusable template rows must never share aircraft IDs, options or evidence between cuts."""

from collections import Counter
from dataclasses import replace
from random import Random
from unittest.mock import patch

import pytest

from focus.data import graph_template as template
from focus.data.datasets import CaptureResult
from focus.data.readiness import DispositionBook
from focus.data.scope import ScopeConfig, build_census
from focus.ids import digest_id
from tests.unit.test_template import _evidence, census_for, override, planning, relation


@pytest.fixture(scope="module")
def policy():
    return planning()


def _result(policy, census, rows, mode, run="cut"):
    book = DispositionBook.from_census(census)
    ordinals = []
    source = digest_id("RUN", ("replay", run))
    dataset_id = digest_id("DS", (source, "pnet_dag"))

    def evidence(name, i):
        ordinals.append(i)
        return replace(_evidence(name, i), source_run_id=source, dataset_id=dataset_id)

    edges, notes, counts = template.instantiate_template(
        census, policy, mode, iter(rows), book, evidence
    )
    return edges, notes, counts, [(j, book[j], book.reasons(j)) for j in book], ordinals


def _check(policy, census, rows, mode="FIXTURE"):
    # Keep the general path's independent grouping, effectivity and winner logic.
    with patch.object(template, "_direct_template", return_value=None):
        full = _result(policy, census, rows, mode)
    observed = _result(policy, census, rows, mode)
    assert observed == full
    edges, notes, counts, _, calls = observed
    assert len(set(calls)) == len(calls)
    assert edges == sorted(
        edges, key=lambda e: (e.line, e.pred_job, e.succ_job, e.type, e.lag_minutes, e.rule, e.hard)
    )
    for edge in edges:
        assert census.by_id[edge.pred_job].key.line == edge.line
        assert census.by_id[edge.succ_job].key.line == edge.line
    return edges, notes, counts


def test_same_native_sois_compile_once_per_model_and_bind_each_aircraft(policy):
    models = ("8", "9", "10") * 5
    census = census_for(policy, **{f"L{i}": (m, "ABCDE") for i, m in enumerate(models, 1)})
    rows = [
        relation("A", "E", "FINISH <= START", "Y", -2),
        relation("B", "E", "START <= START", "N", 0, "8", "8"),
        relation("C", "E", "FINISH <= FINISH", "Y", 2, "9", "9"),
        relation("D", "E", "START <= FINISH", "Y", 2, "10", "10"),
    ]
    with patch.object(template, "_direct_template", wraps=template._direct_template) as compiler:
        edges, notes, counts = _check(policy, census, rows)
    assert compiler.call_count == 3
    assert not notes and counts["advisory_edges"] == 5
    assert len(edges) == 2 * len(models)
    for line, model in enumerate(models, 1):
        direct = {e.type: e for e in edges if e.line == line}
        assert set(direct) == {"FS", {"8": "SS", "9": "FF", "10": "SF"}[model]}
        assert direct["FS"].raw_type == "FINISH <= START"
        assert direct["FS"].lag_minutes == -2
    assert len({id(e.evidence) for e in edges}) == len(rows)


def test_late_option_miss_replays_whole_successor_without_duplicate_emission(policy):
    census = census_for(policy, L1=("9", "ABCD"), L2=("9", "ABD"), L3=("9", "AD"), L4=("9", "ABCD"))
    rows = [
        relation("A", "B", lag=1),
        relation("B", "C", lag=2),
        relation("A", "D"),
        relation("C", "D", lag=3),
    ]
    with patch.object(template, "_search", wraps=template._search) as search:
        edges, notes, counts = _check(policy, census, rows)
    assert not notes and counts["template_bridged"] == 2 and search.call_count >= 2
    assert [
        (e.line, e.lag_minutes, tuple(r.ordinal for r in e.evidence))
        for e in edges
        if e.rule == "BRIDGED_PNET"
    ] == [(2, 5, (1, 3)), (3, 6, (0, 1, 3))]
    assert Counter(e.line for e in edges if e.evidence[0].ordinal == 2) == Counter(range(1, 5))


@pytest.mark.parametrize("mandatory", [False, True])
@pytest.mark.parametrize("mode", ["FIXTURE", "LIVE"])
def test_mixed_duplicates_self_invalid_and_concurrency_use_general_rules(policy, mandatory, mode):
    policy = override(policy, "edges.advisory_mandatory", mandatory)
    census = census_for(policy, L1=("8", "ABCD"), L2=("8", "ABC"), L3=("8", "ABCD"), L4=("9", "ABCD"))
    rows = [
        relation("A", "B", hard="N"),
        relation("A", "B", hard="Y", pm="8", sm="8"),
        relation("B", "B"),
        relation("A", "C", "CONCURRENT"),
        relation("A", "C", "NON-CONCURRENT"),
        relation("A", "C", "FINISH <= START "),
        relation("A", "C", hard="?"),
        relation("B", "C", lag=2**31),
        relation("X", "C", "UNSUPPORTED"),
        relation("D", "C", lag=-1),
        relation("C", "D"),
        relation("A", "unseen"),
    ]
    _, notes, counts = _check(policy, census, rows, mode)
    assert counts["hardness_duplicates"] == 3
    assert counts["template_absent"] == 1
    assert any(n.code == "EDGE_NOT_BRIDGEABLE" for n in notes)


def test_line_model_is_insufficient_and_rework_never_reuses_a_line_binding(policy):
    # First record supplies the line model. The individual job can differ,
    # be untyped, be a duplicated record, or be a rework job on only this line.
    master = []
    for line, model in enumerate(("9", "10", None, "9", "9", "9"), 1):
        for soi in ("A", "B", "C"):
            master.append(
                {
                    "LINE_NUMBER": line,
                    "SHOP_ORDER_IDENTIFIER": soi,
                    "SHOP_ORDER_STATUS": "AVAILABLE",
                    "TEAM": "PROD",
                    "MINOR_MODEL_IDENT": model if soi == "B" else "9",
                    "IS_REWORK": line == 5 and soi == "B",
                    "PARENT_SOI": "A" if line == 5 and soi == "B" else None,
                }
            )
            if line == 4 and soi == "B":
                master.append(dict(master[-1]))
    cut = build_census(
        CaptureResult("master_task_list", "ROWS", tuple(master)), ScopeConfig("DEMO", "787"), policy
    )
    rows = [relation("A", "B", sm="9"), relation("B", "C", pm="9"), relation("A", "C", lag=8)]
    edges, _, _ = _check(policy, cut, rows)
    assert Counter(e.line for e in edges) == {1: 3, 2: 1, 3: 3, 4: 3, 5: 3, 6: 3}
    old = _result(policy, cut, rows, "FIXTURE", "old")[0]
    replay = _result(policy, cut, rows, "FIXTURE", "new")[0]
    assert {e.evidence[0].source_run_id for e in old}.isdisjoint(
        {e.evidence[0].source_run_id for e in replay}
    )
    assert all(a.evidence is not b.evidence for a, b in zip(old, replay, strict=True))


def test_seeded_ordered_comparison_under_sparse_options_and_ambiguous_paths(policy):
    rng = Random(300916)
    for _ in range(32):
        lines = {
            f"L{i}": (
                rng.choice(("8", "9", "10", None)),
                ["A", "F", *rng.sample("BCDE", rng.randrange(5))],
            )
            for i in range(1, 9)
        }
        census = census_for(policy, **lines)
        rows = [
            relation(
                rng.choice(("A", "B", "C", "D", "E", "F", "A ", "X")),
                rng.choice("BCDEFX"),
                kind=rng.choice(
                    (
                        "FINISH <= START",
                        "START <= START",
                        "START <= FINISH",
                        "FINISH <= FINISH",
                        "CONCURRENT",
                        "?",
                    )
                ),
                hard=rng.choice(("Y", "N", "Y", "Y", None)),
                lag=rng.choice((-15, 0, 1, 8, None, "8")),
                pm=rng.choice(("8", "9", None, None)),
                sm=rng.choice(("9", "10", None, None)),
            )
            for _ in range(17)
        ]
        rows.append(dict(rng.choice(rows)))
        _check(policy, census, rows, rng.choice(("FIXTURE", "LIVE")))
