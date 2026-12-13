"""A29, A30 and A231. Compare material evidence at a fixed pre-shift instant."""

from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

from focus.codec import content_sha256
from focus.contracts.runs import EvidenceRef, SourceDataset
from focus.data.datasets import REGISTRY, CaptureResult, FixtureDatasetReader
from focus.data.parts import (
    PartEvent,
    apply_events,
    attach_part_releases,
    build_parts,
    release_floor,
    root_chain,
    root_index,
)
from focus.data.readiness import DispositionBook
from focus.data.scope import ScopeConfig, build_census
from focus.ids import digest_id
from focus.policy import PolicyError, load_policy
from focus.timebase import to_minute

ROOT = Path(__file__).resolve().parents[2]
CUT = datetime.fromisoformat("2026-10-26T10:00:00Z")
SITE = "America/New_York"
RUN = digest_id("RUN", ("DEMO", "material-a30"))
DS = {k: digest_id("DS", (RUN, k)) for k in ("etracs_active", "part_events")}
RECEIPT = "2026-10-25T15:00:00Z"
REOPEN = "2026-10-25T20:00:00Z"
ECD = "2026-10-27"
CHILD = "DEMO-1305-CHILD5"
PARENT = "DEMO-1305-ROOT5"


@pytest.fixture(scope="module")
def policy():
    return load_policy(ROOT, "rebuild-v1")


def _job(line, soi, parent=None, status="AVAILABLE"):
    return {
        "LINE_NUMBER": line,
        "SHOP_ORDER_IDENTIFIER": soi,
        "SHOP_ORDER_STATUS": status,
        "TEAM": "PROD-A",
        "PARENT_SOI": parent,
    }


@pytest.fixture(scope="module")
def census(policy):
    rows = tuple(
        _job(line, soi, parent, status)
        for line in (1305, 1306)
        for soi, parent, status in (
            (CHILD, PARENT, "AVAILABLE"),
            (PARENT, None, "AVAILABLE"),
            ("OTHER", None, "AVAILABLE"),
            ("DONE", PARENT, "COMPLETE"),
        )
    )
    return build_census(
        CaptureResult("master_task_list", "ROWS", rows), ScopeConfig("DEMO", "787"), policy
    )


def _active(record=50501, used_on=CHILD, line=1305, ecd=ECD, **changes):
    return {"RECORD_ID": record, "LINE_NUMBER": line, "ETRAC_ECD": ecd, "USED_ON": used_on, **changes}


def _event(
    kind, at, record=50501, *, key=None, revision="1", void=False, observed="2026-10-26T09:00:00Z"
):
    return {
        "PART_EVENT_KEY": key or kind,
        "SOURCE_REVISION": revision,
        "RECORD_ID": record,
        "IS_VOIDED": void,
        "EVENT": kind,
        "EFFECTIVE_AT_UTC": at,
        "OBSERVED_AT_UTC": observed,
        "EVIDENCE_REF": "receiving-demo",
    }


def _build(census, policy, rows=None, events=(), *, cut=CUT):
    rows = [_active()] if rows is None else rows
    hashes = {"etracs_active": content_sha256(rows), "part_events": content_sha256(events)}

    def evidence(dataset, ordinal, revision=None):
        return EvidenceRef(
            DS[dataset], ordinal, revision, "0" * 64, "1" * 64, hashes[dataset], None, SITE, RUN
        )

    return build_parts(rows, events, census, policy, SITE, cut, DS, RUN, evidence=evidence)


def _attach(parts, census):
    book = DispositionBook(census)
    links = attach_part_releases(parts, census, book)
    # Exercise the persisted issue contract, including its bounded ASCII reason codes.
    tuple(book.job_gaps())
    return book, links


def test_part_child_to_root_scope_and_line_isolation(census, policy):
    parts = _build(census, policy)
    (shortage,) = parts.shortages
    (release,) = parts.releases
    child, root = (census.job_index[1305, n] for n in (CHILD, PARENT))
    assert shortage.scope_keys == release.scope_keys == (child, root)
    assert shortage.root_job == root and shortage.used_on_job == child
    assert release.native_key == "R:PART:50501"
    assert release.id == shortage.release_id == digest_id("REL", ("PART", 1305, 50501))
    assert release.evidence == (shortage.evidence,)
    assert release.label == "Part 50501 for 1305/" + CHILD
    book, links = _attach(parts, census)
    assert [(x.milestone_id, x.job_id, x.evidence) for x in links] == [
        (release.id, j, release.evidence) for j in (child, root)
    ]
    assert {j for j in book if book.executable_only_any(j)} == {child, root}
    assert all(book.conditional_any(j) and not book.unschedulable(j) for j in (child, root))
    cyclic = replace(census, parent_of={**census.parent_of, root: child})
    parts = _build(cyclic, policy)
    assert parts.shortages[0].root_job is None
    assert "ROOT_CHAIN_CYCLE" in parts.shortages[0].reasons
    assert parts.releases[0].scope_keys == (child, root)
    assert len(_attach(parts, cyclic)[1]) == 2


def test_complete_anchors_removed_from_scope(census, policy):
    parts = _build(census, policy, [_active(used_on="DONE")])
    assert parts.releases[0].scope_keys == (census.job_index[1305, PARENT],)
    assert len(_attach(parts, census)[1]) == 1


def test_root_index_linear_long_chain_and_shared_cycle():
    chain = {str(n): str(n + 1) for n in range(25000)}
    chain.update({"25000": None, "cycle": "repeat", "repeat": "cycle", "into": "repeat", "extra": "1"})
    assert root_chain("into", chain) == (["into", "repeat", "cycle"], True)
    assert root_chain("25000", chain) == (["25000"], False)
    result = root_index(chain)
    assert result.keys() == chain.keys()
    assert result["0"] == result["extra"] == "25000"
    assert {key for key, v in result.items() if v is None} == {"cycle", "repeat", "into"}


def test_multiple_shortages_latest_binds_unknown_blocks(census, policy):
    rows = [_active(), _active(50503)]
    events = [_event("ETA", "2026-10-29T13:30:00Z", 50503)]
    parts = _build(census, policy, rows, events)
    book, links = _attach(parts, census)
    assert len(links) == 4 and len(set(links)) == 4
    assert max(release_floor(m, "FORECAST")[0] for m in parts.releases) == to_minute(
        datetime.fromisoformat("2026-10-29T13:30:00Z")
    )
    assert not any(book.unschedulable(j) for j in book)
    parts = _build(census, policy, [*rows, _active(50504, ecd=None)], events)
    book, links = _attach(parts, census)
    assert len(links) == 6
    for job in parts.shortages[0].scope_keys:
        assert book.final(job) == "BLOCKED"
        assert book.reasons(job, "BLOCKED")[0].startswith("PART_RELEASE_UNKNOWN:")


@pytest.mark.parametrize("used", [None, "", "  ", "\t", CHILD + " ", CHILD.lower()])
def test_blank_and_unmatched_used_on(census, policy, used):
    parts = _build(census, policy, [_active(50502, used, 1306, None)])
    (s,) = parts.shortages
    assert s.status == "UNRESOLVED_USED_ON" and s.used_on == used
    assert s.release_id is None and not parts.releases
    code = "UNRESOLVED_USED_ON:" if not (used or "").strip() else "USED_ON_NOT_IN_CENSUS:"
    assert any(reason.startswith(code) for reason in s.reasons)
    assert set(parts.line_unresolved) == {1306}
    assert [d.code for d in parts.diagnostics] == ["MATERIAL_SCOPE_UNRESOLVED"]
    book, links = _attach(parts, census)
    assert not links
    for ident, job in census.by_id.items():
        affected = job.key.line == 1306 and ident not in census.verified_complete
        assert book.executable_only_any(ident) == affected == book.conditional_any(ident)
        assert not book.unschedulable(ident)


def test_unresolved_used_on_1306_variant(policy):
    reader = FixtureDatasetReader()
    folder = ROOT / "fixtures/inputs/manufacturing_demo"
    master = reader.capture(REGISTRY["master_task_list"], folder, CUT)
    census = build_census(master, ScopeConfig("DEMO", "787"), policy)
    base = reader.capture(REGISTRY["etracs_active"], folder, CUT).rows
    assert not _build(census, policy, base).line_unresolved
    parts = _build(census, policy, [*base, _active(50502, "", 1306, None)])
    book, _ = _attach(parts, census)
    assert len(parts.shortages) == 2 and len(parts.releases) == 1
    assert sum("MATERIAL_SCOPE_UNRESOLVED" in book.reasons(j, "executable_only") for j in book) == 4


@pytest.mark.parametrize(
    "ecd,events,status,precision,expected,why",
    [
        (ECD, [], "CONDITIONAL", "DATE", "2026-10-28T04:00Z", "DATE_ONLY_ECD_FLOOR"),
        (
            "2026-10-20",
            [],
            "CONDITIONAL",
            "DATE",
            "2026-10-21T04:00Z",
            "DATE_ONLY_ECD_FLOOR PAST_ECD_NOT_RECEIPT",
        ),
        ("2026-10-31", [], "CONDITIONAL", "DATE", "2026-11-01T04:00Z", "DATE_ONLY_ECD_FLOOR"),
        ("2026-11-01", [], "CONDITIONAL", "DATE", "2026-11-02T05:00Z", "DATE_ONLY_ECD_FLOOR"),
        (
            ECD,
            [_event("ETA", "2026-10-27T14:15:20-04:00")],
            "CONDITIONAL",
            "TIMESTAMP",
            "2026-10-27T18:16Z",
            "TIMED_ETA",
        ),
        (
            ECD,
            [_event("RECEIVED", "2026-10-25T15:00:30Z")],
            "CONFIRMED",
            "TIMESTAMP",
            "2026-10-25T15:01Z",
            "",
        ),
        (
            None,
            [_event("DELETED", "2026-10-25T12:00:00Z")],
            "CONFIRMED",
            "TIMESTAMP",
            "2026-10-25T12:00Z",
            "SHORTAGE_DELETED",
        ),
        (
            None,
            [_event("RECEIVED", "2026-10-27T16:00:00Z")],
            "CONFIRMED",
            "TIMESTAMP",
            "2026-10-27T16:00Z",
            "",
        ),
        (
            ECD,
            [_event("RECEIVED", RECEIPT), _event("REOPENED", REOPEN)],
            "REVOKED",
            "DATE",
            "2026-10-28T04:00Z",
            "REOPENED DATE_ONLY_ECD_FLOOR",
        ),
        (
            ECD,
            [
                _event("RECEIVED", RECEIPT),
                _event("ETA", "2026-10-26T08:00:00Z"),
                _event("REOPENED", "2026-10-26T09:07:30Z"),
            ],
            "REVOKED",
            "TIMESTAMP",
            "2026-10-26T09:08Z",
            "REOPENED TIMED_ETA",
        ),
        (
            None,
            [_event("RECEIVED", RECEIPT), _event("REOPENED", REOPEN)],
            "UNKNOWN",
            "NONE",
            None,
            "REOPENED UNKNOWN_ECD",
        ),
        (None, [], "UNKNOWN", "NONE", None, "UNKNOWN_ECD"),
        (
            ECD,
            [_event("RECEIVED", "2026-10-27T18:15:00Z", observed="2026-10-27T18:20:00Z")],
            "CONDITIONAL",
            "DATE",
            "2026-10-28T04:00Z",
            "DATE_ONLY_ECD_FLOOR",
        ),
    ],
)
def test_part_floor_vectors(census, policy, ecd, events, status, precision, expected, why):
    parts = _build(census, policy, [_active(ecd=ecd)], events[::-1])
    (m,) = parts.releases
    (s,) = parts.shortages
    assert m.status == status and m.precision == precision
    assert m.forecast_at == (datetime.fromisoformat(expected) if expected else None)
    assert m.ready_at == (m.forecast_at if status == "CONFIRMED" else None)
    assert m.reasons == s.reasons == tuple(why.split())
    assert (
        s.status
        == {
            "CONFIRMED": "RECEIVED",
            "CONDITIONAL": "LINKED",
            "REVOKED": "REOPENED",
            "UNKNOWN": "UNKNOWN_ECD",
        }[status]
    )
    assert len(m.evidence) == 1 + sum(
        datetime.fromisoformat(e["OBSERVED_AT_UTC"]) <= CUT for e in events
    )


@pytest.mark.parametrize(
    "kind,ecd,executive,forecast",
    [
        ("RECEIVED", ECD, "CONFIRMED", "CONFIRMED"),
        ("ETA", ECD, "PART_NOT_RECEIVED", "TIMED_ETA"),
        (None, ECD, "PART_NOT_RECEIVED", "DATE_ONLY_ECD_FLOOR"),
        ("REOPENED", ECD, "SHORTAGE_REOPENED", "REOPENED"),
        ("REOPENED", None, "PART_RELEASE_UNKNOWN", "PART_RELEASE_UNKNOWN"),
        (None, None, "PART_RELEASE_UNKNOWN", "PART_RELEASE_UNKNOWN"),
    ],
)
def test_release_floor_by_purpose(census, policy, kind, ecd, executive, forecast):
    events = [_event(kind, REOPEN)] if kind else []
    if kind == "REOPENED":
        events.append(_event("RECEIVED", RECEIPT))
    (m,) = _build(census, policy, [_active(ecd=ecd)], events).releases
    for purpose in ("EXECUTABLE", "FORECAST", "SCENARIO"):
        floor, conditional, reason = release_floor(m, purpose)
        assert reason.partition(":")[0] == (executive if purpose == "EXECUTABLE" else forecast)
        assert conditional == (purpose != "EXECUTABLE" and m.status in ("REVOKED", "CONDITIONAL"))
        if m.status == "CONFIRMED" or conditional:
            assert floor == to_minute(m.forecast_at)
        else:
            assert floor is None
    with pytest.raises(ValueError, match="INVALID_PURPOSE"):
        release_floor(m, "EXECTUABLE")


def test_past_ecd_is_never_receipt(census, policy):
    (m,) = _build(census, policy, [_active(ecd="2026-10-20")]).releases
    assert m.status == "CONDITIONAL" and "PAST_ECD_NOT_RECEIPT" in m.reasons
    assert release_floor(m, "EXECUTABLE")[2].startswith("PART_NOT_RECEIVED:")
    threshold = datetime.fromisoformat("2026-10-28T04:00Z")
    assert "PAST_ECD_NOT_RECEIPT" in _build(census, policy, cut=threshold).releases[0].reasons


def test_receipt_then_reopen_reblocks(census, policy):
    events = [_event("RECEIVED", RECEIPT)]
    received = _build(census, policy, events=events)
    book, links = _attach(received, census)
    assert len(links) == 2
    assert not any(book.executable_only_any(j) or book.conditional_any(j) for j in book)
    reopen = _event("REOPENED", "2026-10-26T08:15:02Z")
    events.append(reopen)
    revoked = _build(census, policy, [_active(ecd="2026-10-14")], events)
    (m,) = revoked.releases
    assert m.status == "REVOKED"
    minute = to_minute(datetime.fromisoformat("2026-10-26T08:16Z"))
    assert release_floor(m, "EXECUTABLE")[:2] == (None, False)
    assert release_floor(m, "FORECAST")[:2] == (minute, True)
    book, _ = _attach(revoked, census)
    for job in m.scope_keys:
        assert book.conditional_any(job) and not book.unschedulable(job)
        assert [reason.partition(":")[0] for reason in book.reasons(job, "executable_only")] == [
            "SHORTAGE_REOPENED",
            "PART_NOT_RECEIVED",
        ]
    events.append(_event("RECEIVED", "2026-10-26T10:00:00Z", key="resupply"))
    (replacement,) = _build(census, policy, events=events).releases
    assert replacement.status == "CONFIRMED" and replacement.ready_at == CUT
    assert replacement.reopened_at is None and not replacement.reasons


def test_latest_visible_revision_and_void_prevent_stale_receipt(census, policy):
    old = _event("RECEIVED", RECEIPT, revision="2")
    current = _event("RECEIVED", REOPEN, revision="10", observed="2026-10-26T10:00:00Z")
    future = _event("RECEIVED", RECEIPT, revision="11", observed="2026-10-26T10:00:01Z")
    text = _event("RECEIVED", RECEIPT, revision="B")
    (m,) = _build(census, policy, events=[future, current, old, text]).releases
    assert m.ready_at == datetime.fromisoformat(REOPEN)
    assert len(m.evidence) == 2
    assert m.evidence[-1].ordinal == 1 and m.evidence[-1].revision == "10"
    (withdrawn,) = _build(census, policy, events=[old, future, {**current, "IS_VOIDED": True}]).releases
    assert withdrawn.status == "CONDITIONAL" and len(withdrawn.evidence) == 1
    with pytest.raises(ValueError, match="REVISION_CONTENT_CONFLICT"):
        _build(census, policy, events=[current, {**current, "IS_VOIDED": True}])


def test_invalid_latest_observation_cannot_confirm_work(census, policy):
    receipt = _event("RECEIVED", RECEIPT)
    for bad in [
        {**_event("REOPENED", REOPEN), "IS_VOIDED": "0"},
        _event("REOPENED", "invalid"),
    ]:
        parts = _build(census, policy, events=[receipt, bad])
        (m,) = parts.releases
        assert m.status == "UNKNOWN" and "SOURCE_ROW_INVALID" in m.reasons
        assert m.ready_at is None and len(m.evidence) == 3
        assert release_floor(m, "FORECAST")[0] is None
    parts = _build(census, policy, [_active(ecd="2026-13-01")])
    assert len(parts.shortages) == 1 and parts.shortages[0].ecd is None
    assert parts.shortages[0].reasons == ("SOURCE_ROW_INVALID", "UNKNOWN_ECD")


def test_outside_line_and_unknown_event_diagnostics(census, policy):
    parts = _build(
        census,
        policy,
        [_active(), _active(50503, line=1900)],
        [_event("RECEIVED", RECEIPT, record=809), _event("REOPENED", REOPEN), _event("SHIP", RECEIPT)],
    )
    assert [s.record_id for s in parts.shortages] == [50501]
    assert parts.releases[0].status == "CONDITIONAL"
    assert {d.code for d in parts.diagnostics} == {
        "SCOPE_LINE_NOT_IN_CENSUS",
        "PART_EVENT_RECORD_UNKNOWN",
        "PART_EVENT_UNKNOWN",
        "PART_REOPEN_WITHOUT_RECEIPT",
    }
    assert all(d.effect == "INFO" for d in parts.diagnostics)


def test_invalid_text_never_truncates_to_a_known_key(census, policy):
    row = _active(used_on=CHILD.ljust(50) + "x", ITEM_NUMBER=8, TEAM="X" * 51, REASON_CODE="x" * 11)
    parts = _build(census, policy, [row])
    (shortage,) = parts.shortages
    assert shortage.status == "UNRESOLVED_USED_ON"
    assert shortage.reasons.count("SOURCE_ROW_INVALID") == 1
    assert shortage.used_on is None and shortage.item_number is None
    assert shortage.source_team is None and shortage.source_reason_code is None
    assert not parts.releases and set(parts.line_unresolved) == {1305}
    assert shortage.evidence.content_sha == content_sha256([row])


def test_source_receipts_preserve_hashes_and_event_revision(census, policy):
    active = [_active()]
    events = [_event("RECEIVED", RECEIPT)]
    receipts = {
        key: SourceDataset(
            DS[key],
            RUN,
            key,
            "demo." + key,
            True,
            "ROWS",
            1,
            "0" * 64,
            "1" * 64,
            content_sha256(rows),
            CUT,
            SITE,
            None,
        )
        for key, rows in (("etracs_active", active), ("part_events", events))
    }
    parts = build_parts(active, events, census, policy, SITE, CUT, receipts, RUN)
    assert parts == _build(census, policy, active, events)


def test_simultaneous_events_are_applied_by_kind_then_key():
    receipt = PartEvent("late", "1", 44, "RECEIVED", CUT, CUT, None)
    revocation = replace(receipt, key="first", kind="REOPENED")
    first = apply_events([receipt, revocation])
    assert first == apply_events([revocation, receipt])
    assert first.reopened_at == CUT and first.received_at is None
    with pytest.raises(ValueError, match="MIXED_PART_RECORDS"):
        apply_events([receipt, replace(receipt, record_id=45)])


def test_unsupported_floors_are_rejected(census, policy):
    for key, value in [
        ("parts.date_only_floor", "START"),
        ("parts.timestamp_floor", "FLOOR"),
        ("parts.executable_requires_confirmed_receipt", False),
        ("parts.unresolved_used_on", "IGNORE"),
    ]:
        changed = {**policy.values, key: replace(policy.raw(key), value=value)}
        with pytest.raises(PolicyError, match="POLICY_VALUE_FORBIDDEN"):
            _build(census, replace(policy, values=changed))


def test_ambiguous_id_and_foreign_evidence_fail_closed(census, policy):
    with pytest.raises(ValueError, match="DUPLICATE_SHORTAGE_RECORD"):
        _build(census, policy, [_active(), _active(used_on=PARENT)])
    with pytest.raises(ValueError, match="SOURCE_EVIDENCE_REQUIRED"):
        build_parts([_active()], [], census, policy, SITE, CUT, DS, RUN)
    previous = _build(census, policy).shortages[0].evidence
    with pytest.raises(ValueError, match="SOURCE_EVIDENCE_MISMATCH"):
        build_parts(
            [_active()],
            [],
            census,
            policy,
            SITE,
            CUT,
            DS,
            RUN,
            evidence=lambda *args: replace(previous, ordinal=1),
        )
