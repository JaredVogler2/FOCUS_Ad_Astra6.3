"""A92/A101/A109. Card projections from an immutable synthetic season."""

from dataclasses import replace
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace

import pytest

from focus.codec import canonical_bytes
from focus.data import gridiron_card_reads as reads
from focus.data.sql import SqlError
from focus.web import gridiron_cards
from focus.web.api_gridiron import read_models
from focus.web.envelope import ApiError
from focus.web.security import DEMO_PERSONAS, RequestContext
from focus.web.serializers_gridiron import response


@pytest.fixture
def reader(gridiron_app):
    services = gridiron_app.extensions["focus"]
    reader = read_models(services)
    reader.services = services
    return reader


def _subject(reader, persona):
    if isinstance(persona, str):
        persona = DEMO_PERSONAS[persona]
    return RequestContext(persona, reader.settings, reader.services, "cards-test")


def _get(reader, operation, who="gr-lead", **params):
    ctx = _subject(reader, who)
    op = SimpleNamespace(name="get_gridiron_" + operation)
    card = gridiron_cards.serialize(ctx, op, params, reader)
    week = reader.week(params.get("week"))
    return response(ctx, reader, card, week)


def _team(reader, code="RIV"):
    return next(f.id for f in reader.franchises if f.code == code)


def _must_not_read(*args, **kwargs):
    raise AssertionError("An unauthorized projection was requested")


def test_receipts_match_card(reader):
    filters = {"week": 8, "franchise_id": _team(reader)}
    data = _get(reader, "team_card", **filters)["data"]
    receipt = _get(reader, "receipts", **filters)["data"]
    assert data["week"] == receipt["week"]
    assert len(data["attributes"]) == 8 and len(receipt["measures"]) == 5
    by_measure = {a["measure"]: a for a in data["attributes"]}
    for m in receipt["measures"]:
        attr = by_measure[m["measure"]]
        assert attr["code"] == m["attribute"] and attr["status"] == m["status"] == "READY"
        assert attr["sample"] == m["sample"] and m["unit"] == attr["sample_unit"]
        ratio = min(Decimal(1), Decimal(m["numerator"]) / Decimal(m["denominator"]))
        if m["attribute"] in ("BALL_SECURITY", "DISCIPLINE"):
            ratio = 1 - ratio
        rounded = ratio.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        assert str(rounded) == m["raw"] == attr["raw"]
        assert Decimal(attr["delta"]) == Decimal(attr["rating"]) - Decimal(attr["prior"])
        assert len(m["digest"]) == 64 and m["source_rows"] > 0
    assert all(len(f["digest"]) == 64 for f in receipt["feeds"])
    proof = receipt["reconciliation"]
    assert len(proof["sha"]) == 64
    assert proof["checks"] == [{"id": f"R{i}", "passed": True} for i in range(1, 7)]
    assert not any(s in canonical_bytes(receipt) for s in (b"GPL-", b"PER-", b'"expected":', b"EVL-"))


def test_rating_revision_binds_history_and_proof(reader):
    filters = {"week": 8, "franchise_id": _team(reader)}
    previous = _get(reader, "team_card", revision=1, **filters)["data"]
    current = _get(reader, "team_card", **filters)["data"]
    for n, team in enumerate((previous, current), 1):
        assert team["week"]["rating_revision"] == n
        assert team["revisions"][n - 1]["rating_run_id"] == reader.rating_runs(8)[n - 1].id
        assert team["receipts_ref"].endswith(f"?week=8&revision={n}")
        assert team["summary"]["overall"] == team["history"][-1]["overall"]
        assert len(team["lineup"]) == 24
    assert previous["summary"]["overall"] != current["summary"]["overall"]
    first = _get(reader, "receipts", revision=1, **filters)["data"]
    latest = _get(reader, "receipts", **filters)["data"]
    assert first["reconciliation"]["sha"] != latest["reconciliation"]["sha"]
    with pytest.raises(ApiError, match="RATING_REVISION_NOT_FOUND"):
        _get(reader, "receipts", revision=3, **filters)


def test_team_detail_scope(reader, monkeypatch):
    filters = {"week": 5, "franchise_id": _team(reader)}
    for who in ("gr-lead", "gr-player", "manager"):
        team = _get(reader, "team_card", who, **filters)["data"]
        assert team["attributes"] and team["receipts_ref"]
        links = [p for p in team["roster"] if p["player_id"]]
        assert len(links) == {"gr-lead": 24, "gr-player": 1, "manager": 0}[who]
    monkeypatch.setattr(reads, "_attributes", _must_not_read)
    monkeypatch.setattr(reads, "receipts", _must_not_read)
    outside = _get(reader, "team_card", "lead-prod-a", **filters)
    assert outside["data"]["summary"] == team["summary"]
    assert outside["data"]["attributes"] is outside["data"]["receipts_ref"] is None
    assert outside["reasons"][0]["code"] == "DETAIL_OUT_OF_SCOPE"
    denial = _get(reader, "receipts", "lead-prod-a", **filters)
    assert denial["status"] == "blocked"
    assert not {"measures", "feeds", "reconciliation"}.intersection(denial["data"])


def test_history_not_after_selected_week(reader):
    own = _get(reader, "me", "gr-player")["data"]
    assert own["enrollment"] == "OPT_IN"
    team = _get(reader, "team_card", franchise_id=own["franchise_id"], week=5)["data"]
    assert [r["week"] for r in team["history"]] == [1, 2, 3, 4, 5]
    for who in ("gr-player", "gr-lead"):
        card = _get(reader, "player_card", who, player_id=own["player_id"], week=5)["data"]
        assert [r["week"] for r in card["history"]] == [1, 2, 3, 4, 5]
        assert [r["position"] for r in card["fits"]] == sorted(reader.policy.positions_fit_weights)
        assert card["alias"] == own["alias"]
        assert not any(s in canonical_bytes(card) for s in (b"PER-", b"token", b"DEMO-GR-"))


def test_other_subject_cannot_probe_enrollment(reader, monkeypatch):
    pid = _get(reader, "me", "gr-player")["data"]["player_id"]
    monkeypatch.setattr(reader, "enrollment_for", _must_not_read)
    monkeypatch.setattr(reads, "history", _must_not_read)
    for target in (pid, "GPL-" + "0" * 64):
        for who in ("manager", "lead-prod-b", "ie"):
            with pytest.raises(ApiError, match="PLAYER_NOT_FOUND") as failure:
                _get(reader, "player_card", who, player_id=target, week=1)
            assert failure.value.http_status == 404


def test_opt_out_privacy(reader, monkeypatch):
    player = DEMO_PERSONAS["gr-player"]
    steel = replace(
        player, scope=replace(player.scope, person="DEMO-GR-STL-24", teams=frozenset({"DEMO-STL"}))
    )
    pid = next(e.player_id for e in reader.enrollments if e.decision == "OPT_OUT")
    # Week 5 freezes 48 hours after week 6 starts, after the opt-out is effective.
    assert _get(reader, "player_card", steel, player_id=pid, week=4)["status"] == "ready"
    assert _get(reader, "player_card", steel, player_id=pid, week=5)["status"] == "blocked"
    monkeypatch.setattr(reads, "history", _must_not_read)
    for operation, filters in (("me", {}), ("player_card", {"player_id": pid, "week": 6})):
        result = _get(reader, operation, steel, **filters)
        assert result["status"] == "blocked" and result["reasons"][0]["code"] == "NOT_ENROLLED"
        assert "alias" not in result["data"]
    for who in ("gr-player", "gr-lead"):
        with pytest.raises(ApiError, match="PLAYER_NOT_FOUND"):
            _get(reader, "player_card", who, player_id=pid, week=6)


def test_no_identity_or_private_read_in_live_team_mode(reader, monkeypatch):
    gate = reader.gate_context
    reader.gate_context = replace(
        gate,
        league=replace(gate.league, mode="LIVE_TEAM"),
        policy=replace(gate.policy, live_confirmed=True),
        settings=replace(gate.settings, mode="live"),
    )
    monkeypatch.setattr(reader, "synthetic_player", _must_not_read)
    monkeypatch.setattr(reads, "history", _must_not_read)
    for operation in ("me", "player_card"):
        result = _get(reader, operation, "gr-player")
        assert result["status"] == "blocked"
        assert result["reasons"][0]["code"] == "PLAYER_CARDS_DISABLED"


def test_no_individual_leaderboard(reader, monkeypatch):
    monkeypatch.setattr(reader, "synthetic_player", _must_not_read)
    result = _get(reader, "leaders")
    assert result["status"] == "blocked"
    assert result["reasons"][0]["code"] == "INDIVIDUAL_LEADERBOARD_DISABLED"
    assert "rows" not in result["data"]


def test_policy_availability_and_unknown_values(reader):
    catalog = _get(reader, "attributes")["data"]["attributes"]
    assert len(catalog) == 8
    assert {r["code"] for r in catalog if r["availability"] == "UNAVAILABLE"} == set(
        reader.policy.attributes_unavailable
    )
    assert sum(Decimal(r["weight"]) for r in catalog) == 1
    for unit in ("offense", "defense"):
        assert sum(Decimal(r["unit_weights"][unit]) for r in catalog) == 1
    team = _get(reader, "team_card", "manager", franchise_id=_team(reader, "VLT"), week=6)
    assert team["status"] == "unknown" and team["data"]["summary"]["status"] == "UNKNOWN"
    assert all(team["data"]["summary"][k] is None for k in ("overall", "offense", "defense"))
    assert team["reasons"][0]["next_action"]
    neutral = _get(reader, "team_card", "manager", franchise_id=_team(reader, "TRQ"), week=4)
    assert neutral["status"] == "ready" and neutral["data"]["summary"]["status"] == "NEUTRAL"
    assert neutral["reasons"][0]["code"] == "NO_PLANNED_WORK"


def test_receipt_proof_mismatch_rejected(reader, monkeypatch):
    original = reads._rows

    def mismatched(repo, table, columns, runs, **kwargs):
        rows = original(repo, table, columns, runs, **kwargs)
        if table == "FranchiseRating":
            rows[0]["ReconciliationSha"] = "a" * 64
        return rows

    monkeypatch.setattr(reads, "_rows", mismatched)
    with pytest.raises(SqlError, match="GRIDIRON_CARD_READBACK_FAILED"):
        _get(reader, "receipts", franchise_id=_team(reader), week=8)


def test_all_published_receipts_and_history_match_their_own_revision(reader):
    for week in reader.weeks:
        for run in reader.rating_runs(week):
            summaries = reads.team_ratings(reader, run.id)
            assert len(summaries) == reader.season.franchise_count
            for row in summaries:
                params = {
                    "franchise_id": row["franchise_id"],
                    "week": week.number,
                    "revision": run.revision,
                }
                card = _get(reader, "team_card", "manager", **params)["data"]
                receipts = _get(reader, "receipts", "manager", **params)["data"]
                assert card["week"] == receipts["week"]
                assert card["history"][-1]["week"] == week.number
                for key in ("status", "overall", "offense", "defense"):
                    assert row[key] == card["summary"][key] == card["history"][-1][key]
                for check in receipts["reconciliation"]["checks"]:
                    if not check["passed"]:
                        assert card["summary"]["status"] == "UNKNOWN"
                        assert "RECONCILIATION_FAILED:" + check["id"] in card["summary"]["reasons"]
