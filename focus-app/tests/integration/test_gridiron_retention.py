"""P-05, P25-11, R12b-01. Gridiron retention at the same boundary as the pipeline."""

from dataclasses import replace
from datetime import timedelta

import pytest

from focus.cli import main
from focus.clock import FixedClock
from focus.codec import canonical_bytes, strict_loads
from focus.data.sql import SqlError
from focus.ids import digest_id
from focus.policy import _build_policy
from focus.retention import run
from tests.integration.test_pipeline_retention import _services

_PLAYER = ("PlayerPositionFit", "PlayerAttribute", "MeasureReceipt", "PlayerRating")
_REPLAY = "GRIDIRON_REPLAY"
_PERSON = "GRIDIRON_PLAYER_EVIDENCE"


def _seed(services):
    scope = services.settings.scope_key
    now = services.clock.now()
    slot = "gridiron:" + scope
    store = services.repositories.plans.store
    with store.transaction(slot) as doc:
        for table in (
            "League",
            "Season",
            "Week",
            "RatingRun",
            "Fixture",
            "GameResult",
            "Play",
            "BoxStat",
            "FranchiseRating",
            "LineupSlot",
            "Player",
            *_PLAYER,
        ):
            doc[table] = {}
        for key in ("closed", "open", "exact", "foreign", "live"):

            def created(days, *, boundary=key == "exact"):
                return (now - timedelta(days=days, microseconds=0 if boundary else 1)).isoformat()

            doc["League"][key] = {
                "scope": scope.lower() if key == "foreign" else scope,
                "mode": "LIVE_PERSONAL" if key == "live" else "FIXTURE",
            }
            doc["Season"][key] = {
                "league_id": key,
                "closed_at_utc": None if key == "open" else created(100),
            }
            doc["Week"][key] = {"season_id": key}
            doc["RatingRun"][key] = {"week_id": key, "created_at_utc": created(400)}
            doc["Fixture"][key] = {"season_id": key, "week_id": key}
            doc["GameResult"][key] = {
                "fixture_id": key,
                "created_at_utc": created(800),
                "seed": 10,
                "play_log_sha": "1" * 64,
                "box_score_sha": "2" * 64,
            }
            for table in ("Play", "BoxStat", "LineupSlot"):
                doc[table][key] = {"game_result_id": key}
            for table in ("FranchiseRating", *_PLAYER):
                doc[table][key] = {"rating_run_id": key}
            doc["MeasureReceipt"][key]["subject_kind"] = "PLAYER"
            doc["MeasureReceipt"]["team-" + key] = {"rating_run_id": key, "subject_kind": "FRANCHISE"}
            doc["Player"][key] = {"league_id": key}
    return slot


def test_precise_preview_apply_and_recovery(tmp_path):
    services = _services(tmp_path)
    store = services.repositories.plans.store
    slot = _seed(services)
    before = store.get(slot)
    now = services.clock.now()
    later = replace(services, clock=FixedClock(now + timedelta(days=1)))
    for kind, days, eligible in ((_REPLAY, 800, 1), (_PERSON, 400, 8)):
        (receipt,) = run(services, kind, key="preview").receipts
        assert not receipt.applied and receipt.deleted == 0 and receipt.eligible == eligible
        assert receipt.cutoff_utc == now - timedelta(days=days)
        assert receipt.details["gridiron_policy_id"] == "GPO-" + services.policies.gridiron.content_sha
        assert receipt.details["keep_days"] == days
        assert receipt.policy_id == services.policies.planning.policy_id
        assert run(later, kind, key="preview").receipts == (receipt,)
    preview = store.get(slot)
    assert all(preview[k] == v for k, v in before.items())
    assert len(preview["Audit"]) == len(preview["retention_receipts"]) == 2
    applied = run(services, apply=True, key="apply")
    assert len(applied.receipts) == 6 and applied.eligible == applied.deleted == 9
    replay, player = applied.receipts[-2:]
    assert replay.details["Play"] == 1 and all(player.details[k] == 2 for k in _PLAYER)
    assert applied == run(later, apply=True, key="apply")
    after = store.get(slot)
    assert {row["event_kind"] for row in after["Audit"].values()} == {
        "REPLAYS_PREVIEW",
        "REPLAYS_PURGED",
        "EVIDENCE_PREVIEW",
        "EVIDENCE_PURGED",
    }
    assert len(after["Audit"]) == len(after["retention_receipts"]) == 4
    assert {row["request_id"] for row in after["Audit"].values()} == set(after["retention_receipts"])
    assert all(row["scope_key"] == services.settings.scope_key for row in after["Audit"].values())
    for table, original in before.items():
        expired = {"closed"} if table == "Play" else {"closed", "open"} if table in _PLAYER else set()
        assert after[table] == {key: row for key, row in original.items() if key not in expired}
    assert run(services, apply=True, key="next").deleted == 0
    assert run(later, apply=True, key="next-day").deleted == 5


@pytest.mark.parametrize(("kind", "eligible"), ((_REPLAY, 1), (_PERSON, 8)))
def test_cli_preview_and_explicit_apply(kind, eligible, tmp_path, monkeypatch, capsys):
    services = _services(tmp_path)
    slot = _seed(services)
    scope = services.settings.scope_key
    monkeypatch.setattr("focus.retention.load_settings", lambda: services.settings)
    args = ["retention", "--kind", kind, "--scope"]
    assert main([*args, scope.lower(), "--apply"]) != 0
    assert strict_loads(capsys.readouterr().out)["code"] == "SCOPE_MISMATCH"
    assert "Audit" not in services.repositories.plans.store.get(slot)
    assert main([*args, scope]) == 0
    receipt = strict_loads(capsys.readouterr().out)["receipt"]
    assert receipt["eligible"] == eligible and receipt["deleted"] == 0
    assert main([*args, scope, "--apply"]) == 0
    applied = strict_loads(capsys.readouterr().out)["receipt"]
    assert applied["deleted"] == eligible and applied["id"] != receipt["id"]
    again = main([*args, scope, "--apply"])
    assert again == 0 and strict_loads(capsys.readouterr().out)["receipt"] == applied


def _revision(services, *, key=None, days=None):
    gridiron = services.policies.gridiron
    doc = strict_loads(canonical_bytes(gridiron.content_document))
    doc["revision"] += 1
    if key:
        doc["values"][key]["value"] = days
    revised = _build_policy(doc)
    return replace(services, policies=replace(services.policies, gridiron=revised))


def test_previous_receipts_survive_gridiron_policy_revision(tmp_path):
    services = _services(tmp_path)
    previous = run(services, apply=True, key="upgrade").receipts
    after = run(_revision(services), apply=True, key="upgrade").receipts
    assert previous[:4] == after[:4]
    for first, second in zip(previous[-2:], after[-2:], strict=True):
        assert first.id != second.id
        assert first.details["gridiron_policy_id"] != second.details["gridiron_policy_id"]
    planning = services.policies.planning
    assert previous[0].id == digest_id(
        "RET",
        (
            services.settings.scope_key,
            planning.policy_id,
            "PLAN_READ_MODEL",
            "PurgePlanReadModel",
            planning.int("retention.plan_read_model_keep_days"),
            planning.int("retention.plan_read_model_grace_minutes"),
            True,
            ("pipeline", "upgrade"),
        ),
    )


def test_reject_unsafe_requests_before_any_all_receipt(tmp_path):
    services = _services(tmp_path)
    for scope in ("", "*", "SCOPE ", "s" * 129):
        with pytest.raises(SqlError, match="RETENTION_SCOPE_REQUIRED"):
            run(replace(services, settings=replace(services.settings, scope_key=scope)), apply=True)
    for key, days in (
        ("gridiron.retention.replay_days", 89),
        ("gridiron.retention.player_evidence_days", 29),
    ):
        with pytest.raises(SqlError, match="GRIDIRON_RETENTION_TOO_SHORT"):
            run(_revision(services, key=key, days=days), apply=True)
    invalid = replace(services.policies.gridiron, content_sha="0" * 64)
    with pytest.raises(SqlError, match="INVALID_GRIDIRON_POLICY"):
        run(replace(services, policies=replace(services.policies, gridiron=invalid)), apply=True)
    assert not services.repositories.plans.store.path.exists()


def test_gridiron_corrupt_replay_fails_closed(tmp_path):
    services = _services(tmp_path)
    slot = _seed(services)
    store = services.repositories.plans.store
    (first,) = run(services, _PERSON, key="one").receipts
    with store.transaction(slot) as doc:
        doc["retention_receipts"][first.id]["details"]["PlayerRating"] = 0
    before = store.get(slot)
    with pytest.raises(SqlError, match="INVALID_RETENTION_RECEIPT"):
        run(services, _PERSON, key="one")
    assert store.get(slot) == before
