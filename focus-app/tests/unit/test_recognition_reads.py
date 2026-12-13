"""A63. Scoped projections from stored team awards. HTTP layout parity follows later."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from fractions import Fraction as F
from types import SimpleNamespace

import pytest

from focus import cli
from focus.analytics import progression, recognition_cli
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.contracts.evaluation import BadgeAward, RecognitionEvent, badge_base_key
from focus.ids import digest_id
from focus.runtime import build_services
from focus.web import recognition_api as api
from focus.web.envelope import ApiError
from focus.web.security import DEMO_PERSONAS, Scope

AT = datetime(2026, 11, 2, 3, tzinfo=UTC)  # Monday UTC, earning shift belongs to Sunday.
A, B = "PROD-A", "PROD-B"
ALL = DEMO_PERSONAS["manager"].scope
ONE = DEMO_PERSONAS["mechanic-a05"].scope
BOTH = Scope(False, frozenset((B, A)), None, "Both")
NONE = Scope(False, frozenset(), None, "AGGREGATES_ONLY")


@pytest.fixture
def svc(tmp_path, monkeypatch):
    cfg = load_settings(
        {"FOCUS_MODE": "fixture", "FOCUS_RUNTIME_DIR": str(tmp_path), "FOCUS_ROLE": "web"}
    )
    monkeypatch.setattr(recognition_cli, "load_settings", lambda: cfg)
    return build_services(cfg)


def event(svc, n, xp, *, team=A, day="2026-11-01", kind="completion_credited"):
    scope = svc.settings.scope_key
    uid = digest_id("UNIT", (team, n))
    key = f"{'gate' if kind == 'gate_recovery' else 'completion'}:{uid}"
    return RecognitionEvent(
        digest_id("REC", (scope, key + "#r1")),
        scope,
        key + "#r1",
        key,
        kind,
        team,
        digest_id("GOAL", team),
        F(xp),
        1,
        None,
        svc.policies.grading.policy_id,
        AT,
        (uid,),
        (digest_id("EVL", team),),
        {"production_day": day, "policy_status": "DEMONSTRATION", "shift_id": f"DEMO:{day}:S3"},
    )


def badge(e, prior=None):
    period = e.frozen_context["shift_id"]
    rev = prior.revision + 1 if prior else 1
    key = f"{badge_base_key('Recovery', e.team, period)}#r{rev}"
    return BadgeAward(
        digest_id("BDG", (e.scope_key, key)),
        e.scope_key,
        key,
        "Recovery",
        e.team,
        period,
        rev,
        rev == 2,
        prior.badge_award_id if prior else None,
        AT + timedelta(days=rev),
        e.evidence_refs,
        (e.recognition_event_id,),
    )


@pytest.fixture
def stream(svc, monkeypatch):
    """Inject the persisted snapshot boundary. The SQL and fixture writers have separate tests."""
    gate = event(svc, 1, F(42, 5), kind="gate_recovery")
    awards = [badge(gate)]
    events = [
        event(svc, 1, 60),
        gate,
        event(svc, 2, F(11408, 5), day="2026-10-25"),
        event(svc, 3, F(1, 3), team=B),
    ]
    events.extend(progression.badge_events(awards, events, svc.policies.grading))
    reads = []

    class Stored:
        def __init__(self, store, *, role):
            assert role in api.READ_ROLES

        def events(self, key, *, teams):
            reads.append(("events", key, teams))
            return tuple(r for r in events if teams is None or r.team in teams)

        def snapshot(self, key, *, teams):
            reads.append(("snapshot", key, teams))
            return SimpleNamespace(
                events=tuple(r for r in events if teams is None or r.team in teams),
                badges=tuple(r for r in awards if teams is None or r.team in teams),
                xp={t: v for t, v in ((A, F(2350)), (B, F(1, 3))) if teams is None or t in teams},
            )

    monkeypatch.setattr(api, "RecognitionStore", Stored)
    return events, awards, reads


def test_same_values_on_every_surface(svc, stream, capsys):
    events, awards, reads = stream
    recognition = api.get_recognition(svc, ONE, week="2026-W44")
    data = api.get_progression(svc, ONE, week="2026-W44")
    assert set(recognition) == {"events"} and set(data) == {"teams", "inflation"}
    assert len(recognition["events"]) == 3
    assert {row["type"] for row in recognition["events"]} == {
        "completion_credited",
        "gate_recovery",
        "badge_earned",
    }
    assert all(
        set(r) == {"type", "team", "units", "value", "created_at", "revision"}
        for r in recognition["events"]
    )
    assert sum(r["value"] for r in recognition["events"]) == F(342, 5)
    assert api.arena_recognition(svc, ONE, week="2026-W44") == {"recent_events": recognition["events"]}
    (team,) = data["teams"]
    assert set(team) == {"team", "xp", "level", "next_threshold", "badges"}
    assert (team["xp"], team["level"], team["next_threshold"]) == (2350, 3, 3000)
    (live,) = team["badges"]
    assert live["badge_award_id"] == awards[0].badge_award_id
    assert live["earning_event_ids"] == (events[1].recognition_event_id,)
    assert live["units"] == events[1].earning_unit_ids
    (alert,) = data["inflation"]["awards_per_team_week"]
    assert alert == {"team": A, "awards": 3, "threshold": 40, "week": "2026-W44", "code": None}
    assert (
        cli.main(["recognition", "--team", A, "--week", "2026-W44", "--scope", svc.settings.scope_key])
        == 0
    )
    result = strict_loads(capsys.readouterr().out)
    assert result["policy"] == api.recognition_policy(svc)
    assert result["policy"]["status"] == "DEMONSTRATION"
    assert result["into_level"] == {A: {"num": 350, "den": 1}}
    expected = {**recognition, **data}
    assert canonical_bytes({k: result[k] for k in expected}) == canonical_bytes(expected)
    assert reads == [
        (name, svc.settings.scope_key, (A,)) for name in ("events", "snapshot", "events", "snapshot")
    ]


def test_scope_filters_and_week_are_independent(svc, stream):
    _, _, reads = stream
    assert not api.get_recognition(svc, ONE, week="2026-W45")["events"]
    totals = api.get_progression(svc, BOTH, week="2026-W45")
    assert not totals["inflation"]["awards_per_team_week"]
    assert [r["xp"] for r in totals["teams"]] == [2350, F(1, 3)]
    assert reads[-1][-1] == (A, B)
    assert api.get_progression(svc, ALL) == api.get_progression(svc, BOTH)
    assert [t["team"] for t in api.get_progression(svc, BOTH, team=B)["teams"]] == [B]
    assert reads[-1][-1] == (B,)


def test_scope_before_fetch(svc, stream):
    _, _, reads = stream
    denied = replace(svc, settings=replace(svc.settings, role="gridiron"))
    for fn in (api.get_recognition, api.get_progression, api.arena_recognition, api.recognition_report):
        for who, scope, team in (
            (svc, NONE, None),
            (svc, ONE, B),
            (svc, ONE, "prod-a"),
            (denied, ALL, None),
        ):
            with pytest.raises(ApiError) as error:
                fn(who, scope, team=team)
            assert error.value.http_status == 403
    assert not reads


def test_malformed_filter_is_refused_before_read(svc, stream):
    _, _, reads = stream
    for week in ("", "2026-W4", "2025-W53", "2026-W00", "0000-W01", "2026-w44", "2026-W44\n", 44):
        with pytest.raises(ApiError, match="INVALID_PARAMETER"):
            api.get_recognition(svc, ALL, week=week)
    for team in (" ", "A" * 81, "A\n", "🚫" * 41, False):
        with pytest.raises(ApiError, match="INVALID_PARAMETER"):
            api.get_progression(svc, ALL, team=team)
    assert not reads


def test_reversed_badge_retains_revision_history(svc, stream):
    events, awards, _ = stream
    awards.append(badge(events[1], awards[-1]))
    events.extend(progression.badge_events(awards, events, svc.policies.grading))
    result = api.recognition_report(svc, ONE, week="2026-W44")
    assert not result["teams"][0]["badges"]
    assert result["teams"][0]["xp"] == 2350
    assert result["events"][0]["type"] == "correction_applied"
    assert [r["revoked"] for r in result["badge_history"]] == [False, True]
    assert result["inflation"]["awards_per_team_week"][0]["awards"] == 2
    awards.append(badge(events[1], awards[-1]))
    events.extend(progression.badge_events(awards, events, svc.policies.grading))
    (live,) = api.get_progression(svc, ONE)["teams"][0]["badges"]
    assert live["revision"] == 3


def test_policy_mismatch_does_not_rewrite_history(svc, stream):
    events, _, _ = stream
    events[0] = replace(events[0], policy_id=digest_id("POL", "old"))
    with pytest.raises(ApiError, match="POLICY_MISMATCH"):
        api.get_progression(svc, ONE)
    assert len(api.get_recognition(svc, ONE)["events"]) == 4


def test_inflation_warning(svc, stream):
    events, _, _ = stream
    events.extend(event(svc, n, 0) for n in range(4, 42))
    (alert,) = api.get_progression(svc, ONE, week="2026-W44")["inflation"]["awards_per_team_week"]
    assert (alert["awards"], alert["code"]) == (41, "INFLATION_ALERT")


def test_empty_fixture_and_cli_guards(svc, monkeypatch):
    assert api.get_recognition(svc, ONE) == {"events": []}
    assert api.get_progression(svc, ALL) == {"teams": [], "inflation": {"awards_per_team_week": []}}
    assert recognition_cli.recognition([])["status"] == "ok"
    assert recognition_cli.recognition(["--scope", "DEMO"])["code"] == "SCOPE_MISMATCH"
    assert recognition_cli.recognition(["--week", "2025-W53"])["status"] == "invalid"
    assert recognition_cli.recognition(["--team", " "])["status"] == "invalid"
    assert recognition_cli.recognition(["--person", "bad"])["code"] == "INVALID_ARGUMENTS"
    for role in ("gridiron", "installer", "signer", "source", "retention"):
        monkeypatch.setattr(
            recognition_cli, "load_settings", lambda role=role: replace(svc.settings, role=role)
        )
        assert recognition_cli.recognition([])["code"] == "ROLE_MISMATCH"


def test_nonempty_fixture_parity_and_exact_reversal(svc, capsys):
    """Store raw read projections directly so this unit test runs independently of evaluation."""
    scope = svc.settings.scope_key
    earned = event(svc, 1, F(1, 3))
    reversed_key = "correction:" + earned.dedupe_key
    reversal = replace(
        earned,
        recognition_event_id=digest_id("REC", (scope, reversed_key)),
        base_key=reversed_key,
        dedupe_key=reversed_key,
        event_type="correction_applied",
        value=-earned.value,
        supersedes=earned.recognition_event_id,
        created_at_utc=earned.created_at_utc + timedelta(days=1),
    )
    other = event(svc, 2, 1000, team=B)
    other_gate = event(svc, 2, F(4, 3), team=B, kind="gate_recovery")
    recovery = badge(other_gate)
    rows = [earned, reversal, other, other_gate]
    rows.extend(progression.badge_events([recovery], rows, svc.policies.grading))
    store = svc.repositories.plans.store
    key = "recognition:" + scope
    with store.transaction(key) as doc:
        doc["events"] = {r.recognition_event_id: strict_loads(canonical_bytes(r)) for r in rows}
        doc["badges"] = {recovery.badge_award_id: strict_loads(canonical_bytes(recovery))}
    before = store.get(key)
    a = api.recognition_report(svc, ONE, week="2026-W44")
    assert [row["value"] for row in a["events"]] == [-F(1, 3), F(1, 3)]
    assert a["teams"] == [{"team": A, "xp": F(0), "level": 1, "next_threshold": 1000, "badges": []}]
    assert a["badge_history"] == []
    assert canonical_bytes(other.earning_unit_ids[0]) not in canonical_bytes(a)
    assert cli.main(["recognition", "--week", "2026-W44"]) == 0
    command = strict_loads(capsys.readouterr().out)
    for role in ("web", "app", "evaluator"):
        reader = replace(svc, settings=replace(svc.settings, role=role))
        data = api.get_progression(reader, ALL, week="2026-W44")
        data.update(api.get_recognition(reader, ALL, week="2026-W44"))
        assert canonical_bytes(data) == canonical_bytes({k: command[k] for k in data})
        assert data["teams"][1]["xp"] == F(3004, 3)
        assert data["teams"][1]["badges"][0]["earning_event_ids"] == recovery.earning_event_ids
        assert data["teams"][1]["badges"][0]["units"] == other_gate.earning_unit_ids
    assert before == store.get(key)


def test_no_read_ever_revalues_a_completion(svc, stream, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Recomputed a recognition value while reading the stored stream")

    for name in ("recognition_value", "freeze_recognition", "behind_factor", "effective_gate_date"):
        monkeypatch.setattr(api.points, name, forbidden)
    monkeypatch.setattr(progression, "recognition_events", forbidden)
    monkeypatch.setattr(progression, "badge_awards", forbidden)
    assert api.get_recognition(svc, ONE)["events"]
    assert api.get_progression(svc, ONE)["teams"]
    assert recognition_cli.recognition(["--team", A])["status"] == "ok"
