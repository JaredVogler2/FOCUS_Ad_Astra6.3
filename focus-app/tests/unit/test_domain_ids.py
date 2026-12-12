"""Stage 02 identity tests for A04 and the in-memory portion of A90."""

import re
from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime
from pathlib import Path

import pytest

from focus import codec, ids
from focus.ids import (
    FOCUS_PREFIXES,
    GRIDIRON_PREFIXES,
    PREFIXES,
    IdCollisionError,
    JobKey,
    NativeKeyAltered,
    PersonKey,
    PhaseKey,
    PoolKey,
    RevisionConflict,
    TransportIndex,
    UnknownIdPrefix,
    digest_id,
    require_id,
)

ROOT = Path(__file__).resolve().parents[2]
JOB = JobKey("DEMO", "787", 1301, "DEMO-ORDER01", None, None, None, None)
RUN = "RUN-fa725266704b8e24cf00eb8a5098d28965cb8ebcacda5abe6ad398d8d7a5cbb3"
DAY = date(2026, 3, 7)


def test_same_soi_two_lines_two_keys():
    jobs = (JOB, replace(JOB, line=1302))
    assert jobs[0] != jobs[1]
    assert jobs[0].transport_id != jobs[1].transport_id
    assert codec.decode_canonical(codec.canonical_bytes(jobs), tuple[JobKey, ...]) == jobs
    assert (
        codec.content_sha256(JOB) == "b8fd1900a107fa429a253b3a3268624b7a8cc7ec7cb6576adceb5b1b43badd4a"
    )
    assert JOB.id == "JOB-b899b39174a508c509760d366bd89ae520fe964a1a40825d1328546927fd3872"


def test_revision_omission_is_preserved():
    keys = (
        JOB,
        replace(JOB, revision=""),
        replace(JOB, revision="01"),
        replace(JOB, revision="1"),
        replace(JOB, operation=""),
        replace(JOB, effective_from=DAY),
        replace(JOB, effective_to=DAY),
        replace(JOB, native_id=JOB.native_id + " "),
        replace(JOB, native_id=JOB.native_id.lower()),
    )
    assert len(set(keys)) == len({k.id for k in keys}) == len(keys)
    decoded = codec.decode_canonical(codec.canonical_bytes(keys), tuple[JobKey, ...])
    assert decoded == keys
    assert decoded[0].revision is None
    assert decoded[1].revision == ""


def test_digest_ids_are_deterministic():
    # P02-06. Bars within source fields must not become tuple separators.
    assert digest_id("RUN", ("DEMO|787", "k1")) == RUN
    assert digest_id("RUN", ("DEMO|787", "k1")) == digest_id("RUN", ("DEMO|787", "k1"))
    assert digest_id("RUN", ("DEMO", "787|k1")) != RUN
    assert digest_id("CND", {"x": "é", "y": 2}) == digest_id("CND", {"y": 2, "x": "é"})
    assert digest_id("CND", ("é",)) != digest_id("CND", ("e\u0301",))


def test_phase_identity_is_the_full_job_kind_and_zero_based_ordinal():
    phase = PhaseKey(JOB, "WORK", 0)
    assert phase.id == "PHS-cd199858acb292a56ee5732ef2f88106d3abae7d04d22232f316d8afc5cdeb6c"
    assert phase.id == digest_id("PHS", (JOB.identity_tuple(), "WORK", 0))
    assert phase.id == digest_id("PHS", (JOB, "WORK", 0))
    assert phase.id != replace(phase, ordinal=1).id
    assert phase.id != replace(phase, job=replace(JOB, revision="B")).id
    assert phase.id != replace(phase, kind="RELEASE").id


def test_person_authority_precedes_exact_native_id():
    native = "000123"
    person = PersonKey(native, "BEMS")
    assert person.id == digest_id("PER", ("BEMS", native))
    assert person.id != replace(person, namespace="fixture-demo").id
    assert person.id != replace(person, namespace="virtual:MHE").id
    assert person.id != replace(person, native_id="123").id
    assert native not in repr(person)


def test_pool_uses_local_start_date_and_source_run():
    key = PoolKey("DEMO", "TEAM-A", DAY, 3, RUN)
    assert key.id == digest_id("POOL", key)
    assert key.id == digest_id("POOL", ("DEMO", "TEAM-A", DAY, 3, RUN))
    assert key.id != replace(key, shift_number=2).id
    assert key.id != replace(key, source_run_id=digest_id("RUN", ("DEMO|787", "k2"))).id


def test_transport_index_reversible_canonical_and_immutable():
    keys = (
        JOB,
        PhaseKey(JOB, "IP_QA", 0),
        PersonKey("000123", "BEMS"),
        PoolKey("DEMO", "QA", DAY, 1, RUN),
    )
    index = TransportIndex.build((*keys, JOB))
    assert len(index) == len(keys)
    encoded = codec.canonical_bytes(index)
    assert encoded == codec.canonical_bytes(TransportIndex.build(reversed(keys)))
    decoded = codec.decode_canonical(encoded, TransportIndex)
    for key in keys:
        assert decoded.id_for(key) == key.transport_id
        assert decoded.key_for(key.transport_id) == key
    with pytest.raises(FrozenInstanceError):
        index.keys = ()
    with pytest.raises(KeyError):
        index.id_for(replace(JOB, revision="unknown"))
    with pytest.raises(KeyError):
        TransportIndex().key_for(JOB.id)


def test_transport_index_detects_collision(monkeypatch):
    monkeypatch.setattr(ids, "content_sha256", lambda _: "0" * 64)
    with pytest.raises(IdCollisionError) as failure:
        TransportIndex.build((JOB, replace(JOB, line=1302)))
    assert failure.value.code == "IDENTITY_COLLISION"


def test_registered_prefixes_match_schema_and_gridiron():
    guide = (ROOT / "docs/sql/00_SCHEMA_GUIDE.md").read_text(encoding="utf-8")
    section = guide.split("## 4. Id prefixes", 1)[1].split("## 5.", 1)[0]
    proposals = (ROOT / "schema/tables/13_focus_analytics.yaml").read_text(encoding="utf-8")
    assert "ProposalId varchar(80) NOT NULL | ADP-" in proposals
    assert FOCUS_PREFIXES == set(re.findall(r"`([A-Z]{2,5})`", section)) | {"ADP"}
    gridiron = (ROOT / "schema/tables/14_gridiron.yaml").read_text(encoding="utf-8")
    assert GRIDIRON_PREFIXES == set(re.findall(r"(G[A-Z]{2})-<", gridiron))
    assert FOCUS_PREFIXES.isdisjoint(GRIDIRON_PREFIXES)
    for prefix in PREFIXES:
        identifier = digest_id(prefix, ("demo",))
        assert len(identifier) <= 80
        assert re.fullmatch("[A-Z]{2,5}-[a-f0-9]{64}", identifier)
        assert require_id(identifier, prefix) == identifier


@pytest.mark.parametrize("prefix", ["", "run", "DEV", "INCA", "TEST", "RUN-", "RUN\n"])
def test_unknown_prefixes_rejected(prefix):
    with pytest.raises(UnknownIdPrefix) as failure:
        digest_id(prefix, ())
    assert failure.value.code == "UNKNOWN_ID_PREFIX"


@pytest.mark.parametrize(
    "identifier", [RUN.upper(), RUN + "\n", RUN[:-1], JOB.id, "DEMO:2026-03-07:S3"]
)
def test_malformed_and_mismatched_ids_rejected(identifier):
    with pytest.raises(NativeKeyAltered):
        require_id(identifier, "RUN")


@pytest.mark.parametrize(
    "invalid",
    [
        lambda: replace(JOB, native_id=123),
        lambda: replace(JOB, revision=123),
        lambda: replace(JOB, line=True),
        lambda: replace(JOB, effective_from=datetime(2026, 1, 1)),
        lambda: PersonKey("A", "virtual:"),
        lambda: PhaseKey(JOB, "PLANNED", 0),
        lambda: PhaseKey(JOB, "WORK", -1),
        lambda: PhaseKey(JOB, "WORK", False),
        lambda: PoolKey("DEMO", "QA", DAY, 0, RUN),
        lambda: PoolKey("DEMO", "QA", DAY, True, RUN),
        lambda: PoolKey("DEMO", "QA", DAY, 1, JOB.id),
    ],
)
def test_native_keys_are_validated_without_coercion(invalid):
    with pytest.raises(NativeKeyAltered) as failure:
        invalid()
    assert failure.value.code == "NATIVE_KEY_ALTERED"


def test_reversed_effectivity_is_a_revision_conflict():
    with pytest.raises(RevisionConflict) as failure:
        replace(JOB, effective_from=DAY, effective_to=date(2026, 3, 6))
    assert failure.value.code == "REVISION_CONFLICT"
