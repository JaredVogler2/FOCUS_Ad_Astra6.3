"""Resolve the actual planning-proxy fixture with one controlled change at each §6.3 step."""

from dataclasses import replace
from datetime import date, datetime, timedelta
from fractions import Fraction
from random import Random
from types import SimpleNamespace
from uuid import UUID

import pytest

from focus.calendar import site_timezone
from focus.clock import FIXTURE_CLOCK
from focus.config import load_settings
from focus.data.cs_windows import build_cs_facts
from focus.data.datasets import REGISTRY, FixtureDatasetReader
from focus.economics.registry import EconomicsRegistry
from focus.economics.repository import (
    build_economics,
    economics_projection,
    live_terms_pending,
    resolve_economics,
    stored_revision,
)
from focus.ids import digest_id
from focus.policy import load_policy_set
from focus.timebase import from_minute

CUTOFF = FIXTURE_CLOCK.now() - timedelta(minutes=20)
LINE = 1301
NEXT = 1302
RATES = "econ_rate_table"
CUSTOMERS = "econ_customer_operator"
TERMS = "econ_term"
REVISION = "econ_mapping_revision"
MAPPINGS = "econ_aircraft_mapping"
ASSIGNMENTS = "econ_contract_assignment"
SCENARIO = "econ_scenario"
BASES = "econ_original_sale_basis"
CHECKPOINTS = "econ_liability_checkpoint"


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


@pytest.fixture(scope="module")
def inputs():
    cfg = load_settings({})
    directory = cfg.app_root / "fixtures/inputs/manufacturing_demo"
    reader = FixtureDatasetReader(clock=FIXTURE_CLOCK)
    captures = {
        name: reader.capture(spec, directory, CUTOFF)
        for name, spec in REGISTRY.items()
        if name.startswith("econ_") or name == "cs_windows"
    }
    assert all(c.captured and not c.errors for c in captures.values())
    return captures


def _with(inputs, name, *rows):
    original = inputs[name]
    result = replace(original, rows=rows, status="ROWS" if rows else "CERTIFIED_EMPTY")
    return {**inputs, name: result}


def _policy(policy, **overrides):
    values = {**policy.values}
    for key, value in overrides.items():
        values[key] = replace(values[key], value=value)
    return replace(policy, values=values)


def _term(inputs, **updates):
    (term,) = (
        row for row in inputs[TERMS].rows if (row["CustomerCode"], row["MinorModel"]) == ("BA", 10)
    )
    return {**term, **updates}


def _override(inputs, **values):
    return _term(inputs, SelectorType="AIRCRAFT_OVERRIDE", LineNumber=LINE, SelectorLength=4, **values)


def _assignment(inputs, **values):
    return {
        "AssignmentId": str(UUID(int=1)),
        "MappingRevisionId": inputs[REVISION].rows[0]["MappingRevisionId"],
        "LineNumber": LINE,
        "ScenarioRevisionId": _term(inputs)["ScenarioRevisionId"],
        "ContractKey": "Contract A",
        "Provenance": "ACTUAL",
        "EffectiveFromUtc": CUTOFF,
        "EffectiveToUtc": None,
        "IsActive": True,
        "OwnerSubject": "fixture",
        "SourceReference": "synthetic",
        "ApprovedBy": "fixture",
        "CreatedAtUtc": CUTOFF,
        **values,
    }


def _basis(inputs, term, **updates):
    assignment = _assignment(inputs)
    return {
        **{
            k: assignment[k]
            for k in (
                "LineNumber",
                "ContractKey",
                "ScenarioRevisionId",
                "AssignmentId",
                "SourceReference",
                "Provenance",
                "CreatedAtUtc",
            )
        },
        "OriginalBasisId": str(UUID(int=2)),
        "OriginalSalePrice": "753.9999",
        "TermId": term["TermId"],
        "Currency": "USD",
        **updates,
    }


def _checkpoint(sequence, amount, **updates):
    return {
        "CheckpointId": str(UUID(int=sequence + 10)),
        "OriginalBasisId": str(UUID(int=2)),
        "SequenceNumber": sequence,
        "CreatedAtUtc": CUTOFF,
        "AsOfUtc": CUTOFF,
        "ElapsedLateDays": "1",
        "AssessedAmount": "2000",
        "CumulativeAccounted": amount,
        "AssessmentCoverage": "synthetic",
        "AssessmentReference": None,
        "CheckpointKind": "test",
        **updates,
    }


def _facts(inputs, policy, rows=None):
    return build_cs_facts(
        inputs["cs_windows"].rows if rows is None else rows,
        {(LINE, "744"), (NEXT, "744"), (LINE, "001")},
        None,
        policy,
        site_timezone(policy),
        {},
        digest_id("DS", ("fixture", "cs_windows")),
    )


def _resolve(inputs, policy, *, facts=None, allow_estimates=True):
    if facts is None:
        facts = _facts(inputs, policy)
    return resolve_economics(
        (NEXT, LINE), inputs, facts, CUTOFF, policy, allow_estimates=allow_estimates
    )[LINE]


@pytest.mark.parametrize(
    "reason",
    [
        "UNSUPPORTED_CURVE",
        "DUE_POLICY_UNSUPPORTED",
        "NO_CURRENT_MAPPING_REVISION",
        "MULTIPLE_CURRENT_MAPPING_REVISIONS",
        "NO_SINGLE_ACTIVE_SCENARIO",
        "MULTIPLE_ACTIVE_SCENARIOS",
        "AIRCRAFT_NOT_MAPPED",
        "ECON_ROW_INVALID",
        "CONTRACT_ASSIGNMENT_CONFLICT",
        "NO_EFFECTIVE_TERM",
        "TERM_VERSION_CONFLICT",
        "UNSUPPORTED_CURRENCY",
        "DAILY_RATE_INVALID",
        "RATE_TABLE_UNAVAILABLE",
        "RATE_TABLE_MISMATCH",
        "DUE_UNKNOWN",
    ],
)
def test_resolution_order_matches_09_6_3(inputs, policy, reason):
    # Each failure is tested also in the presence of a missing due, the last step.
    revision = inputs[REVISION].rows[0]
    scenario = inputs[SCENARIO].rows[0]
    mapping = next(r for r in inputs[MAPPINGS].rows if r["LineNumber"] == LINE)
    data = inputs
    match reason:
        case "UNSUPPORTED_CURVE":
            policy = _policy(policy, **{"economics.penalty_curve": "ESCALATING", "due.basis": "OTHER"})
        case "DUE_POLICY_UNSUPPORTED":
            policy = _policy(policy, **{"due.basis": "OTHER"})
            data = _with(inputs, REVISION)
        case "NO_CURRENT_MAPPING_REVISION":
            data = _with(_with(inputs, SCENARIO), REVISION, dict(revision, IsCurrent=False))
        case "MULTIPLE_CURRENT_MAPPING_REVISIONS":
            data = _with(inputs, REVISION, revision, dict(revision, MappingRevisionId=str(UUID(int=8))))
        case "NO_SINGLE_ACTIVE_SCENARIO":
            data = _with(
                inputs, SCENARIO, dict(scenario, IsActive=False), dict(scenario, EffectiveToUtc=CUTOFF)
            )
        case "MULTIPLE_ACTIVE_SCENARIOS":
            data = _with(
                inputs,
                SCENARIO,
                scenario,
                dict(scenario, ScenarioRevision=2, ScenarioRevisionId=str(UUID(int=9))),
            )
        case "AIRCRAFT_NOT_MAPPED":
            data = _with(
                _with(inputs, TERMS, _override(inputs)),
                MAPPINGS,
                dict(mapping, MappingRevisionId=str(UUID(int=10))),
            )
        case "ECON_ROW_INVALID":
            data = _with(inputs, MAPPINGS, mapping, mapping)
        case "CONTRACT_ASSIGNMENT_CONFLICT":
            data = _with(
                _with(inputs, TERMS, _override(inputs)),
                ASSIGNMENTS,
                _assignment(inputs),
                _assignment(inputs, AssignmentId=str(UUID(int=4))),
            )
        case "NO_EFFECTIVE_TERM":
            data = _with(
                inputs,
                TERMS,
                _term(inputs, EffectiveToUtc=CUTOFF),
                _term(inputs, EffectiveFromUtc=CUTOFF + timedelta(milliseconds=1)),
            )
        case "TERM_VERSION_CONFLICT":
            data = _with(
                inputs,
                TERMS,
                _override(inputs),
                _override(inputs, TermId=str(UUID(int=6))),
                _term(inputs),
            )
        case "UNSUPPORTED_CURRENCY":
            data = _with(inputs, TERMS, _term(inputs, Currency="EUR", DailyRate="-1"))
        case "DAILY_RATE_INVALID":
            data = _with(inputs, TERMS, _term(inputs, DailyRate="-0.0001"))
        case "RATE_TABLE_UNAVAILABLE":
            data = _with(inputs, CUSTOMERS)
        case "RATE_TABLE_MISMATCH":
            data = _with(inputs, TERMS, _term(inputs, DailyRate="84372.0800"))
    e = _resolve(data, policy, facts={}, allow_estimates=False)
    status = (
        "UNSUPPORTED"
        if reason in {"DAILY_RATE_INVALID", "UNSUPPORTED_CURRENCY", "UNSUPPORTED_CURVE"}
        else "UNKNOWN"
    )
    assert (e.status, e.reasons[0]) == (status, reason)
    assert e.daily_rate_cents is None and e.due_minute is None


def test_a212_rate_table_agreement(inputs, policy):
    current = _resolve(inputs, policy)
    assert (current.status, current.daily_rate_cents, current.authority) == (
        "KNOWN",
        8437207,
        "ASSUMED",
    )
    assert current.daily_rate_text == "84372.0700" and current.rate_table_rate_text == "84372.07"
    assert current.operator_name == "British Airways"
    assert (current.rate_table_id, current.rate_table_sha) == stored_revision(inputs)
    rate = next(
        row
        for row in inputs[RATES].rows
        if row["OperatorName"] == current.operator_name and row["MinorModel"] == 10
    )
    customer = next(row for row in inputs[CUSTOMERS].rows if row["CustomerCode"] == "BA")
    for data in (
        _with(inputs, RATES, dict(rate, RateTableId="different")),
        _with(inputs, CUSTOMERS, dict(customer, ScopeKey="other")),
        _with(inputs, RATES),
        _with(inputs, CUSTOMERS),
    ):
        assert _resolve(data, policy).reasons[0] == "RATE_TABLE_UNAVAILABLE"
        assert stored_revision(data) == (None, None)
        alternate = _resolve(_with(data, TERMS, _override(inputs, DailyRate="0.0001")), policy)
        assert alternate.daily_rate_cents == Fraction(1, 100) and alternate.rate_table_id is None
    for data in (
        _with(inputs, RATES, dict(rate, MinorModel=9)),
        _with(inputs, RATES, dict(rate, OperatorName="british Airways")),
        _with(inputs, RATES, dict(rate, DailyRateText="84372.08")),
        _with(inputs, CUSTOMERS, dict(customer, CustomerCode="BA ")),
        _with(inputs, CUSTOMERS, dict(customer, OperatorName="British Airways ")),
        _with(inputs, CUSTOMERS, customer, dict(customer, OperatorName="ANA")),
    ):
        assert _resolve(data, policy).reasons[0] == "RATE_TABLE_MISMATCH"


def test_ambiguous_term_is_unknown_not_row_order(inputs, policy):
    first = _override(inputs, DailyRate="100", TermVersion=2)
    second = dict(first, TermId=str(UUID(int=44)), DailyRate="1234")
    lesser = dict(first, TermId=str(UUID(int=45)), TermVersion=1)
    proxy = _term(inputs, TermVersion=100)
    random = Random(140046)
    rows = [first, second, lesser, proxy]
    for _ in range(20):
        random.shuffle(rows)
        result = _resolve(_with(inputs, TERMS, *rows), policy)
        assert result.reasons == ("TERM_VERSION_CONFLICT",)
        assert result.term_id is None and result.daily_rate_cents is None
    # Duplicated lower versions cannot displace a unique winning version.
    top = dict(first, TermId=str(UUID(int=46)), TermVersion=3, DailyRate="25.015")
    result = _resolve(_with(inputs, TERMS, *rows, top), policy)
    assert result.term_id == top["TermId"] and result.term_version == 3
    assert result.daily_rate_cents == Fraction(5003, 2)


def test_selector_precedence_and_effective_boundaries(inputs, policy):
    contract = _term(
        inputs,
        SelectorType="CONTRACT",
        ContractKey="Contract A",
        SelectorLength=10,
        DailyRate="1.0040",
        EffectiveFromUtc=CUTOFF,
        TermId=str(UUID(int=42)),
    )
    wrong = dict(contract, ContractKey="Contract A ", TermVersion=77)
    expired = _assignment(inputs, EffectiveToUtc=CUTOFF)
    data = _with(
        inputs,
        TERMS,
        _term(inputs, TermVersion=55),
        contract,
        wrong,
        _override(inputs, DailyRate="12,5", EffectiveToUtc=CUTOFF),
    )
    assert _resolve(data, policy).selector == "CUSTOMER_MODEL"
    assert _resolve(_with(data, ASSIGNMENTS, expired), policy).selector == "CUSTOMER_MODEL"
    data = _with(data, ASSIGNMENTS, _assignment(inputs), expired, _assignment(inputs, IsActive=False))
    e = _resolve(data, policy)
    assert (e.selector, e.assignment_id, e.contract_key) == ("CONTRACT", str(UUID(int=1)), "Contract A")
    assert e.daily_rate_cents == Fraction(502, 5) and e.rate_table_id is None
    e = _resolve(_with(data, TERMS, *data[TERMS].rows, _override(inputs, DailyRate="0")), policy)
    assert e.selector == "AIRCRAFT_OVERRIDE" and e.status == "ZERO" and e.daily_rate_cents == 0
    for mismatch in (
        {"CustomerCode": "ba"},
        {"CustomerCode": "BA "},
        {"MinorModel": 8},
        {"SelectorType": "customer_model"},
        {"ContractKey": "Contract A"},
        {"LineNumber": LINE},
    ):
        data = _with(inputs, TERMS, _term(inputs, **mismatch))
        assert _resolve(data, policy, allow_estimates=False).reasons == ("NO_EFFECTIVE_TERM",)
        assert _resolve(data, policy).daily_rate_cents == 8437207


def test_a46_authority_labels_no_fabricated_rates_and_missing_due(inputs, policy):
    assumed = _resolve(inputs, policy)
    assert assumed.authority == "ASSUMED" and assumed.reasons == ("ASSUMED_PLANNING_TERM",)
    assert assumed.accrued_floor_cents is None and assumed.cap_cents is None
    actual = _override(inputs, Provenance="ACTUAL", ApprovedBy="synthetic", DailyRate="0")
    data = _with(inputs, TERMS, actual)
    basis = _basis(inputs, actual)
    proven = _with(data, BASES, basis)
    e = _resolve(proven, policy)
    assert e.status == "ZERO" and e.authority == "ACTUAL" and e.reasons == ()
    assert e.daily_rate_cents == 0 and e.accrued_floor_cents is None
    assert e.original_sale_cents == Fraction(7539999, 100)
    for unproven in (
        data,
        _with(data, BASES, dict(basis, LineNumber=NEXT)),
        _with(data, BASES, dict(basis, TermId=str(UUID(int=3)))),
        _with(data, BASES, basis, dict(basis, OriginalBasisId=str(UUID(int=4)))),
        _with(proven, TERMS, dict(actual, ApprovedBy="  ")),
        _with(proven, TERMS, dict(actual, ApprovedBy=None)),
    ):
        e = _resolve(unproven, policy)
        assert e.authority == "UNKNOWN" and e.reasons == ("TERM_AUTHORITY_UNPROVEN",)
        assert e.status == "ZERO" and e.daily_rate_cents == 0 and e.accrued_floor_cents is None
    e = _resolve(inputs, policy, facts={})
    assert e.reasons == ("DUE_UNKNOWN", "ASSUMED_PLANNING_TERM")
    assert e.daily_rate_text == "84372.0700" and e.daily_rate_cents is None
    rows, summary = economics_projection({LINE: e})
    assert rows[0]["FirstUnknownReason"] == "DUE_UNKNOWN"
    assert summary["RateKnown"] == 1 and summary["DueKnown"] == summary["PricedKnown"] == 0


def test_liability_checkpoints_and_ignored_scenario_cap(inputs, policy):
    term = _override(inputs, Provenance="ACTUAL", ApprovedBy="a", DailyRate="1.0000")
    data = _with(_with(inputs, TERMS, term), BASES, _basis(inputs, term))
    data = _with(data, SCENARIO, dict(inputs[SCENARIO].rows[0], CapFraction="0.2500"))
    rows = [
        _checkpoint(2, "5000.0001"),
        _checkpoint(1, "11000"),
        _checkpoint(3, "20000", CreatedAtUtc=CUTOFF + timedelta(milliseconds=1)),
        _checkpoint(40, "25000", OriginalBasisId=str(UUID(int=900))),
    ]
    e = _resolve(_with(data, CHECKPOINTS, *rows), policy)
    assert e.reasons == ("CAP_FIELD_NOT_APPLIED",) and e.cap_cents is None
    assert e.accrued_floor_cents == Fraction(50000001, 100)
    assert (
        EconomicsRegistry({LINE: e}, policy).penalty(LINE, e.due_minute + 1440) == e.accrued_floor_cents
    )
    conflict = _checkpoint(2, "0", CheckpointId=str(UUID(int=60)))
    for history in ((*rows, conflict), (conflict, *reversed(rows))):
        e = _resolve(_with(data, CHECKPOINTS, *history), policy)
        assert e.reasons == ("CHECKPOINT_SEQUENCE_CONFLICT", "CAP_FIELD_NOT_APPLIED")
        assert e.accrued_floor_cents is None and e.daily_rate_cents == 100


def test_invalid_even_losing_candidate_affects_only_possible_lines(inputs, policy):
    for bad in [
        _term(inputs, DailyRate="12,5"),
        _term(inputs, TermId="not UUID"),
        _term(inputs, EffectiveFromUtc="bad instant"),
        _term(inputs, MinorModel=None),
        _term(inputs, SelectorLength=1),
        _term(inputs, DailyRate="1.00009"),
    ]:
        data = _with(inputs, TERMS, *inputs[TERMS].rows, bad, _override(inputs))
        all_lines = resolve_economics((LINE, NEXT), data, _facts(inputs, policy), CUTOFF, policy)
        assert all_lines[LINE].reasons == ("ECON_ROW_INVALID",)
        assert all_lines[NEXT].daily_rate_cents == 5526443
    bad = _term(inputs, DailyRate="12,5", ScenarioRevisionId=str(UUID(int=80)))
    assert _resolve(_with(inputs, TERMS, *inputs[TERMS].rows, bad), policy).status == "KNOWN"
    assert (
        _resolve(
            _with(inputs, TERMS, _term(inputs), _term(inputs, DailyRate="12,5", EffectiveToUtc=CUTOFF)),
            policy,
        ).status
        == "KNOWN"
    )


@pytest.mark.parametrize(
    ("unload", "due"),
    [
        ("2026-03-08", "2026-03-11T04:00:00Z"),
        ("2026-10-28", "2026-10-31T04:00:00Z"),
        ("2026-10-30", "2026-11-02T05:00:00Z"),
    ],
)
def test_a74_due_end_of_local_day_dst(inputs, policy, unload, due):
    base = next(r for r in inputs["cs_windows"].rows if r["LINE_NUMBER"] == LINE)
    facts = _facts(inputs, policy, [dict(base, CS_OP_LOAD=None, CS_OP_UNLOAD=unload)])
    assert facts[LINE, "744"].reason == "CS_EARLIEST_MISSING"
    e = _resolve(inputs, policy, facts=facts)
    assert e.cs744_unload == date.fromisoformat(unload)
    assert from_minute(e.due_minute) == datetime.fromisoformat(due)
    registry = EconomicsRegistry({LINE: e}, policy)
    assert registry.penalty(LINE, e.due_minute) == 0
    assert registry.penalty(LINE, e.due_minute + 1) == Fraction(8437207, 1440)


def test_a23_due_is_cs744_proxy_not_gate_or_earliest(inputs, policy):
    row = next(r for r in inputs["cs_windows"].rows if r["LINE_NUMBER"] == LINE)
    old = dict(row, CONTROL_STATION=1, CS_OP_UNLOAD="2026-10-16", CS_OP_LOAD="2026-10-15")
    facts = _facts(inputs, policy, [row, old])
    e = _resolve(inputs, policy, facts=facts)
    assert facts[LINE, "001"].gate_date == date(2026, 10, 16)
    assert facts[LINE, "744"].gate_date == date(2026, 10, 28)
    assert e.due_proxy_date == date(2026, 10, 30)
    assert from_minute(e.due_minute) == datetime.fromisoformat("2026-10-31T04:00:00Z")
    for rows in ([old], [old, dict(row, CS_OP_UNLOAD=None)], [row, dict(row, LOAD_ID=8888)]):
        e = _resolve(inputs, policy, facts=_facts(inputs, policy, rows))
        assert e.reasons[0] == "DUE_UNKNOWN" and e.due_minute is None


def test_due_uses_due_grace_days_not_gate_grace(inputs, policy):
    incoming = _resolve(inputs, policy)
    grading = load_policy_set(load_settings({})).grading
    revised = _policy(grading, **{"gate.proxy_grace_days": 5})
    # Deliberately expose both keys to the consumer. Even with this extra
    # recognition rule in reach, moving the gate cannot move delivery.
    combined = replace(policy, values={**revised.values, **policy.values})
    assert combined.int("gate.proxy_grace_days") == 5
    assert _resolve(inputs, combined) == incoming
    changed = _policy(policy, **{"due.grace_days": 3})
    assert _resolve(inputs, changed).due_proxy_date == date(2026, 10, 31)


def test_sealed_policy_and_census_bound_to_admission(inputs, policy):
    sealed = resolve_economics((LINE, NEXT), inputs, _facts(inputs, policy), CUTOFF, policy)
    snapshot = SimpleNamespace(
        policy_id=policy.policy_id,
        census=SimpleNamespace(lines=(LINE, NEXT)),
        sections={"economics": sealed},
    )
    rows = build_economics(snapshot, policy)
    assert rows == sealed
    rows.clear()
    assert len(build_economics(snapshot, policy)) == 2
    with pytest.raises(ValueError, match="POLICY_MISMATCH"):
        build_economics(snapshot, replace(policy, content_sha="9" * 64))
    snapshot.sections["economics"] = {LINE: sealed[NEXT], NEXT: sealed[NEXT]}
    with pytest.raises(ValueError, match="ECONOMICS_CENSUS_MISMATCH"):
        build_economics(snapshot, policy)
    assert not live_terms_pending(policy) and live_terms_pending(replace(policy, mode="live"))


def test_a46_verified_customer_proxy_never_becomes_contract_liability(inputs, policy):
    proxy = _term(inputs, Provenance="ACTUAL", ApprovedBy="synthetic")
    data = _with(_with(inputs, TERMS, proxy), BASES, _basis(inputs, proxy))
    row = _resolve(data, policy)
    assert row.status == "KNOWN" and row.daily_rate_cents == 8437207
    assert row.authority == "ASSUMED"
    assert row.reasons == ("ASSUMED_PLANNING_TERM", "TERM_AUTHORITY_UNPROVEN")


def test_selector_length_must_match_before_precedence(inputs, policy):
    contract = _term(inputs, SelectorType="CONTRACT", ContractKey="Contract A", SelectorLength=1)
    assigned = _with(inputs, ASSIGNMENTS, _assignment(inputs))
    for wrong in (dict(_override(inputs), SelectorLength=5), contract):
        e = _resolve(_with(assigned, TERMS, wrong, _term(inputs)), policy)
        assert e.reasons == ("ECON_ROW_INVALID",)
        assert e.daily_rate_cents is None and e.selector is None


@pytest.mark.parametrize(("text", "number", "amount"), [(".5", "0.5000", 50), ("1.", "1.0000", 100)])
def test_csv_rate_spelling_retained_on_exact_agreement(inputs, policy, text, number, amount):
    stored = next(
        row
        for row in inputs[RATES].rows
        if row["OperatorName"] == "British Airways" and row["MinorModel"] == 10
    )
    data = _with(inputs, RATES, dict(stored, DailyRateText=text, DailyRate=number))
    e = _resolve(_with(data, TERMS, _term(inputs, DailyRate=number)), policy)
    assert e.status == "KNOWN" and e.daily_rate_cents == amount
    assert e.rate_table_rate_text == text and e.daily_rate_text == number


@pytest.mark.parametrize("selector", ["AIRCRAFT_OVERRIDE", "CONTRACT"])
def test_foreign_sale_basis_cannot_supply_usd_liability(inputs, policy, selector):
    details = {"Provenance": "ACTUAL", "ApprovedBy": "fixture", "DailyRate": "100"}
    term = (
        _override(inputs, **details)
        if selector == "AIRCRAFT_OVERRIDE"
        else _term(
            inputs, SelectorType="CONTRACT", ContractKey="Contract A", SelectorLength=10, **details
        )
    )
    data = _with(_with(inputs, TERMS, term), ASSIGNMENTS, _assignment(inputs))
    data = _with(data, BASES, _basis(inputs, term, Currency="EUR"))
    data = _with(data, CHECKPOINTS, _checkpoint(11, "10000"))
    e = _resolve(data, policy)
    assert e.status == "UNSUPPORTED" and e.reasons == ("UNSUPPORTED_CURRENCY",)
    assert e.authority == "UNKNOWN" and e.currency == "USD"
    assert e.accrued_floor_cents is e.original_sale_cents is e.daily_rate_cents is None
    with pytest.raises(ValueError, match="UNSUPPORTED_CURRENCY"):
        EconomicsRegistry({LINE: e}, policy).penalty(LINE, e.due_minute + 10)


@pytest.mark.parametrize(
    "key,code",
    [
        ("economics.rate_source", "RATE_SOURCE_UNAPPROVED"),
        ("economics.rate_column", "RATE_COLUMN_UNAPPROVED"),
    ],
)
def test_admission_cannot_switch_to_revenue(inputs, policy, key, code):
    from focus.economics.rate_file import RateFileError

    with pytest.raises(RateFileError, match=code):
        _resolve(inputs, _policy(policy, **{key: "GROSS_REVENUE"}))


@pytest.mark.parametrize("name", [MAPPINGS, ASSIGNMENTS, TERMS])
@pytest.mark.parametrize("state", ["FAILED", "EMPTY_UNCERTIFIED", "NOT_PROBED", None])
def test_estimate_requires_positive_evidence_of_absence(inputs, policy, name, state):
    data = dict(inputs)
    if state:
        data[name] = replace(data[name], status=state, rows=())
    else:
        del data[name]
    fact = resolve_economics(
        (LINE,), data, _facts(inputs, policy), CUTOFF, policy, census_models={LINE: 10}
    )[LINE]
    assert fact.status == "UNKNOWN" and fact.daily_rate_cents is None
    assert fact.reasons == ("ECON_SELECTOR_UNAVAILABLE",)
    assert fact.due_minute is not None


def test_estimate_requires_the_complete_active_revision_in_scope(inputs, policy):
    # D-36 must be able to distinguish a real missing pair from a partial read.
    data = _with(inputs, MAPPINGS, dict(inputs[MAPPINGS].rows[0], CustomerCode="NEW"))
    reference = _resolve(data, policy)
    assert reference.daily_rate_cents == Fraction(70874150, 11)
    samples = list(data[RATES].rows)
    wrong_model = dict(samples[0], MinorModelText="787-9")
    for invalid in (
        _with(data, RATES, *samples[1:]),
        _with(data, RATES, wrong_model, *samples[1:]),
        _with(data, RATES, dict(samples[0], DailyRate="1.0000", DailyRateText="1.00"), *samples[1:]),
        _with(data, CUSTOMERS, *data[CUSTOMERS].rows[1:]),
    ):
        term = _resolve(invalid, policy)
        assert term.reasons == ("RATE_TABLE_MISMATCH",)
        assert term.daily_rate_cents is None
    wrong_scope = resolve_economics(
        (LINE,), data, _facts(inputs, policy), CUTOFF, policy, scope="other"
    )[LINE]
    assert wrong_scope.reasons == ("RATE_TABLE_MISMATCH",)
    assert _resolve(_with(data, RATES, *reversed(samples)), policy) == reference


def test_explicitly_empty_operator_map_is_bound_to_the_rate_revision(inputs, policy):
    from focus.economics.rate_file import CustomerOperatorMap, canonical_sha, load_rate_table

    cfg = load_settings({})
    table = load_rate_table(cfg.app_root / "fixtures/economics/airline_economic_proxy.csv")
    digest = canonical_sha(cfg.scope_key, table, CustomerOperatorMap((), ""))
    data = _with(
        _with(_with(inputs, CUSTOMERS), TERMS),
        RATES,
        *(dict(r, RateTableId="RTB-" + digest) for r in inputs[RATES].rows),
    )
    term = _resolve(data, policy)
    assert term.operator_name is None and term.reasons[0] == "MODEL_RATE_ESTIMATE"
    assert term.daily_rate_cents == Fraction(70874150, 11)
    failed = replace(data[CUSTOMERS], status="FAILED")
    assert _resolve({**data, CUSTOMERS: failed}, policy).reasons == ("RATE_TABLE_UNAVAILABLE",)
