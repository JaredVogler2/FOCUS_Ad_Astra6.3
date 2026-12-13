"""Directional propagation, gap bytes and source field limits on dense networks."""

from random import Random

import pytest

from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.data import graph_rules
from focus.data.readiness import DispositionBook, sequence
from focus.data.source_store import ReadinessGap, _text
from focus.data.sql import SqlError
from focus.policy import load_policy_set
from tests.unit.test_propagation import _apply, _dense, _inventory, _report, _topology


@pytest.fixture(scope="module")
def inventory():
    return _inventory(load_policy_set(load_settings({})), 70)


def _seed(census, ids):
    book = DispositionBook(census)
    book.add(ids[1], "EXCLUDED", "SCOPE_EXCLUDED")
    book.add(ids[5], "BLOCKED", "PART_RELEASE_UNKNOWN")
    book.add(ids[8], "QUARANTINED", "CYCLE")
    for ident in (ids[2], ids[3], ids[5], ids[12]):
        book.flag_conditional(ident, "PART_CONDITIONAL")
    for ident in (ids[2], ids[5], ids[9]):
        book.flag_executable_only(ident, "PART_NOT_RECEIVED")
    return book


def test_complete_forward_fanout_preserves_exact_ordered_evidence(inventory, monkeypatch):
    census, ids = inventory
    rng = Random(40891)
    for _ in range(12):
        # Multi-parent joins, complete anchor in the middle of an otherwise
        # backwards link and a deliberately non-lexical order of numeric labels.
        edges = [(62, 0)]
        for target in range(1, len(ids)):
            edges.extend((p, target) for p in rng.sample(range(target), min(target, rng.randint(2, 5))))
        topo = _topology(ids, edges, [])
        expected = _dense(topo, _seed(census, ids))
        with monkeypatch.context() as m:
            m.setattr(graph_rules, "heapify", lambda _: pytest.fail("forward pass queued work"))
            actual = _apply(topo, _seed(census, ids))
        assert _report(actual) == _report(expected)
        assert canonical_bytes(sequence(actual.job_gaps())) == canonical_bytes(
            sequence(expected.job_gaps())
        )
        assert _report(_apply(topo, actual)) == _report(expected)


@pytest.mark.parametrize(
    ("arcs", "partners"),
    [
        ([(1, 33), (33, 32), (32, 20), (20, 50)], []),
        ([(5, 18), (18, 5), (18, 13), (13, 16)], []),
        ([(2, 60), (60, 60), (60, 67)], []),
        ([(2, 60), (60, 61), (30, 45)], [(61, 30)]),
    ],
)
def test_unordered_input_preserves_sparse_fixed_point(inventory, monkeypatch, arcs, partners):
    census, ids = inventory
    topology = _topology(ids, arcs, partners)
    original = graph_rules.heapify
    queue = []

    def track(items):
        queue.append(len(items))
        original(items)

    monkeypatch.setattr(graph_rules, "heapify", track)
    expected = _dense(topology, _seed(census, ids))
    actual = _apply(topology, _seed(census, ids))
    assert queue and _report(actual) == _report(expected)
    assert sequence(actual.job_gaps()) == sequence(expected.job_gaps())


def test_ascii_and_supplementary_character_limits():
    for detail in ("a" * 400, "𐀀" * 200, "a" * 398 + "𐀀", "漢" * 400):
        assert ReadinessGap("A" * 64, "JOB", "INFO", detail, entity_key="x" * 256).detail == detail
    for detail in ("a" * 401, "𐀀" * 201, "a" * 399 + "𐀀", "漢" * 401):
        with pytest.raises(SqlError, match="INVALID_LENGTH"):
            ReadinessGap("A", "JOB", "INFO", detail)
    with pytest.raises(SqlError, match="INVALID_LENGTH"):
        ReadinessGap("A" * 65, "JOB", "INFO", "x")
    with pytest.raises(SqlError, match="UNVERIFIED_CODEPAGE"):
        ReadinessGap("漢", "JOB", "INFO", "x")
    with pytest.raises(UnicodeEncodeError):
        _text("\ud800", 1, unicode=True)
    for invalid in (None, True, " ", "a\x00b"):
        with pytest.raises(SqlError, match="INVALID_TEXT"):
            _text(invalid, 1, unicode=True)
