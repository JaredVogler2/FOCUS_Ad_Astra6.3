"""Resolve exact economics from one acquisition journal, in data-source §6.3 order."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import NAMESPACE_URL, uuid5

from focus.data.cs_windows import due_instant
from focus.data.registry import REGISTRY
from focus.data.source_values import SourceValueError, canonical_value
from focus.data.sourcetime import parse_datetime
from focus.economics.model_rates import ESTIMATE, METHODOLOGY, ModelRates
from focus.economics.projection import economics_projection
from focus.economics.rate_file import _rate as _valid_owner_rate
from focus.economics.rate_file import policy_rate_column, revision_matches
from focus.economics.registry import cap_policy, penalty_curve
from focus.economics.types import AircraftEconomics
from focus.money import cents_from_decimal_string
from focus.policy import Policy, PolicyError
from focus.timebase import as_utc, ceil_minute, to_minute

if TYPE_CHECKING:
    from focus.data.datasets import CaptureResult
    from focus.data.snapshot_builder import Snapshot

__all__ = [
    "build_economics",
    "economics_projection",
    "live_terms_pending",
    "resolve_economics",
    "stored_revision",
]

_BAD = object()
_SELECTORS = ("AIRCRAFT_OVERRIDE", "CONTRACT", "CUSTOMER_MODEL")
_UNSUPPORTED = frozenset(("UNSUPPORTED_CURVE", "UNSUPPORTED_CURRENCY", "DAILY_RATE_INVALID"))


def live_terms_pending(policy: Policy) -> bool:
    return policy.mode == "live" and policy.str("economics.contract_terms_source") == "NONE_APPROVED"


class _Unknown(Exception):
    """First unresolved step. Evidence accumulated up to this point stays on the S07 row."""


@dataclass(slots=True)
class _Row:
    data: dict
    invalid: bool


def _rows(captures, name, cutoff=None):
    """Apply cutoff predicates once. Retain bad rows only where they could match (A206).

    Missing or malformed equality keys do not prove a non-match. An independently
    known wrong line, selector or effectivity interval still rules a row out.
    """
    capture = captures.get(name)
    if not capture or capture.status != "ROWS":
        return
    spec = REGISTRY[name]
    errors = defaultdict(set)
    for issue in capture.errors:
        errors[issue["ordinal"]].add(issue["column"])
    for i, raw in enumerate(capture.rows):
        data = {}
        for key in spec.projection:
            value = raw.get(key)
            try:
                if key in errors.get(i, ()):
                    value = _BAD
                else:
                    value = canonical_value(spec.types[key], value, spec.nullable[key], column=key)
                    if key.endswith("Utc") and value is not None:
                        # datetime2(...Utc) is stored as a zone-free UTC source column.
                        value = parse_datetime(value).replace(tzinfo=UTC)
            except SourceValueError:
                value = _BAD
            data[key] = value
        if data.get("IsCurrent") is False or data.get("IsActive") is False:
            continue
        if cutoff is not None:
            start = data.get("EffectiveFromUtc")
            end = data.get("EffectiveToUtc")
            if isinstance(start, datetime) and start > cutoff:
                continue
            if isinstance(end, datetime) and end <= cutoff:
                continue
            if name == "econ_liability_checkpoint":
                created = data["CreatedAtUtc"]
                if isinstance(created, datetime) and created > cutoff:
                    continue
        yield _Row(data, _BAD in data.values())


class _Index:
    """One exact-key index per relation plus the usually empty invalid-key subset."""

    def __init__(self, rows, *keys):
        self.groups = defaultdict(list)
        self.bad_keys = []
        for row in rows:
            key = tuple(row.data[k] for k in keys)
            if _BAD in key:
                self.bad_keys.append(key)
            else:
                self.groups[key].append(row)

    def matches(self, *key):
        if any(
            all(v is _BAD or v == want for v, want in zip(k, key, strict=True)) for k in self.bad_keys
        ):
            raise _Unknown("ECON_ROW_INVALID")
        rows = self.groups.get(key, ())
        if any(row.invalid for row in rows):
            raise _Unknown("ECON_ROW_INVALID")
        return [row.data for row in rows]


def _single(rows, none, multiple):
    if len(rows) != 1:
        raise _Unknown(multiple if rows else none)
    return rows[0]


def _revision(rates, operators):
    if not rates or not operators:
        return None, None
    ids = {r.data["RateTableId"] for r in (*rates, *operators)}
    scopes = {r.data["ScopeKey"] for r in (*rates, *operators)}
    hashes = {r.data["FileSha"] for r in rates}
    if any(len(values) != 1 or _BAD in values for values in (ids, scopes, hashes)):
        return None, None
    return ids.pop(), hashes.pop()


def stored_revision(captures: Mapping[str, CaptureResult]) -> tuple[str | None, str | None]:
    return _revision(
        list(_rows(captures, "econ_rate_table")), list(_rows(captures, "econ_customer_operator"))
    )


class _OwnerRates:
    def __init__(self, captures, *, scope=None, allow_estimates=True):
        rates = list(_rows(captures, "econ_rate_table"))
        operators = list(_rows(captures, "econ_customer_operator"))
        self.id, self.sha = _revision(rates, operators)
        # Absent observations are meaningful only if both queries succeeded
        # and the complete pair of relations reproduces the active revision.
        self.intact = (
            allow_estimates
            and "econ_customer_operator" in captures
            and captures["econ_customer_operator"].captured
            and not any(item.invalid for item in (*rates, *operators))
            and revision_matches([r.data for r in rates], [r.data for r in operators], scope=scope)
        )
        if self.intact and not operators:
            # A deliberately empty map can support anonymous model estimates
            # only when that exact empty map is bound into the revision hash.
            self.id, self.sha = rates[0].data["RateTableId"], rates[0].data["FileSha"]
        self.operators = _Index(operators, "CustomerCode")
        self.rates = _Index(rates, "OperatorName", "MinorModel")
        self.invalid_models = set()
        samples = []
        for item in rates:
            row = item.data
            model = row["MinorModel"]
            text = row["DailyRateText"]
            if (
                item.invalid
                or not row["OperatorName"]
                or not _valid_owner_rate(text)
                or Decimal(row["DailyRate"]) != Decimal(text)
                or model not in (8, 9, 10)
                or len(self.rates.groups[(row["OperatorName"], model)]) != 1
            ):
                self.invalid_models.add(model if type(model) is int else None)
            else:
                samples.append((row["OperatorName"], model, text))
        self.means = ModelRates(samples)

    def verify(self, fields, rate):
        if not self.id:
            raise _Unknown("RATE_TABLE_UNAVAILABLE")
        fields["rate_table_id"] = self.id
        mismatch = "RATE_TABLE_MISMATCH"
        row = _single(self.operators.matches(fields["customer_code"]), mismatch, mismatch)
        operator = fields["operator_name"] = row["OperatorName"]
        stored = _single(self.rates.matches(operator, fields["minor_model"]), mismatch, mismatch)
        text = fields["rate_table_rate_text"] = stored["DailyRateText"]
        if not _valid_owner_rate(text):
            raise _Unknown("ECON_ROW_INVALID")
        # Retain the owner's exact spelling. The CSV also permits .5 and 1.
        amount = cents_from_decimal_string(format(Decimal(text), "f"))
        if rate != amount or cents_from_decimal_string(stored["DailyRate"]) != amount:
            raise _Unknown(mismatch)

    def fallback(self, fields, term=None):
        """Synthesize a rate only on verified absence. Never mask conflict or damage."""
        if not self.id:
            raise _Unknown("RATE_TABLE_UNAVAILABLE")
        if not self.intact:
            raise _Unknown("RATE_TABLE_MISMATCH")
        model = fields["minor_model"]
        matches = (
            self.operators.matches(fields["customer_code"])
            if fields["customer_code"] is not None
            else []
        )
        if len(matches) > 1:
            raise _Unknown("RATE_TABLE_MISMATCH")
        operator = matches[0]["OperatorName"] if matches else None
        exact = self.rates.matches(operator, model) if operator else []
        if exact:
            # Reject an outdated estimate when an exact rate has arrived.
            if term is not None:
                raise _Unknown("RATE_TABLE_MISMATCH")
            if len(exact) != 1:
                raise _Unknown("RATE_TABLE_MISMATCH")
            row = exact[0]
            if not _valid_owner_rate(row["DailyRateText"]):
                raise _Unknown("ECON_ROW_INVALID")
            rate = cents_from_decimal_string(row["DailyRate"])
            self.verify(fields, rate)
            text = row["DailyRate"]
            source = f"D-36 active exact operator proxy sha256={self.sha}"
            notes = ("DIRECT_OPERATOR_RATE", "ASSUMED_PLANNING_TERM")
        else:
            if model in self.invalid_models or None in self.invalid_models:
                raise _Unknown("ECON_ROW_INVALID")
            mean = self.means.estimate(model)
            if mean is None:
                raise _Unknown("NO_EFFECTIVE_TERM")
            rate, text = mean.cents, mean.usd4
            source = mean.reference(self.sha)
            if term is not None and (
                term["Provenance"] != "ASSUMED"
                or term["Methodology"] != mean.methodology
                or term["SourceReference"] != source
                or term["Currency"] != "USD"
                or Decimal(term["DailyRate"]) != Decimal(text)
            ):
                raise _Unknown("RATE_TABLE_MISMATCH")
            notes = (ESTIMATE, "ASSUMED_PLANNING_TERM")
            if fields["customer_code"] is None:
                notes += ("AIRCRAFT_NOT_MAPPED",)
        # A derived input has no exact selector match. Do not put the modeled
        # transport decimal in RateTableRateText or invent an operator mapping.
        fields.update(
            rate_table_id=self.id,
            authority="ASSUMED",
            currency="USD",
            operator_name=operator,
            term_id=term["TermId"]
            if term
            else str(
                uuid5(
                    NAMESPACE_URL,
                    f"focus:D-36:{self.id}:{fields['scenario_revision_id']}:{fields['customer_code']}:{model}",
                )
            ),
            term_version=term["TermVersion"] if term else 1,
            daily_rate_text=text,
            rate_source_reference=source,
        )
        if fields["due_minute"] is None:
            return AircraftEconomics(**fields, status="UNKNOWN", reasons=("DUE_UNKNOWN", *notes))
        return AircraftEconomics(**dict(fields, daily_rate_cents=rate), status="KNOWN", reasons=notes)


class _Scenario:
    def __init__(self, captures, cutoff, policy):
        self.order = policy.seq("economics.selector_precedence")
        if self.order != _SELECTORS:
            raise PolicyError("POLICY_VALUE_FORBIDDEN", "economics.selector_precedence")
        self.currencies = policy.seq("economics.supported_currencies")
        self.assumed = policy.str("economics.rate_authority_label")
        if self.assumed != "ASSUMED":
            raise PolicyError("POLICY_VALUE_FORBIDDEN", "economics.rate_authority_label")
        self.scenario = _single(
            _Index(_rows(captures, "econ_scenario", cutoff)).matches(),
            "NO_SINGLE_ACTIVE_SCENARIO",
            "MULTIPLE_ACTIVE_SCENARIOS",
        )
        self.mappings = _Index(
            _rows(captures, "econ_aircraft_mapping"), "MappingRevisionId", "LineNumber"
        )
        self.assignments = _Index(
            _rows(captures, "econ_contract_assignment", cutoff), "ScenarioRevisionId", "LineNumber"
        )
        terms = list(_rows(captures, "econ_term", cutoff))
        self.overrides = _Index(terms, "ScenarioRevisionId", "SelectorType", "LineNumber")
        self.contracts = _Index(terms, "ScenarioRevisionId", "SelectorType", "ContractKey")
        self.proxy = _Index(
            terms,
            "ScenarioRevisionId",
            "SelectorType",
            "CustomerCode",
            "MinorModel",
            "LineNumber",
            "ContractKey",
        )
        self.bases = _Index(_rows(captures, "econ_original_sale_basis"), "LineNumber", "TermId")
        self.checkpoints = _Index(
            _rows(captures, "econ_liability_checkpoint", cutoff), "OriginalBasisId"
        )

    def _winning_term(self, fields, census_model=None):
        line = fields["line"]
        scenario = self.scenario["ScenarioRevisionId"]
        mapped = self.mappings.matches(fields["mapping_revision_id"], line)
        if not mapped and census_model in (8, 9, 10):
            customer = None
            model = fields["minor_model"] = census_model
        else:
            aircraft = _single(mapped, "AIRCRAFT_NOT_MAPPED", "ECON_ROW_INVALID")
            customer = fields["customer_code"] = aircraft["CustomerCode"]
            model = fields["minor_model"] = aircraft["MinorModel"]
        assignments = self.assignments.matches(scenario, line)
        if len(assignments) > 1:
            raise _Unknown("CONTRACT_ASSIGNMENT_CONFLICT")
        if assignments:
            fields["assignment_id"] = assignments[0]["AssignmentId"]
            fields["contract_key"] = assignments[0]["ContractKey"]

        # Check *every* effective candidate before taking the highest precedence.
        candidates = {
            "AIRCRAFT_OVERRIDE": self.overrides.matches(scenario, "AIRCRAFT_OVERRIDE", line),
            "CONTRACT": self.contracts.matches(scenario, "CONTRACT", fields["contract_key"])
            if assignments
            else (),
            "CUSTOMER_MODEL": self.proxy.matches(
                scenario, "CUSTOMER_MODEL", customer, model, None, None
            )
            if customer is not None
            else (),
        }
        # S01 projects length but omits SelectorKey itself. LineNumber is SQL int
        # (four bytes). The two text selectors retain significant trailing spaces.
        widths = {
            "AIRCRAFT_OVERRIDE": 4,
            "CONTRACT": len(fields["contract_key"]) if assignments else None,
            "CUSTOMER_MODEL": len(customer) if customer is not None else None,
        }
        for selector, matches in candidates.items():
            if any(t["SelectorLength"] != widths[selector] for t in matches):
                raise _Unknown("ECON_ROW_INVALID")
        for selector in self.order:
            matching = candidates[selector]
            if matching:
                version = max(t["TermVersion"] for t in matching)
                winners = [t for t in matching if t["TermVersion"] == version]
                if len(winners) != 1:
                    raise _Unknown("TERM_VERSION_CONFLICT")
                return winners[0]
        raise _Unknown("NO_EFFECTIVE_TERM")

    def _authority_and_floor(self, term, fields):
        notes = []
        bases = self.bases.matches(fields["line"], term["TermId"])
        # A checkpoint carries no independent currency. It inherits the currency
        # of its sole sale basis and cannot be combined with a USD term otherwise.
        if len(bases) == 1 and bases[0]["Currency"] != term["Currency"]:
            raise _Unknown("UNSUPPORTED_CURRENCY")
        # An exact match to the D-31 proxy evidences a planning assumption.
        # An approval and a sale basis cannot turn that proxy into a contract.
        if term["SelectorType"] == "CUSTOMER_MODEL" or term["Provenance"] == self.assumed:
            fields["authority"] = self.assumed
            notes.append("ASSUMED_PLANNING_TERM")
            if term["Provenance"] != self.assumed:
                notes.append("TERM_AUTHORITY_UNPROVEN")
        elif term["Provenance"] == "ACTUAL" and (term["ApprovedBy"] or "").strip() and len(bases) == 1:
            fields["authority"] = "ACTUAL"
        else:
            notes.append("TERM_AUTHORITY_UNPROVEN")
        if len(bases) == 1:
            basis = bases[0]
            fields["original_sale_cents"] = cents_from_decimal_string(basis["OriginalSalePrice"])
            history = self.checkpoints.matches(basis["OriginalBasisId"])
            if history:
                highest = max(row["SequenceNumber"] for row in history)
                latest = [row for row in history if row["SequenceNumber"] == highest]
                if len(latest) > 1:
                    notes.append("CHECKPOINT_SEQUENCE_CONFLICT")
                else:
                    fields["accrued_floor_cents"] = cents_from_decimal_string(
                        latest[0]["CumulativeAccounted"]
                    )
        elif not bases:
            fields["original_sale_cents"] = cents_from_decimal_string(term["OriginalSalePrice"])
        if Decimal(self.scenario["CapFraction"]):
            notes.append("CAP_FIELD_NOT_APPLIED")
        return tuple(notes)

    def _derived(self, fields, owner, term=None):
        from dataclasses import replace

        if "USD" not in self.currencies or self.scenario["Currency"] != "USD":
            raise _Unknown("UNSUPPORTED_CURRENCY")
        if term is None:
            return owner.fallback(fields)
        # An imported mean remains a planning assumption, but a booked amount
        # against its TermId still sets the floor. Keep partial evidence local
        # until both the estimate and its sale basis have passed validation.
        estimate = owner.fallback(fields.copy(), term)
        basis = {"line": fields["line"]}
        notes = self._authority_and_floor(term, basis)
        reasons = tuple(dict.fromkeys((*estimate.reasons, *notes)))
        return replace(estimate, reasons=reasons, **basis)

    def price(self, fields, owner, allow_estimates, census_model=None):
        fields["scenario_revision_id"] = self.scenario["ScenarioRevisionId"]
        try:
            term = self._winning_term(fields, census_model if allow_estimates else None)
        except _Unknown as exc:
            if not allow_estimates or str(exc) != "NO_EFFECTIVE_TERM":
                raise
            return self._derived(fields, owner)
        if (
            allow_estimates
            and term["SelectorType"] == "CUSTOMER_MODEL"
            and (
                term["Methodology"] == METHODOLOGY
                or (term["SourceReference"] or "").startswith("D-36 MODEL_RATE_ESTIMATE")
            )
        ):
            return self._derived(fields, owner, term)
        fields.update(
            selector=term["SelectorType"],
            term_id=term["TermId"],
            term_version=term["TermVersion"],
            daily_rate_text=term["DailyRate"],
            currency=term["Currency"],
            rate_source_reference=term["SourceReference"],
        )
        if term["Currency"] != "USD" or term["Currency"] not in self.currencies:
            raise _Unknown("UNSUPPORTED_CURRENCY")
        rate = cents_from_decimal_string(term["DailyRate"])
        if rate < 0:
            raise _Unknown("DAILY_RATE_INVALID")
        if term["SelectorType"] == "CUSTOMER_MODEL":
            owner.verify(fields, rate)
        notes = self._authority_and_floor(term, fields)
        if fields["due_minute"] is None:
            return AircraftEconomics(**fields, status="UNKNOWN", reasons=("DUE_UNKNOWN", *notes))
        fields["daily_rate_cents"] = rate
        return AircraftEconomics(**fields, status="ZERO" if not rate else "KNOWN", reasons=notes)


def resolve_economics(
    lines: Iterable[int],
    captures: Mapping[str, CaptureResult],
    cs_facts,
    cutoff: datetime,
    policy: Policy,
    *,
    allow_estimates: bool = True,
    census_models: Mapping[int, int] | None = None,
    scope: str | None = None,
) -> dict[int, AircraftEconomics]:
    """Admission only. Every line retains its own due evidence even if no rate resolves."""
    policy_rate_column(policy)
    cutoff = as_utc(cutoff)
    owner = _OwnerRates(captures, scope=scope, allow_estimates=allow_estimates)
    curve = penalty_curve(policy)
    basis = policy.str("due.basis")
    common = {
        "curve": curve,
        "due_basis": basis,
        "cap_policy": cap_policy(policy),
        "cutoff_minute": ceil_minute(cutoff),
        "active_rate_table_id": owner.id,
        "rate_table_sha": owner.sha,
        "authority": "UNKNOWN",
        "customer_code": None,
        "minor_model": None,
        "selector": None,
        "term_id": None,
        "term_version": None,
        "contract_key": None,
        "daily_rate_text": None,
        "daily_rate_cents": None,
        "cap_cents": None,
        "accrued_floor_cents": None,
    }
    problem = None
    try:
        if curve != "LINEAR_DAILY":
            raise _Unknown("UNSUPPORTED_CURVE")
        if basis != "CS_PLANNING_PROXY":
            raise _Unknown("DUE_POLICY_UNSUPPORTED")
        revision = _single(
            _Index(_rows(captures, "econ_mapping_revision")).matches(),
            "NO_CURRENT_MAPPING_REVISION",
            "MULTIPLE_CURRENT_MAPPING_REVISIONS",
        )
        common["mapping_revision_id"] = revision["MappingRevisionId"]
        if allow_estimates and any(
            name not in captures or not captures[name].captured
            for name in ("econ_term", "econ_contract_assignment", "econ_aircraft_mapping")
        ):
            raise _Unknown("ECON_SELECTOR_UNAVAILABLE")
        scenario = _Scenario(captures, cutoff, policy)
    except _Unknown as exc:
        problem = str(exc)

    out = {}
    stations = getattr(cs_facts, "cs_facts", cs_facts)
    for line in sorted(set(lines)):
        fact = stations.get((line, "744"))
        if fact and (fact.line != line or fact.station_text != "744"):
            raise ValueError("ECONOMICS_STATION_MISMATCH")
        due = due_instant(fact, policy)[0] if basis == "CS_PLANNING_PROXY" else None
        fields = dict(
            common,
            line=line,
            cs744_unload=(fact.cs_op_unload if fact.date_mode == "RESOLVED" else fact.gate_date)
            if fact
            else None,
            due_proxy_date=fact.due_proxy if fact and due else None,
            due_minute=to_minute(due) if due else None,
        )
        reason = problem
        if not reason:
            try:
                out[line] = scenario.price(
                    fields, owner, allow_estimates, (census_models or {}).get(line)
                )
                continue
            except _Unknown as exc:
                reason = str(exc)
        status = "UNSUPPORTED" if reason in _UNSUPPORTED else "UNKNOWN"
        out[line] = AircraftEconomics(**fields, status=status, reasons=(reason,))
    return out


def build_economics(snapshot: Snapshot, policy: Policy) -> dict[int, AircraftEconomics]:
    """Return sealed results only. A new policy or feed requires a new admission."""
    if snapshot.policy_id != policy.policy_id:
        raise ValueError("POLICY_MISMATCH")
    rows = snapshot.sections.get("economics")
    if (
        rows is None
        or rows.keys() != set(snapshot.census.lines)
        or any(line != row.line for line, row in rows.items())
    ):
        raise ValueError("ECONOMICS_CENSUS_MISMATCH")
    return dict(rows)
