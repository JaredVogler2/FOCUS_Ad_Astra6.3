"""Check stored recognition against one signed synthetic pre-shift plan and a late void."""

import argparse
import json
import subprocess
import sys
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime
from fractions import Fraction
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.analytics.recognition_worker import reconcile
from focus.clock import FixedClock
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import load_settings
from focus.data.recognition_store import RecognitionStore
from focus.performance import history
from focus.performance.collection import collect_observations
from focus.performance.evaluation import evaluate_cut
from focus.performance.registry import load_registry
from focus.runtime import build_services
from focus.web.envelope import ApiError
from focus.web.recognition_api import arena_recognition, get_progression, get_recognition
from focus.web.security import Scope
from tests.integration.test_shift_evaluation import AT, LATER, _late_void

scoring = import_module("evidence.22.replay")
WEEK = "2026-W44"


def replay(path):
    root = path / "runtime"
    evaluation = scoring.evaluate(root)
    env = {"FOCUS_RUNTIME_DIR": str(root), "FOCUS_MODE": "fixture"}
    svc = build_services(load_settings({**env, "FOCUS_ROLE": "evaluator"}), clock=FixedClock(AT))
    web = replace(svc, settings=replace(svc.settings, role="web"))
    scope = svc.settings.scope_key
    plans = svc.repositories.plans
    store = RecognitionStore(plans.store, role=svc.settings.role)
    building = Scope(True, frozenset(), None, "ALL_TEAMS")
    team = Scope(False, frozenset({"PROD-A"}), None, "TEAM")

    def cli(*args, role="web"):
        command = (
            sys.executable,
            "-m",
            "focus.cli",
            "recognition",
            "--scope",
            scope,
            "--week",
            WEEK,
            *args,
        )
        return subprocess.run(
            command, check=True, capture_output=True, env={**env, "FOCUS_ROLE": role}
        ).stdout

    def report():
        data = cli()
        assert data == cli(role="app") == cli(role="evaluator")
        result = strict_loads(data)
        assert result["status"] == "ok" and result["policy"]["status"] == "DEMONSTRATION"
        for service in get_progression, get_recognition:
            for key, value in service(web, building, week=WEEK).items():
                assert canonical_bytes(result[key]) == canonical_bytes(value)
        arena = arena_recognition(web, building, week=WEEK)
        assert canonical_bytes(result["events"]) == canonical_bytes(arena["recent_events"])
        restricted = strict_loads(cli("--team", "PROD-A"))
        assert [r["team"] for r in restricted["teams"]] == ["PROD-A"]
        stream = store.snapshot(scope)
        return {
            "records": len(stream.events),
            "types": dict(Counter(e.event_type for e in stream.events)),
            "events_sha256": content_sha256(stream.events),
            "cli_report_sha256": content_sha256(result),
            "verified_xp": stream.xp,
            "teams": result["teams"],
            "inflation": result["inflation"],
        }

    try:
        get_recognition(web, team, team="PROD-B")
    except ApiError as exc:
        assert exc.code == "OUT_OF_SCOPE"
    else:
        raise AssertionError("Team received another team's history")

    goal_hash = content_sha256(load_registry(svc, AT).goals)
    head = plans.head(scope, "EXECUTABLE")
    saved = history.rows(svc)
    original = store.snapshot(scope)
    assert original.xp == {"PROD-A": 48, "PROD-B": Fraction(2, 5)}
    initial = evaluation["pipeline"]["recognition"]
    assert initial["events_appended"] == len(original.events) == 4
    before = report()
    assert reconcile(svc, AT)["events_appended"] == 0 and report() == before
    assert history.rows(svc) == saved

    updated = replace(svc, clock=FixedClock(LATER))
    collect_observations(updated, LATER, reader=_late_void(updated, path / "void"))
    changes, _ = evaluate_cut(updated, LATER)
    assert [s.evaluation.team for s in changes if s.appended] == ["PROD-A"]
    correction = reconcile(updated, LATER)
    assert correction["events_appended"] == 2
    corrected = store.snapshot(scope)
    assert corrected.xp == {"PROD-A": 0, "PROD-B": Fraction(2, 5)}
    by_key = {e.dedupe_key: e for e in corrected.events}
    assert all(by_key[e.dedupe_key] == e for e in original.events)
    reversals = [r for r in corrected.events if r.event_type == "correction_applied"]
    assert sorted(r.value for r in reversals) == [-48, 0]
    assert {r.supersedes for r in reversals} == {
        e.recognition_event_id
        for e in original.events
        if e.team == "PROD-A" and e.event_type != "excusal_decided"
    }
    after = report()
    assert reconcile(updated, LATER)["events_appended"] == 0 and report() == after
    month = reconcile(updated, datetime(2026, 11, 2, 15, tzinfo=UTC))
    assert "MONTH_NOT_CLOSED" in month["reasons"]
    assert report() == after and store.snapshot(scope) == corrected
    assert plans.head(scope, "EXECUTABLE") == head
    assert content_sha256(load_registry(updated, LATER).goals) == goal_hash
    return {
        "synthetic": True,
        "week": WEEK,
        "scope": scope,
        "aircraft": 6,
        "shift": evaluation["production_shift"],
        "plan_id": evaluation["original"]["plan_id"],
        "unchanged_goals_sha256": goal_hash,
        "pipeline": initial,
        "before": before,
        "late_void": correction,
        "after": after,
        "next_month": month,
        "repeat_events_appended": 0,
        "unchanged_plan": True,
        "matched_reads": ["web service", "Arena activity", "CLI as web, app and evaluator"],
        "cross_team_read": "OUT_OF_SCOPE",
    }


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as directory:
        receipt = replay(Path(directory))
    args.out.write_text(
        json.dumps(strict_loads(canonical_bytes(receipt)), indent=2, sort_keys=True) + "\n"
    )
    print("Verified scoped weekly recognition, exact corrections and idempotent monthly deferral.")
