"""Read the accepted data twice. A single matching count cannot prove fleet coverage."""

from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest

from focus.data.history_store import History
from focus.policy import load_policy
from focus.simulation.benchmark_delivery import checked_count, review
from tests.integration.test_delivery_commitments import DAY, NEXT, _publish, _recorder
from tests.sql.test_plan_store import scenario  # noqa: F401


def record(fixture, before, after):
    recorder = _recorder(fixture)
    policy = load_policy(Path(__file__).resolve().parents[2], "rebuild-v1")
    first = _publish(fixture, "first", before)
    recorder.record_accepted_plan(first, before)
    db = recorder.history.store
    earlier = review(db, recorder.scope, policy, (first,))
    second = _publish(fixture, "next", after)
    recorder.record_accepted_plan(second, after)
    args = (db, recorder.scope, policy, (first, second))
    legs = review(*args)
    assert legs[0] == earlier[0]
    assert checked_count(legs, second, len(after)) == len(legs[1]["decisions"])
    return args, legs


def test_enter_exit_unknown_and_new_commitment(scenario):  # noqa: F811
    args, legs = record(
        scenario, {1: DAY, 2: DAY, 3: None, 4: None}, {1: None, 3: NEXT, 5: DAY, 6: None}
    )
    now = legs[1]
    assert now["exits"] == [2]  # Previously uncommitted 4 has no commitment to retire.
    assert now["unknown"] == [1, 6]
    assert now["decisions"] == [
        [1, "UNKNOWN", 1],
        [2, "COHORT_EXIT", 1],
        [3, "ESTABLISHED", 0],
        [5, "ESTABLISHED", 0],
        [6, "UNKNOWN", 0],
    ]
    for update in (
        {"active": [1, 1, 5, 6]},
        {"unknown": [1]},
        {"exits": [4]},
        {"plan_id": legs[0]["plan_id"]},
        {"decisions": now["decisions"][:-1]},
    ):
        with pytest.raises(ValueError, match="DELIVERY_HISTORY_MISMATCH"):
            checked_count([legs[0], now | update], args[-1][-1], 4)
    for column, value in ((0, 4), (1, "UNKNOWN"), (2, 0)):
        altered = deepcopy(legs)
        altered[1]["decisions"][1][column] = value
        with pytest.raises(ValueError, match="DELIVERY_HISTORY_MISMATCH"):
            checked_count(altered, args[-1][-1], 4)


@pytest.mark.parametrize("kind", ["receipt", "event", "state", "line", "projection", "version"])
def test_reject_turnover_corruption(scenario, monkeypatch, kind):  # noqa: F811
    args, _ = record(scenario, {1201: DAY, 1251: DAY}, {1201: NEXT, 1250: DAY})
    if kind == "receipt":
        read_receipt = History.delivery_receipt

        def altered(self, *args, **kw):
            rc = read_receipt(self, *args, **kw)
            return {**rc, "detail": rc["detail"][::-1]}

        monkeypatch.setattr(History, "delivery_receipt", altered)
    elif kind == "state":
        monkeypatch.setattr(History, "delivery_states", lambda *a, **k: {})
    else:
        read = History.delivery_observations

        def altered_rows(self, *args, **kw):
            rows = read(self, *args, **kw)
            change = {
                "line": {"line": 1300},
                "version": {"expected_version": 5},
                "projection": {"raw_projection": None},
                "event": {"events": ()},
            }[kind]
            return [replace(rows[0], **change), *rows[1:]]

        monkeypatch.setattr(History, "delivery_observations", altered_rows)
    with pytest.raises(ValueError, match="DELIVERY_HISTORY_MISMATCH"):
        review(*args)
