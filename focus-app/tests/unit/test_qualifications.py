"""A14 and A244–249. Requirement semantics and provenance before pool admission."""

import pytest

from focus.codec import canonical_bytes, decode_canonical
from focus.data.datasets import CaptureResult
from focus.data.qualifications import (
    CensusState,
    JobRequirement,
    QualificationsStep,
    RequirementGroup,
    bundle_id,
    bundle_with_count,
    census_code,
    cert_id,
    inspector_groups,
)
from focus.data.snapshot_builder import admit, build_snapshot
from focus.data.workforce import WorkforceStep
from focus.eligibility import Eligibility, HoldingIndex
from focus.ids import digest_id
from focus.timebase import to_minute
from tests.unit.test_holdings import cert
from tests.unit.test_workforce import CUT, _assignment, _context


def _job(soi, **extra):
    return {
        "LINE_NUMBER": 21,
        "SHOP_ORDER_IDENTIFIER": soi,
        "SHOP_ORDER_STATUS": "PLANNED",
        "TEAM": "MECH",
        **extra,
    }


def _req(code, soi="job", **extra):
    return {
        "LINE_NUMBER": 21,
        "SOI_ID": soi,
        "REQ_CERT": "Y",
        "CERT_CODE": code,
        "SNAPSHOT_TS": "2026-10-26T06:00:00",
        **extra,
    }


def _alt(code, group="G1", approval="approved", soi="job"):
    return {
        "LINE_NUMBER": 21,
        "SOI_ID": soi,
        "CERT_CODE": code,
        "GROUP_ID": group,
        "APPROVAL_REF": approval,
    }


def _none(soi="job", evidence="receipt"):
    return {"LINE_NUMBER": 21, "SOI_ID": soi, "STATUS": "AFFIRMATIVELY_NONE", "EVIDENCE_REF": evidence}


def _admit(*, jobs=None, positive=(), alternatives=(), affirmative=(), **datasets):
    supplied = {
        "master_task_list": jobs or [_job("job")],
        "soi_cert_requirements": positive,
        "requirement_alternatives": alternatives,
        "requirement_census": affirmative,
        **datasets,
    }
    captures = {
        name: rows
        if isinstance(rows, CaptureResult)
        else CaptureResult(name, "ROWS" if rows else "CERTIFIED_EMPTY", tuple(rows))
        for name, rows in supplied.items()
    }
    ctx = _context(captures)
    result = admit(ctx, steps=(WorkforceStep(), QualificationsStep()))
    facts = result.sections["qualifications"]
    return result, facts, {r.soi: r for r in facts.requirements.values()}


def test_a244_true_substitution_and_unapproved_rows():
    result, facts, by_soi = _admit(
        positive=[_req("A"), _req("B", REQ_CERT=None), _req("B")],
        alternatives=[_alt("B"), _alt("B2"), _alt("B2"), _alt("C", approval=None)],
        affirmative=[_none()],
    )
    job = by_soi["job"]
    assert job.state is CensusState.REQUIRED and job.has_affirmative_census
    assert job.bundle.groups == (("B", "B2"), ("A",))
    assert job.text == "(B OR B2) AND (A)"
    assert job.positive_rows_kept == 3 and job.distinct_positive_codes == 2
    assert job.approved_groups == job.unapproved_alternative_rows == 1
    assert facts.required_codes() == {job.job: {"B", "B2", "A"}}
    assert [n.code for n in facts.notes] == ["ALTERNATIVE_UNAPPROVED"]
    assert job.groups[0] == RequirementGroup(("B", "B2"), "APPROVED_ALTERNATIVE", "G1", "approved")
    assert job.groups[1] == RequirementGroup(("A",), "POSITIVE_CODE")
    assert job.bundle.role == "MECHANIC" and not job.bundle.count
    assert job.bundle.evidence[0].source_clock == CUT
    assert job.bundle.evidence[0].dataset_id == digest_id(
        "DS", (result.ctx.run.id, "soi_cert_requirements")
    )
    assert [ref.ordinal for ref in job.bundle.evidence] == [0, 1, 2, 0, 1, 2, 0]
    assert result.book.final(job.job) == "ADMITTED"
    assert decode_canonical(canonical_bytes(job), JobRequirement) == job


def test_a244_additive_groups_alternatives_only_and_case_sensitive_approval():
    _, facts, by_soi = _admit(
        jobs=[_job("job"), _job("alt")],
        positive=[_req("C"), _req("A")],
        alternatives=[
            _alt("B", "a"),
            _alt("X", "A"),
            _alt("Y", "A"),
            _alt("D", "invalid", approval=""),
            _alt("ALT", soi="alt"),
        ],
    )
    assert by_soi["job"].text == "(X OR Y) AND (B) AND (C) AND (A)"
    assert by_soi["alt"].text == "(ALT)" and by_soi["alt"].state is CensusState.REQUIRED
    assert {c.code for c in facts.catalog} == {"QA", "A", "B", "C", "X", "Y", "ALT"}


def test_bundle_identity_includes_origin_group_id_and_approval():
    _, facts, by_soi = _admit(
        jobs=[_job(k) for k in ("job", "alt", "dup", "other", "another")],
        positive=[_req("QA")],
        alternatives=[
            _alt("QA", soi="alt"),
            _alt("QA", soi="dup"),
            _alt("QA", "G2", soi="other"),
            _alt("QA", approval="other-ref", soi="another"),
        ],
    )
    qa = facts.inspector
    assert qa.role == "INSPECTOR" and qa.count == 1 and qa.census == "required"
    assert all(req.text == "(QA)" for req in by_soi.values())
    ids = {r.bundle_id for r in by_soi.values()}
    assert len(ids) == 4 and by_soi["alt"].bundle_id == by_soi["dup"].bundle_id
    assert bundle_id("QA_POLICY", inspector_groups(qa)) not in ids
    assert by_soi["job"].bundle_id == bundle_id("JOB_REQUIREMENT", by_soi["job"].groups)


def test_multiple_approval_references_are_retained_in_evidence():
    _, _, jobs = _admit(alternatives=[_alt("A", approval="first"), _alt("B", approval="second")])
    assert jobs["job"].groups[0].approval_ref == '["first","second"]'
    _, _, jobs = _admit(alternatives=[_alt("A", approval="1" * 256), _alt("B", approval="2" * 256)])
    assert jobs["job"].groups[0].approval_ref.startswith("SHA256-")
    assert [r.ordinal for r in jobs["job"].bundle.evidence] == [0, 1]


@pytest.mark.parametrize(
    "options,problem",
    [((), "EMPTY_GROUP"), ((" ",), "BLANK_CERT_CODE"), (("A", "A"), "DUPLICATE_ALTERNATIVE")],
)
def test_rejects_invalid_groups_before_use(options, problem):
    with pytest.raises(ValueError, match=problem):
        RequirementGroup(options, "APPROVED_ALTERNATIVE", "G1", "ok")


def test_a14_unknown_requirements_blocked_never_cleared():
    result, facts, by_soi = _admit(
        jobs=[_job("root"), _job("nc", PARENT_SOI="root", IS_REWORK=True), _job("none"), _job("bad")],
        positive=[_req("B", "root")],
        affirmative=[_none("none"), _none("bad", None)],
        rework_classification=[
            {"LINE_NUMBER": 21, "CHILD_SOI": "nc", "ROOT_SOI": "root", "REWORK_CLASS": "NC"}
        ],
    )
    assert by_soi["nc"].rework_class == "NC"
    assert by_soi["root"].text == "(B)"
    for key in ("nc", "bad"):
        req = by_soi[key]
        assert req.state is CensusState.UNKNOWN and req.bundle is req.text is req.bundle_id is None
        assert result.book.final(req.job) == "BLOCKED"
        assert result.book.reasons(req.job)[0].startswith("REQUIREMENTS_UNKNOWN:")
    assert result.gaps_summary["REQUIREMENTS_UNKNOWN"] == 2
    assert [n.code for n in facts.notes] == ["CENSUS_EVIDENCE_MISSING"]
    empty = by_soi["none"]
    assert empty.state is CensusState.AFFIRMATIVELY_NONE and empty.text == ""
    assert empty.bundle.groups == () and empty.bundle_id == bundle_id("AFFIRMATIVELY_NONE", ())
    assert bundle_with_count(empty.bundle, 2).count == 2
    assert bundle_with_count(None, 1) is None
    with pytest.raises(ValueError, match="CREW_DEMAND_UNAVAILABLE"):
        bundle_with_count(empty.bundle, 0)


def test_census_code_mapping_and_review_queue():
    _, _, jobs = _admit(
        jobs=[
            _job("job"),
            _job("none"),
            _job("unknown"),
            _job("done", SHOP_ORDER_STATUS="COMPLETE", ACT_COMP="2026-10-25T06:00:00"),
        ],
        positive=[_req("A"), _req("A", "done")],
        affirmative=[_none("none")],
    )
    assert [(s.value, census_code(s)) for s in CensusState] == [
        ("required", "REQUIRED"),
        ("affirmatively_none", "AFFIRMATIVELY_NONE"),
        ("unknown", "UNKNOWN"),
    ]
    assert {s for s, r in jobs.items() if r.state is not CensusState.REQUIRED} == {"none", "unknown"}
    assert jobs["done"].text == "(A)"


def test_exact_native_job_codes_and_req_cert_filters():
    _, facts, jobs = _admit(
        positive=[
            _req("A ", CRITICAL_PROCESS_NAME="P", CERT_TYPE="TYPE"),
            _req("a", CRITICAL_PROCESS_NAME="P"),
            _req("A", REQ_CERT=None),
            _req("not-this", "JOB"),
            _req("not-that", "job "),
            _req("wrong-line", LINE_NUMBER=22),
            *[_req("ignored", REQ_CERT=x) for x in ("N", "n", "y", " ", "")],
        ],
        cert_course_map=[
            {"CERT_CODE": "A ", "CRITICAL_PROCESS_NAME": "COURSE"},
            {"CERT_CODE": "COURSE_ONLY", "CRITICAL_PROCESS_NAME": "P"},
        ],
    )
    job = jobs["job"]
    assert job.text == "(A ) AND (a) AND (A)" and job.positive_rows_dropped == 5
    assert [(n.code, n.occurrences) for n in facts.notes] == [("REQ_CERT_NOT_Y", 5)]
    catalog = {e.code: e for e in facts.catalog}
    assert len({cert_id(v) for v in ("A ", "A", "a")}) == 3
    assert catalog["A "].critical_process_names == ("COURSE", "P")
    assert catalog["A "].in_course_map and catalog["A "].cert_type == "TYPE"
    assert catalog["A "].in_requirements and not catalog["COURSE_ONLY"].in_requirements
    assert catalog["QA"].in_qa_policy


def test_a248_long_code_unholdable():
    code = "A" * 25
    _, facts, jobs = _admit(positive=[_req(code)])
    assert not next(c for c in facts.catalog if c.code == code).is_holdable
    assert [(n.code, n.entity_key) for n in facts.notes] == [("CERT_CODE_TOO_LONG_TO_HOLD", code)]
    assert jobs["job"].state is CensusState.REQUIRED
    assert jobs["job"].bundle.groups == ((code,),)


def _matrix(**update):
    return {
        "BEMS_ID": 555,
        "JOB_SOI": "job",
        "LINE_NUMBER": 21,
        "ELIGIBLE": "ELIGIBLE",
        "SUBSTITUTION": "SUBST",
        "PCT_CERTS_HELD": "100.0",
        "MECHANIC": "PRIVATE",
        **update,
    }


def test_a14_matrix_labels_grant_nothing():
    rows = [_matrix() for _ in range(9)]
    rows.extend([_matrix(BEMS_ID=77), _matrix(JOB_SOI="job "), _matrix(ELIGIBLE="INELIGIBLE")])
    result, facts, jobs = _admit(
        person_team_map=[_assignment("555")],
        positive=[_req("A ")],
        mechanic_certs=[cert(BEMS_ID="555")],
        cert_eligibility_matrix=rows,
    )
    person = result.sections["workforce"].by_native["fixture-demo", "555"]
    eligibility = Eligibility(
        result.ctx.run.id,
        result.ctx.policy.content_sha,
        HoldingIndex(facts.holdings),
        facts.requirements,
        {},
    )
    m = to_minute(CUT)
    assert eligibility.check_bundle(person, jobs["job"].bundle, m, m + 1).status == "denied"
    notes = {n.code: n for n in facts.notes}
    assert len(facts.notes) == 2 and notes["ELIGIBILITY_MATRIX_UNMATCHED"].occurrences == 2
    disagrees = notes["ELIGIBILITY_MATRIX_DISAGREES"]
    assert disagrees.occurrences == 9 and disagrees.detail.count("555 job@21") == 5
    assert "CERT_BUNDLE_NOT_HELD" in disagrees.detail and "SUBST" in disagrees.detail
    assert all("PRIVATE" not in n.detail for n in facts.notes)
    assert build_snapshot(result).sections["qualifications"] == facts


def test_matrix_reports_reverse_disagreement_and_unknown_requirement():
    _, facts, _ = _admit(
        jobs=[_job("job"), _job("unknown")],
        person_team_map=[_assignment("555")],
        affirmative=[_none()],
        cert_eligibility_matrix=[_matrix(ELIGIBLE="INELIGIBLE"), _matrix(JOB_SOI="unknown"), _matrix()],
    )
    assert len(facts.notes) == 2
    assert all(n.code == "ELIGIBILITY_MATRIX_DISAGREES" for n in facts.notes)
    assert "AFFIRMATIVELY_NONE" in facts.notes[0].detail
    assert "REQUIREMENTS_UNKNOWN" in facts.notes[1].detail


def test_source_ordinals_are_never_renumbered_after_invalid_rows():
    bad = CaptureResult(
        "soi_cert_requirements",
        "ROWS",
        (_req("X", "unrelated"), _req("Y")),
        errors=({"column": "REQ_CERT", "ordinal": 0, "code": "BAD_TEXT"},),
    )
    _, _, jobs = _admit(positive=bad)
    assert jobs["job"].text == "(Y)"
    assert jobs["job"].bundle.evidence[0].ordinal == 1


@pytest.mark.parametrize("other,waiver", [(False, False), (True, False), (True, True)])
def test_unusable_positive_never_weakens_bundle_or_allows_waiver(other, waiver):
    rows = [_req(" "), _req("B", "unaffected")]
    if other:
        rows.append(_req("A"))
    result, facts, jobs = _admit(
        jobs=[_job("job"), _job("unaffected")], positive=rows, affirmative=[_none()] if waiver else []
    )
    req = jobs["job"]
    assert req.state is CensusState.UNKNOWN and req.bundle is None
    assert not req.has_affirmative_census and not req.distinct_positive_codes
    assert req.positive_rows_kept == int(other)
    assert result.book.final(req.job) == "BLOCKED"
    assert any(n.code == "SOURCE_ROW_INVALID" and n.entity_key == req.job for n in facts.notes)
    assert jobs["unaffected"].text == "(B)"
    assert result.book.final(jobs["unaffected"].job) == "ADMITTED"


def test_unusable_approved_alternative_invalidates_partial_bundle():
    malformed = CaptureResult(
        "requirement_alternatives",
        "ROWS",
        (_alt("X"), _alt(None)),
        errors=({"ordinal": 1, "column": "CERT_CODE", "code": "NULL_NOT_ALLOWED"},),
    )
    result, _, jobs = _admit(positive=[_req("A")], alternatives=malformed, affirmative=[_none()])
    req = jobs["job"]
    assert req.state is CensusState.UNKNOWN and req.bundle is None and not req.groups
    assert result.gaps_summary["SOURCE_ROW_INVALID"] == 1
    assert req.positive_rows_kept == 1 and not req.approved_groups


def test_positive_with_bad_clock_cannot_weaken_other_groups():
    capture = CaptureResult(
        "soi_cert_requirements",
        "ROWS",
        (_req("A"), _req("B", SNAPSHOT_TS="bad")),
        errors=({"ordinal": 1, "column": "SNAPSHOT_TS", "code": "BAD_SOURCE_DATETIME"},),
    )
    result, _, jobs = _admit(positive=capture, affirmative=[_none()])
    req = jobs["job"]
    assert req.state is CensusState.UNKNOWN and req.bundle is None
    assert result.book.final(req.job) == "BLOCKED"


def test_clock_uses_receipt_zone_when_it_differs_from_fixture_default():
    capture = CaptureResult(
        "soi_cert_requirements", "ROWS", (_req("A"),), receipt={"source_timezone": "America/Chicago"}
    )
    _, _, jobs = _admit(positive=capture)
    evidence = jobs["job"].bundle.evidence[0]
    assert evidence.source_timezone == "America/Chicago"
    assert evidence.source_clock == CUT.replace(hour=11)
