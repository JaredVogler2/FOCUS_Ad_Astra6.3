"""A25, A209, A229. Match typed dependencies to each carried job without a fleet cross join."""

from dataclasses import replace

import pytest

from focus.codec import content_sha256
from focus.config import load_settings
from focus.contracts.runs import EvidenceRef
from focus.data.datasets import CaptureResult
from focus.data.graph_template import instantiate_template
from focus.data.readiness import DispositionBook
from focus.data.scope import ScopeConfig, build_census
from focus.ids import digest_id
from focus.policy import load_policy_set


def planning():
    return load_policy_set(load_settings({})).planning


def override(policy, key, value, authority=None):
    original = policy.raw(key)
    altered = replace(original, value=value, authority=authority or original.authority)
    return replace(policy, values={**policy.values, key: altered})


def census_for(policy, **lines):
    rows = tuple(
        {
            "LINE_NUMBER": int(line[1:]),
            "SHOP_ORDER_IDENTIFIER": job,
            "SHOP_ORDER_STATUS": "AVAILABLE",
            "TEAM": "PROD",
            "MINOR_MODEL_IDENT": model,
        }
        for line, (model, jobs) in lines.items()
        for job in jobs
    )
    return build_census(
        CaptureResult("master_task_list", "ROWS", rows), ScopeConfig("DEMO", "787"), policy
    )


def relation(pred="A", succ="B", kind="FINISH <= START", hard="Y", lag=0, pm=None, sm=None):
    return {
        "PREDECESSOR_SOI": pred,
        "SUCCESSOR_SOI": succ,
        "RELATIONSHIP_TYPE": kind,
        "IS_HARD": hard,
        "OFFSET_MINUTES": lag,
        "PRED_MINOR_MODEL": pm,
        "SUC_MINOR_MODEL": sm,
    }


def _evidence(dataset, ordinal, revision=None):
    assert dataset == "pnet_dag"
    run = digest_id("RUN", ("test", "template"))
    return EvidenceRef(
        digest_id("DS", (run, dataset)), ordinal, revision, *("a" * 64,) * 3, None, None, run
    )


def instantiate(policy, census, rows, mode="FIXTURE"):
    book = DispositionBook.from_census(census)
    edges, notes, counts = instantiate_template(census, policy, mode, rows, book, _evidence)
    return edges, notes, counts, book


@pytest.fixture(scope="module")
def policy():
    return planning()


def test_effectivity_and_no_cross_join(policy):
    census = census_for(
        policy,
        L1=("9", "AB"),
        L2=("10", "AB"),
        L3=("9", "A"),
        L4=("9", "B"),
        L5=(None, "AB"),
        L6=("9", ["A ", "B"]),
        L7=("9", "aB"),
    )
    rows = [
        relation(pm="9"),
        relation(sm="10", lag=-13),
        relation(pred="A ", lag=12),
        relation(succ="D"),
    ]
    edges, notes, counts, book = instantiate(policy, census, rows)
    assert not notes
    assert sorted((e.line, e.lag_minutes) for e in edges) == [
        (1, 0),
        (2, -13),
        (5, -13),
        (5, 0),
        (6, 12),
    ]
    assert counts["template_rows"] == 4 and counts["template_absent"] == 1
    assert counts["template_pred_absent"] == 8
    for edge in edges:
        assert census.by_id[edge.pred_job].key.line == census.by_id[edge.succ_job].key.line == edge.line
        assert edge.rule == "SOURCE_PNET" and edge.bridged_task_count is None
    assert all(book.final(job) == "ADMITTED" for job in census.by_id)


def test_hardness_duplicate_hard_wins_any_order(policy):
    census = census_for(policy, L1=("9", "AB"))
    source = [relation(hard="N"), relation(), relation(hard="N"), relation()]
    results = []
    for rows in [source, list(reversed(source))]:
        (edge,), notes, counts, book = instantiate(policy, census, rows)
        assert edge.hard and edge.raw_hard == "Y" and edge.raw_type == "FINISH <= START"
        assert len(notes) == 1 and notes[0].code == "EDGE_HARDNESS_DUPLICATE"
        assert notes[0].entity_key == census.job_index[1, "B"] and notes[0].scope == "JOB"
        assert counts["duplicates_merged"] == 3 and counts["hardness_duplicates"] == 1
        assert [r.ordinal for r in edge.evidence] == list(range(4))
        assert not book.unschedulable(edge.succ_job)
        results.append(content_sha256((edge, notes, counts)))
    assert results[0] == results[1]


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        ("FINISH <= START", "FS"),
        ("START <= START", "SS"),
        ("FINISH <= FINISH", "FF"),
        ("START <= FINISH", "SF"),
    ],
)
def test_signed_lag_and_null_distinction(policy, kind, expected):
    census = census_for(policy, L1=("9", "AB"))
    edges, notes, counts, _ = instantiate(
        policy, census, [relation(kind=kind, lag=n) for n in (None, -30, 15, 0)]
    )
    assert [e.lag_minutes for e in edges] == [-30, 0, 15] and {e.type for e in edges} == {expected}
    assert counts["duplicates_merged"] == 1 and not counts["hardness_duplicates"] and not notes


@pytest.mark.parametrize(
    ("row", "code"),
    [
        (relation(pred="B", hard=None, kind=None, lag="x"), "CYCLE_SELF_EDGE"),
        (relation(hard=None, kind=None, lag="x"), "EDGE_HARDNESS_UNKNOWN"),
        (relation(hard="y"), "EDGE_HARDNESS_UNKNOWN"),
        (relation(hard="Y", kind=None, lag="x"), "EDGE_TYPE_UNSUPPORTED"),
        (relation(kind="FINISH <= START "), "EDGE_TYPE_UNSUPPORTED"),
        (relation(lag="15"), "EDGE_LAG_INVALID"),
        (relation(lag=True), "EDGE_LAG_INVALID"),
        (relation(lag=2**31), "EDGE_LAG_INVALID"),
        (relation(lag=1.5), "EDGE_LAG_INVALID"),
    ],
)
def test_quarantine_order_exact_maps(policy, row, code):
    census = census_for(policy, L1=("9", "AB"))
    edges, notes, _, book = instantiate(policy, census, [row])
    assert not edges and not notes
    assert book.final(census.job_index[1, "A"]) == "ADMITTED"
    ident = census.job_index[1, "B"]
    assert book.final(ident) == "QUARANTINED"
    assert [r.split(":")[0] for r in book.reasons(ident)] == [code]
    assert (
        instantiate(policy, census, [{**row, "PRED_MINOR_MODEL": "10"}])[-1].final(ident) == "ADMITTED"
    )


@pytest.mark.parametrize(
    ("kind", "expected"), [("CONCURRENT", "REQUIRED_OVERLAP"), ("NON-CONCURRENT", "NO_OVERLAP")]
)
def test_live_concurrency_quarantines_both(policy, kind, expected):
    census = census_for(policy, L1=("9", "AB"))
    rows = [relation(kind=kind, hard=flag, lag=-3) for flag in "NY"]
    edges, notes, counts, book = instantiate(policy, census, rows, "live")
    assert (
        not edges and counts["hardness_duplicates"] == 1 and notes[0].code == "EDGE_HARDNESS_DUPLICATE"
    )
    for job in census.by_id:
        assert book.final(job) == "QUARANTINED"
        assert book.reasons(job)[0].startswith("CONCURRENCY_SEMANTICS_UNRESOLVED:")
    (edge,), _, stats, _ = instantiate(policy, census, rows)
    assert edge.hard and edge.lag_minutes == -3 and edge.concurrency_mode == expected
    assert stats["concurrency_edges"] == 1
    (advisory,), _, _, book = instantiate(policy, census, rows[:1], "LIVE")
    assert not advisory.hard and all(book.final(job) == "ADMITTED" for job in census.by_id)


def test_concurrency_policy_controls_both_partners(policy):
    census = census_for(policy, L1=("9", "AB"))
    rows = [relation(kind="CONCURRENT")]
    bad = override(policy, "edges.concurrent_mode", "UNSUPPORTED")
    edges, _, _, book = instantiate(bad, census, rows)
    assert not edges
    assert all(book.reasons(job)[0].startswith("CONCURRENCY_MODE_UNADMITTED:") for job in census.by_id)
    decided = override(policy, "edges.concurrent_mode", "SAME_START", "owner_decision")
    (edge,), _, _, _ = instantiate(decided, census, rows, "LIVE")
    assert edge.concurrency_mode == "SAME_START"


def test_mandatory_switch_also_governs_unknown_advisory_and_concurrency(policy):
    census = census_for(policy, L1=("9", "ABC"))
    rows = [relation(hard="N"), relation(succ="C", kind=None, hard="N")]
    (edge,), notes, counts, book = instantiate(policy, census, rows)
    assert not edge.hard and counts["advisory_edges"] == 1
    assert notes[0].code == "EDGE_TYPE_UNSUPPORTED_ADVISORY"
    assert book.final(census.job_index[1, "C"]) == "ADMITTED"
    policy = override(policy, "edges.advisory_mandatory", True)
    (edge,), notes, counts, book = instantiate(policy, census, rows)
    assert edge.hard and edge.raw_hard == "N" and not notes and counts["advisory_edges"] == 0
    assert book.final(census.job_index[1, "C"]) == "QUARANTINED"
    assert not instantiate(policy, census, [relation(kind="CONCURRENT", hard="N")], "LIVE")[0]


def test_shared_template_evidence_is_frozen_and_scoped_to_one_capture(policy):
    census = census_for(policy, L1=("9", "ABC"), L2=("9", "ABC"), L3=("10", "ABC"))
    rows = [relation(), relation(succ="C")]
    edges, _, _, _ = instantiate(policy, census, rows)
    assert len(edges) == 6
    assert len({id(edge.evidence) for edge in edges}) == 2
    assert all(len(edge.evidence) == 1 for edge in edges)
    replay, _, _, _ = instantiate(policy, census, rows)
    assert content_sha256(edges) == content_sha256(replay)
    assert all(a.evidence is not b.evidence for a, b in zip(edges, replay, strict=True))
