"""A92, A93, A103 and A109 against the real synthetic week reader and scoped CLI."""

import hmac
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from focus import cli
from focus.codec import strict_loads
from focus.data.gridiron_inputs import InputError
from focus.gridiron.contracts import LeagueMode
from focus.gridiron.evidence import EvidenceReader, collect_week_evidence
from focus.gridiron.identity import call_sign, gridiron_id, identity_token, membership_receipt
from focus.gridiron.ratings import rate_week
from focus.gridiron.serializers import decode_rating, rating_payload
from tests.unit.test_gridiron_league import _KEY, data  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]


def weekly(example, n, *, adapter=None, mode=None, settings=None, roster=None):
    services, policy, _, source, setup = example
    reader = EvidenceReader(
        adapter or source,
        settings or services.settings,
        services.policies.grading,
        setup.franchises,
        setup.players,
        setup.enrollments,
        setup.roster if roster is None else roster,
    )
    league = replace(setup.league, mode=mode) if mode else setup.league
    return collect_week_evidence(
        reader, league, setup.season, setup.weeks[n - 1], policy, identity_key=_KEY
    )


def test_identity_token_and_no_personal_data(data):  # noqa: F811
    _, policy, spec, _, setup = data
    scope = setup.league.scope
    p = spec["people"][0]["person_id"]
    token = identity_token(_KEY, scope, p)
    assert token == hmac.digest(_KEY, f"{scope}|{p}".encode(), "sha256")
    assert token != identity_token(_KEY, scope + "A", p)
    assert len({call_sign(setup.league.id, i) for i in range(576)}) == 576
    with pytest.raises(ValueError, match="ALIAS_CAPACITY"):
        call_sign(setup.league.id, 576)
    with pytest.raises(ValueError):
        gridiron_id("GPL", "unsafe|key")
    assert membership_receipt("SNP", token, "A", "EFFECTIVE_ASSIGNMENT") != membership_receipt(
        "SNP", token, "B", "EFFECTIVE_ASSIGNMENT"
    )
    ev = weekly(data, 1)
    result = rate_week(ev, {}, policy)
    assert result.outcome == "FROZEN" and len(result.franchises) == 6
    payload = rating_payload(result)
    assert not any(
        q in payload for q in (b"PER-", b"DEMO-GR-", token.hex().encode(), _KEY, b"person_id")
    )
    assert decode_rating(payload) == result
    bad = replace(result, id=gridiron_id("GRR", "wrong-id"))
    with pytest.raises(ValueError, match="RECEIPT_MISMATCH"):
        decode_rating(rating_payload(bad))
    torque = next(f.id for f in setup.franchises if f.code == "TRQ")
    assert sum(p.franchise_id == torque and p.status == "READY" for p in result.players) == 10
    assert all(not check.failures for check in result.proofs)


def test_consent_filter_first(data):  # noqa: F811
    _, policy, spec, source, setup = data
    unapproved = {
        p["person_id"]
        for p in spec["people"]
        if not p["decisions"] or any(d["decision"] == "OPT_OUT" for d in p["decisions"])
    }
    excluded_tokens = {identity_token(_KEY, setup.league.scope, p) for p in unapproved}
    forbidden = {p.id for p in setup.players if p.token in excluded_tokens}
    assert len(forbidden) == 13

    class Guarded:
        def __getattr__(self, name):
            return getattr(source, name)

        def crew_rows(self, *args):
            for r in source.crew_rows(*args):
                if r.person_id in unapproved:
                    # There are deliberately no other attributes a caller could process.
                    yield SimpleNamespace(person_id=r.person_id)
                else:
                    yield r

    # Keep the old roster entry active as an independent defense-in-depth test.
    stale = tuple(
        replace(entry, through_week=None) if entry.player_id in forbidden else entry
        for entry in setup.roster
    )
    ev = weekly(data, 6, adapter=Guarded(), roster=stale)
    assert len(ev.persons) == 143
    result = rate_week(ev, {}, policy)
    assert len(result.players) == 143 and result.outcome == "FROZEN"
    assert not forbidden.intersection(p.player_id for p in result.players)
    raw = rating_payload(result)
    assert all(p.encode() not in raw for p in forbidden)
    unknown = [f for f in result.franchises if f.status == "UNKNOWN"]
    assert len(unknown) == 1 and unknown[0].reasons == ("SHIFTS_NOT_SCORED: 1 of 10",)


def test_live_team_reads_no_person_data(data):  # noqa: F811
    services, policy, _, source, _ = data

    class Limited:
        def __getattr__(self, name):
            assert name not in {"crew_rows", "team_authority"}
            return getattr(source, name)

    ev = weekly(
        data,
        1,
        adapter=Limited(),
        settings=replace(services.settings, mode="live"),
        mode=LeagueMode.LIVE_TEAM,
    )
    assert ev.persons is None and len(ev.feeds) == 4
    result = rate_week(ev, {}, policy)
    assert result.outcome == "FROZEN" and not result.players and not result.fits
    assert all(m.subject_id.startswith("GFR-") for m in result.measures)


def test_unreadable_feed_rejects_the_run(data):  # noqa: F811
    class Unreadable:
        def team_shifts(self, *_):
            raise InputError("FEED_UNREADABLE")

    ev = weekly(data, 3, adapter=Unreadable())
    result = rate_week(ev, {}, data[1])
    assert (result.outcome, result.reason, result.franchises) == ("REJECTED", "FEED_UNREADABLE", ())


def test_confirmed_empty_plan_only_and_no_fabricated_job(data):  # noqa: F811
    _, policy, _, _, setup = data
    ev = weekly(data, 4)
    torque = next(f for f in setup.franchises if f.code == "TRQ")
    empty = [m for m in ev.shifts if m.team == torque.focus_team]
    assert len(empty) == 10 and not any(j.team == torque.focus_team for j in ev.jobs)
    result = rate_week(ev, {}, policy)
    row = next(t for t in result.franchises if t.franchise_id == torque.id)
    assert (row.status, row.reasons) == ("NEUTRAL", ("NO_PLANNED_WORK",))
    fake = replace(
        ev, shifts=tuple(type(m)(m, goal_id="missing") if m is empty[0] else m for m in ev.shifts)
    )
    problem = next(t for t in rate_week(fake, {}, policy).franchises if t.franchise_id == torque.id)
    assert problem.status == "UNKNOWN" and "RECONCILIATION_FAILED:R2" in problem.reasons


def test_game_archive_is_team_only():
    path = ROOT / "evidence/24/game.json"
    rendered = path.read_bytes()
    weeks = strict_loads(rendered)["weeks"]
    assert len(weeks) == 9
    assert not any(tag in rendered for tag in (b"PER-", b"GPL-", b"person_id", b"token", _KEY))
    for w in weeks:
        assert len(w["teams"]) == 6 and len(w["feeds"]) == 4

    def team(index, code):
        return next(t for t in weeks[index]["teams"] if t["code"] == code)

    assert team(3, "TRQ")["overall"] == team(2, "TRQ")["overall"] == "84.6"
    assert team(5, "VLT")["overall"] is None
    assert team(6, "STL")["reasons"] == ["RECONCILIATION_FAILED:R1"]
    assert [team(i, "RIV")["overall"] for i in (7, 8)] == ["98.2", "98.3"]


def test_cli_fixture_replay(tmp_path, monkeypatch, capsys, data):  # noqa: F811
    cfg = replace(data[0].settings, runtime_dir=tmp_path)
    monkeypatch.setattr("focus.config.load_settings", lambda: cfg)
    monkeypatch.setattr(
        "focus.data.gridiron_inputs.FixtureInputs.from_directory", lambda *_a, **_kw: data[3]
    )
    args = ["gridiron-league", "--setup", str(ROOT / "fixtures/gridiron/demo_league.json")]
    for state in ("created", "unchanged"):
        assert cli.main(args) == 0
        output = strict_loads(capsys.readouterr().out)
        assert output["result"] == state and output["policy_status"] == "DEMONSTRATION"

    def state():
        return {str(f): sha256(f.read_bytes()).hexdigest() for f in tmp_path.rglob("*") if f.is_file()}

    before = state()
    command = ["gridiron-evidence", "--week", "2026-W36"]
    assert cli.main(command) == 2
    capsys.readouterr()
    assert cli.main(command + ["--dry-run"]) == 0
    result = strict_loads(capsys.readouterr().out)
    assert result["authority"] == "GAME_ONLY" and result["dry_run"]
    assert any(row["status"] == "NEUTRAL" for row in result["run"]["franchises"])
    assert state() == before
    for config in (
        replace(cfg, role="web", role_configured=True),
        replace(cfg, gridiron_enabled=False),
        replace(cfg, mode="live"),
    ):
        monkeypatch.setattr("focus.config.load_settings", lambda config=config: config)
        assert cli.main(args) == 2
        assert strict_loads(capsys.readouterr().out)["status"] == "invalid"
