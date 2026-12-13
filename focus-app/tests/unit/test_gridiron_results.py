"""A107/A109. Rebuild typed weekly results from exact SQL projections and check every row."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from pathlib import Path

import pytest

from focus.codec import content_sha256, strict_loads
from focus.data.gridiron_results import SqlResults, _compare, _new_revision, _project, _recover, _Week
from focus.data.gridiron_setup import GridironVersionConflict
from focus.data.sql import SqlCatalog, SqlError, bulk_insert
from focus.gridiron.contracts import FeedCode, Participant
from focus.gridiron.evidence import feed_receipts, franchise_meta
from focus.gridiron.identity import gridiron_id
from focus.gridiron.ratings import algorithm_version, rate_week
from focus.gridiron.serializers import decode_rating, rating_payload
from tests.unit.test_gridiron_evidence import (
    COVERED,
    CUTOFF,
    LEAGUE,
    SCOPE,
    TEAM,
    WEEK,
    inputs,  # noqa: F401
)


@pytest.fixture(scope="module")
def week(inputs):  # noqa: F811
    return _Week(
        SCOPE,
        WEEK.id,
        WEEK.season_id,
        1,
        LEAGUE.id,
        "FIXTURE",
        inputs.context.policy.policy_id,
        "DEMONSTRATION",
        CUTOFF,
        "OPEN",
        2,
        None,
        False,
    )


def _assemble(example, revision=1, supersedes=None, issue=None):
    crew = tuple((u.unit_id, 2) for u in example.units)
    person = Participant(gridiron_id("GPL", LEAGUE.id, 1), TEAM.id, crew)
    excluded = Participant(
        gridiron_id("GPL", LEAGUE.id, 2), TEAM.id, (), ("TEAM_MEMBERSHIP_UNVERIFIED",)
    )
    feeds = feed_receipts(
        WEEK,
        example.shifts,
        example.jobs,
        example.goals,
        example.units,
        COVERED,
        example.defects,
        CUTOFF,
        revision=revision,
        personal={
            FeedCode.CREW_MEMBERSHIP: (crew, ()),
            FeedCode.TEAM_MEMBERSHIP: (((TEAM.id, person.player_id),), ()),
        },
    )
    evidence = replace(
        example,
        persons=(person, excluded),
        feeds=feeds,
        inputs_sha=content_sha256(sorted(f.source_digest_sha for f in feeds)),
        structural_reason=issue,
    )
    run = rate_week(
        evidence,
        {},
        evidence.context.policy,
        revision=revision,
        supersedes=supersedes,
        reason="LATE_CORRECTION" if supersedes else None,
    )
    return run, franchise_meta(evidence) if run.outcome == "FROZEN" else {}


def _batch(example, week, **kwargs):
    run, meta = _assemble(example, **kwargs)
    raw = rating_payload(run)
    rows = _project(
        run,
        week,
        algorithm_version(example.context.policy),
        CUTOFF + timedelta(microseconds=123456),
        meta,
        sha256(raw).hexdigest(),
    )
    return run, meta, rows


class _Formatter:
    """Exercise the real generated SQL types and the byte-bounded JSON writer only."""

    def execute(self, query, params=None):
        if query.startswith("SELECT @@TRANCOUNT"):
            self.row = (1, 1)
        else:
            assert query.startswith("INSERT INTO [gridiron].")
            self.row = (len(strict_loads(params[0])),)

    def fetchone(self):
        return self.row


@pytest.mark.parametrize("issue", [None, "FEED_UNREADABLE"])
def test_verified_roundtrip_and_catalog_types(inputs, week, issue):  # noqa: F811
    run, meta, rows = _batch(inputs, week, issue=issue)
    catalog = SqlCatalog(Path(__file__).resolve().parents[2])
    for name, records in rows.items():
        records.reverse()
        assert bulk_insert(_Formatter(), catalog, "gridiron." + name, records).rows == len(records)
    saved, bound = _recover(rows, decode_rating)
    assert bound == meta and rating_payload(saved) == rating_payload(run)
    if issue:
        assert saved.outcome == "REJECTED" and saved.reason == issue
        assert sum(map(len, rows.values())) == 7
        return
    assert saved.outcome == "FROZEN" and len(rows["MeasureReceipt"]) == 8
    assert {p.status for p in saved.players} == {"PROVISIONAL", "EXCLUDED"}
    assert saved.franchises[0].attributes[3].raw == Fraction(2, 3)
    assert rows["FranchiseAttribute"][4]["RawValueDisplay"] == Decimal("0.666667")
    assert not rows["PlayerPositionFit"]
    team_payload = rows["FranchiseRating"][0]["Payload"]
    assert b"GPL-" not in team_payload and strict_loads(team_payload)["authority"] == "GAME_ONLY"
    for r in rows["MeasureReceipt"]:
        body = strict_loads(r["ExactPayload"])
        assert body["official_employment_grade"] is False
        if r["SubjectKind"] == "FRANCHISE":
            assert b"GPL-" not in r["ExactPayload"]
        else:
            assert r["SubjectId"] in [p.player_id for p in saved.players if p.status != "EXCLUDED"]


def test_exact_verified_even_after_changes_to_display_and_receipt(inputs, week):  # noqa: F811
    run, _, rows = _batch(inputs, week)
    rows["FranchiseAttribute"][3]["RawValueDisplay"] = Decimal("0.666666")
    saved, _ = _recover(rows, decode_rating)
    assert saved == run
    with pytest.raises(SqlError, match="GRIDIRON_RATING_READBACK_FAILED"):
        _compare(rows, _batch(inputs, week)[2])
    rows["MeasureReceipt"] = [r for r in rows["MeasureReceipt"] if r["SubjectKind"] == "FRANCHISE"]
    rows["PlayerRating"] = []
    rows["PlayerAttribute"] = []
    with pytest.raises(SqlError, match="GRIDIRON_RATING_READBACK_FAILED"):
        _recover(rows, decode_rating)


def test_guard_exact_scope_and_week_revision_chain(inputs, week):  # noqa: F811
    repo = SqlResults(SCOPE, None, encode=rating_payload, decode=decode_rating)
    with pytest.raises(SqlError, match="SCOPE_MISMATCH"):
        repo.rating_run(SCOPE + " ", week.id, 1)
    run, meta, rows = _batch(inputs, week)
    with pytest.raises(SqlError, match="PLAYER_CARDS_DISABLED"):
        _project(run, replace(week, mode="LIVE_TEAM"), "test", CUTOFF, meta, content_sha256(run))
    with pytest.raises(SqlError, match="GRIDIRON_ILLEGAL_TRANSITION"):
        _new_revision(replace(week, state="UPCOMING"), run, 2, None)
    with pytest.raises(GridironVersionConflict):
        _new_revision(week, run, 1, None)
    head = replace(week, current=run.id, state="RATING_FROZEN", version=3)
    change, _ = _assemble(inputs, revision=2, supersedes=run.id)
    _new_revision(head, change, 3, rows["RatingRun"][0])
    for prior in (
        None,
        rows["RatingRun"][0] | {"Revision": 2},
        rows["RatingRun"][0] | {"Outcome": "REJECTED"},
    ):
        with pytest.raises(SqlError, match="GRIDIRON_REVISION_INVALID"):
            _new_revision(head, change, 3, prior)
    with pytest.raises(SqlError, match="GRIDIRON_SEASON_CLOSED"):
        _new_revision(replace(head, closed=True), change, 3, rows["RatingRun"][0])


def test_personal_reference_and_unbound_meta_never_persist(inputs, week):  # noqa: F811
    run, meta, _ = _batch(inputs, week)
    contaminated = replace(run.measures[0], refs=(run.players[0].player_id,))
    changed = replace(run, measures=(contaminated, *run.measures[1:]))
    with pytest.raises(SqlError, match="GRIDIRON_MEASURE_REF_INVALID"):
        _project(changed, week, "test", CUTOFF, meta, content_sha256(changed))
    policy, _, expected = meta[TEAM.id]
    with pytest.raises(SqlError, match="GRIDIRON_RATING_BINDING_MISMATCH"):
        _project(
            run,
            week,
            "test",
            CUTOFF,
            {TEAM.id: (policy, content_sha256(()), expected)},
            content_sha256(run),
        )


def test_retained_team_payload_binds_exact_measures_and_avoids_person_reads(inputs, week):  # noqa: F811
    run, _, rows = _batch(inputs, week)

    class TeamRead(SqlResults):
        def _select(self, cur, name, where, params):
            assert not name.startswith("Player")
            if name == "MeasureReceipt":
                assert "SubjectKind='FRANCHISE'" in where
                return [r for r in rows[name] if r["SubjectKind"] == "FRANCHISE"]
            return rows[name]

    repo = TeamRead(SCOPE, None, encode=rating_payload, decode=decode_rating)
    retained, _, _ = repo._read(None, week, 1, franchises_only=True)
    assert retained.franchises == run.franchises and retained.proofs == run.proofs
    assert len(retained.measures) == 5 and not retained.players and not retained.fits
    # Change one value in both exact payload and SQL digest column. Their new
    # agreement still cannot satisfy the independently persisted retained digest.
    from focus.codec import canonical_bytes

    m = next(r for r in rows["MeasureReceipt"] if r["SubjectKind"] == "FRANCHISE")
    body = strict_loads(m["ExactPayload"])
    m["SourceDigestSha"] = body["measure"]["source_digest_sha"] = "c" * 64
    m["ExactPayload"] = canonical_bytes(body)
    with pytest.raises(SqlError, match="GRIDIRON_RATING_READBACK_FAILED"):
        repo._read(None, week, 1, franchises_only=True)
