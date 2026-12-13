"""Exact owner-rate inputs and separately identified ASSUMED model means (D-31, D-36)."""

from __future__ import annotations

import csv
import io
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid5

from focus.codec import canonical_bytes
from focus.data.sourcetime import parse_datetime
from focus.economics.model_rates import ModelRates
from focus.policy import Policy

RATE_COLUMN = "daily_airline_economic_proxy_usd"
MODELS = {"787-8": 8, "787-9": 9, "787-10": 10}
# Permanent import namespace. JSON tuples avoid delimiter collisions in scenario keys.
_NAMESPACE = UUID("57bc3aff-34b1-55eb-8801-3e229b9b67ef")
_METHODOLOGY = f"owner airline economic proxy ({RATE_COLUMN})"


class RateFileError(ValueError):
    """Only problem codes, safe column names and ordinals are exposed."""

    def __init__(self, problems: Iterable[str] | str):
        self.problems = (problems,) if isinstance(problems, str) else tuple(problems)
        self.code = self.problems[0].split()[0]
        super().__init__("; ".join(self.problems))


@dataclass(frozen=True, slots=True)
class RateTable:
    rows: tuple[dict, ...]
    file_sha: str
    rate_column: str = RATE_COLUMN

    @property
    def operator_count(self) -> int:
        return len({r["operator"] for r in self.rows})


@dataclass(frozen=True, slots=True)
class CustomerOperatorMap:
    rows: tuple[dict, ...]
    file_sha: str


@dataclass(frozen=True, slots=True)
class AircraftKey:
    line: int
    customer_code: str
    minor_model: int


@dataclass(frozen=True, slots=True)
class UnpricedAircraft(AircraftKey):
    reason: str

    def as_dict(self) -> dict:
        return {
            "LineNumber": self.line,
            "CustomerCode": self.customer_code,
            "MinorModel": self.minor_model,
            "Reason": self.reason,
        }


type ScenarioRow = dict[str, str | int | None]
type TermRow = dict[str, str | int | None]


def _rows(data: bytes, required: tuple[str, ...], source: str):
    try:
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
        headers = reader.fieldnames or []
        problems = [
            f"RATE_FILE_COLUMN_MISSING {source}.{name}" for name in required if name not in headers
        ]
        problems.extend(
            f"RATE_FILE_COLUMN_DUPLICATE {source}.{name}"
            for name in required
            if headers.count(name) > 1
        )
        if problems:
            raise RateFileError(problems)
        for ordinal, row in enumerate(reader, 1):
            # A surplus field can shift the price (e.g. an unquoted thousands separator).
            # Extra *named* columns remain legal and are ignored.
            if None in row:
                raise RateFileError(f"RATE_FILE_INVALID {source}:{ordinal}")
            yield ordinal, tuple((row.get(key) or "").strip() for key in required)
    except (UnicodeDecodeError, csv.Error):
        raise RateFileError(f"RATE_FILE_INVALID {source}") from None


def _text(value: str, width: int) -> bool:
    return bool(value.strip()) and "\0" not in value and len(value.encode("utf-16-le")) <= 2 * width


def _rate(text: str) -> bool:
    if len(text) > 40 or not re.fullmatch(r"(?:[0-9]+(?:\.[0-9]{0,4})?|\.[0-9]{1,4})", text):
        return False
    return 0 < Decimal(text) < 10**15


def policy_rate_column(policy: Policy) -> str:
    """Only the owner-approved airline proxy and column are pricing inputs."""
    if policy.str("economics.rate_source") != "AIRLINE_ECONOMIC_PROXY":
        raise RateFileError("RATE_SOURCE_UNAPPROVED")
    column = policy.str("economics.rate_column")
    if column != RATE_COLUMN:
        raise RateFileError("RATE_COLUMN_UNAPPROVED")
    return column


def parse_rates(data: bytes, rate_column: str = RATE_COLUMN) -> RateTable:
    if rate_column != RATE_COLUMN:
        raise RateFileError("RATE_COLUMN_UNAPPROVED")
    problems = []
    seen = {}
    for i, (operator, model, rate) in _rows(data, ("operator", "minor_model", rate_column), "rates"):
        before = len(problems)
        if not _text(operator, 128):
            problems.append(f"RATE_OPERATOR_INVALID rates:{i}")
        if model not in MODELS:
            problems.append(f"RATE_MODEL_INVALID rates:{i}")
        if not _rate(rate):
            problems.append(f"RATE_VALUE_INVALID rates:{i}")
        if len(problems) != before:
            continue
        key = (operator.encode(), MODELS[model])
        if key in seen:
            if Decimal(seen[key]["daily_rate"]) != Decimal(rate):
                problems.append(f"RATE_CONFLICT rates:{i} first:{seen[key]['ordinal']}")
            continue
        seen[key] = {"operator": operator, "minor_model": model, "daily_rate": rate, "ordinal": i}
    if problems or not seen:
        raise RateFileError(problems or ["RATE_TABLE_EMPTY"])
    return RateTable(tuple(seen[key] for key in sorted(seen)), sha256(data).hexdigest(), rate_column)


def parse_customers(data: bytes) -> CustomerOperatorMap:
    seen = {}
    problems = []
    for i, (code, operator) in _rows(data, ("CustomerCode", "RateCustomer"), "customers"):
        if not _text(code, 7) or not _text(operator, 128):
            problems.append(f"CUSTOMER_CODE_INVALID customers:{i}")
            continue
        key = code.encode()
        if key in seen:
            if seen[key]["operator"] != operator:
                problems.append(f"CUSTOMER_MAP_CONFLICT customers:{i} first:{seen[key]['ordinal']}")
            continue
        seen[key] = {"customer_code": code, "operator": operator, "ordinal": i}
    if problems:
        raise RateFileError(problems)
    return CustomerOperatorMap(tuple(seen[key] for key in sorted(seen)), sha256(data).hexdigest())


def parse_aircraft(data: bytes) -> list[AircraftKey]:
    problems = []
    lines = {}
    for i, (line, code, model) in _rows(data, ("LineNumber", "CustomerCode", "MinorModel"), "aircraft"):
        before = len(problems)
        if not re.fullmatch("[0-9]{1,10}", line) or not 0 < int(line) < 2**31:
            problems.append(f"AIRCRAFT_LINE_INVALID aircraft:{i}")
        if not _text(code, 7):
            problems.append(f"CUSTOMER_CODE_INVALID aircraft:{i}")
        minor = MODELS.get(model) or {"8": 8, "9": 9, "10": 10}.get(model)
        if minor is None:
            problems.append(f"RATE_MODEL_INVALID aircraft:{i}")
        if before != len(problems):
            continue
        key = AircraftKey(int(line), code, minor)
        if lines.setdefault(key.line, key) != key:
            problems.append(f"AIRCRAFT_MAPPING_CONFLICT aircraft:{i}")
    if problems:
        raise RateFileError(problems)
    return [lines[k] for k in sorted(lines)]


parse_rate_table = parse_rates
parse_customer_map = parse_customers


def _read(path: Path, name: str) -> bytes:
    try:
        return Path(path).read_bytes()
    except OSError:
        raise RateFileError(f"RATE_FILE_UNREADABLE {name}") from None


def load_rate_table(path: Path) -> RateTable:
    return parse_rates(_read(path, "rates"))


def load_customer_map(path: Path) -> CustomerOperatorMap:
    return parse_customers(_read(path, "customers"))


def load_aircraft(path: Path) -> list[AircraftKey]:
    return parse_aircraft(_read(path, "aircraft"))


def canonical_sha(scope_key: str, rate_table: RateTable, customer_map: CustomerOperatorMap) -> str:
    """Hash parsed rows in business-key order, independent of CSV order and encoding."""

    def values(rows):
        return [{k: v for k, v in row.items() if k != "ordinal"} for row in rows]

    raw = canonical_bytes(
        {
            "scope_key": scope_key,
            "rates": values(rate_table.rows),
            "customers": values(customer_map.rows),
        }
    )
    return sha256(raw).hexdigest()


def revision_matches(rates, customers, *, scope=None) -> bool:
    """Bind every observation used in a mean to the active business-key digest.

    A constant FileSha column alone cannot detect an incomplete query result.
    Reconstruct the original parsed revision, including the customer map.
    """
    if not rates:
        return False
    head = rates[0]
    selected = head["ScopeKey"]
    if scope is not None and selected != scope:
        return False
    if any(
        r["ScopeKey"] != selected or r["RateTableId"] != head["RateTableId"]
        for r in (*rates, *customers)
    ):
        return False
    if any(
        r["FileSha"] != head["FileSha"]
        or MODELS.get(r["MinorModelText"]) != r["MinorModel"]
        or not _rate(r["DailyRateText"])
        or Decimal(r["DailyRateText"]) != Decimal(r["DailyRate"])
        for r in rates
    ):
        return False
    observations = tuple(
        {
            "operator": r["OperatorName"],
            "minor_model": r["MinorModelText"],
            "daily_rate": r["DailyRateText"],
        }
        for r in sorted(rates, key=lambda r: (r["OperatorName"].encode(), r["MinorModel"]))
    )
    codes = tuple(
        {"customer_code": r["CustomerCode"], "operator": r["OperatorName"]}
        for r in sorted(customers, key=lambda r: r["CustomerCode"].encode())
    )
    digest = canonical_sha(
        selected, RateTable(observations, head["FileSha"]), CustomerOperatorMap(codes, "")
    )
    return head["RateTableId"] == "RTB-" + digest


def _id(*parts) -> str:
    return str(uuid5(_NAMESPACE, canonical_bytes(parts).decode()))


def scenario_row(scenario_key: str, effective_from: str | datetime, owner: str) -> ScenarioRow:
    problems = []
    if not _text(scenario_key, 64):
        problems.append("SCENARIO_KEY_INVALID")
    if not _text(owner, 128):
        problems.append("OWNER_INVALID")
    try:
        instant = parse_datetime(effective_from)
        if instant.utcoffset() is None or instant.microsecond % 1000:
            raise ValueError
        timestamp = instant.astimezone(UTC).isoformat().replace("+00:00", "Z")
    except (ValueError, OverflowError):
        problems.append("EFFECTIVE_FROM_INVALID")
    if problems:
        raise RateFileError(problems)
    return {
        "ScenarioRevisionId": _id("scenario", scenario_key, 1),
        "ScenarioKey": scenario_key,
        "ScenarioRevision": 1,
        "Provenance": "ASSUMED",
        "Methodology": _METHODOLOGY,
        "OwnerSubject": owner,
        "EffectiveFromUtc": timestamp,
        "EffectiveToUtc": None,
        "Currency": "USD",
        "CapFraction": "0.0000",
        "PriorityWeight": "1.00000",
        "IsActive": 1,
    }


def _model_rates(table: RateTable) -> ModelRates:
    # Average the original operator rows once, regardless of customer mappings
    # and the number of aircraft for any one operator.
    return ModelRates((r["operator"], MODELS[r["minor_model"]], r["daily_rate"]) for r in table.rows)


def penalty_terms(
    rate_table: RateTable,
    customer_operator_map: CustomerOperatorMap,
    *,
    scenario: ScenarioRow | None = None,
    term_version: int = 1,
    include_estimates: bool = True,
    extra_customer_codes: Iterable[str] = (),
) -> list[TermRow]:
    """Prefer the exact operator and model. Use a labeled same-model estimate only for gaps."""
    if type(term_version) is not int or not 1 <= term_version < 2**63:
        raise RateFileError("TERM_VERSION_INVALID")
    if scenario is None:
        scenario = scenario_row(
            "AIRLINE-PROXY-2026-11", "2026-11-11T00:00:00Z", "program owner (D-31, 2026-11-11)"
        )
    rates = {(r["operator"], MODELS[r["minor_model"]]): r["daily_rate"] for r in rate_table.rows}
    operators = {r["customer_code"]: r["operator"] for r in customer_operator_map.rows}
    customers = set(operators)
    means = _model_rates(rate_table) if include_estimates else None
    if include_estimates:
        for code in extra_customer_codes:
            if not _text(code, 7) or code != code.strip():
                raise RateFileError("CUSTOMER_CODE_INVALID")
            customers.add(code)
    terms = []
    for code in sorted(customers):
        operator = operators.get(code)
        for model in MODELS.values():
            rate = rates.get((operator, model))
            if rate is not None:
                methodology = _METHODOLOGY
                source = f"airline_economic_proxy.csv sha256={rate_table.file_sha}; operator={operator}"
            else:
                estimate = means.estimate(model) if means is not None else None
                if estimate is None:
                    continue
                rate = estimate.usd4
                methodology = estimate.methodology
                source = estimate.reference(rate_table.file_sha)
            terms.append(
                {
                    "TermId": _id("term", scenario["ScenarioKey"], code, model, term_version),
                    "ScenarioRevisionId": scenario["ScenarioRevisionId"],
                    "SelectorType": "CUSTOMER_MODEL",
                    "SelectorLength": len(code),
                    "CustomerCode": code,
                    "MinorModel": model,
                    "LineNumber": None,
                    "ContractKey": None,
                    "OriginalSalePrice": "0.0000",
                    "DailyRate": rate,
                    "Currency": "USD",
                    "EffectiveFromUtc": scenario["EffectiveFromUtc"],
                    "EffectiveToUtc": None,
                    "Provenance": "ASSUMED",
                    "Methodology": methodology,
                    "SourceReference": source,
                    "OwnerSubject": scenario["OwnerSubject"],
                    "ApprovedBy": None,
                    "TermVersion": term_version,
                }
            )
    return terms


def unpriced_pairs(
    aircraft: Iterable[AircraftKey],
    rate_table: RateTable,
    customer_operator_map: CustomerOperatorMap,
    *,
    include_estimates: bool = True,
) -> list[UnpricedAircraft]:
    operators = {r["customer_code"]: r["operator"] for r in customer_operator_map.rows}
    prices = {(r["operator"], MODELS[r["minor_model"]]) for r in rate_table.rows}
    means = _model_rates(rate_table) if include_estimates else None
    unavailable = []
    for a in aircraft:
        operator = operators.get(a.customer_code)
        if (operator, a.minor_model) not in prices:
            if means is not None and means.estimate(a.minor_model) is not None:
                continue
            reason = "UNPRICED_OPERATOR_MODEL" if operator else "CUSTOMER_CODE_NOT_MAPPED"
            unavailable.append(UnpricedAircraft(a.line, a.customer_code, a.minor_model, reason))
    return unavailable


def _csv(columns: Iterable[str], rows: Iterable[Mapping]) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=tuple(columns), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8")


def _replace_bundle(output: Path, files: Mapping[str, bytes]) -> None:
    """Publish all four artifacts together. Leave any unrelated files alone.

    A first build uses one directory rename. Identical replays are read-only.
    On Linux an exchange can also atomically renew an existing populated bundle.
    Refuse a changed bundle on platforms without that primitive.
    """
    if output.is_symlink() or (output.exists() and not output.is_dir()):
        raise OSError("invalid output directory")
    populated = output.exists() and any(output.iterdir())
    if populated:
        if {f.name for f in output.iterdir()} != files.keys() or any(
            (output / name).is_symlink() or not (output / name).is_file() for name in files
        ):
            raise OSError("unrelated files in output")
        if all((output / name).read_bytes() == data for name, data in files.items()):
            return
    output.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(prefix=".rates-", dir=output.parent) as directory:
        staged = Path(directory)
        for name, data in files.items():
            with (staged / name).open("xb") as target:
                target.write(data)
                target.flush()
                os.fsync(target.fileno())
        if not populated:
            os.replace(staged, output)
            return
        import ctypes

        exchange = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
        if exchange is None:
            raise OSError("directory exchange unavailable")
        at_fdcwd, rename_exchange = -100, 2
        if exchange(at_fdcwd, os.fsencode(staged), at_fdcwd, os.fsencode(output), rename_exchange) != 0:
            raise OSError(ctypes.get_errno(), "directory exchange failed")


def _build(args, rate_column: str) -> dict:
    from focus.data.registry import REGISTRY

    parsed = {}
    digests = {}
    problems = []
    for name, loader in (
        ("rates", lambda b: parse_rates(b, rate_column)),
        ("customers", parse_customers),
        ("aircraft", parse_aircraft),
    ):
        try:
            raw = _read(getattr(args, name), name)
            digests[name] = sha256(raw).hexdigest()
            parsed[name] = loader(raw)
        except RateFileError as exc:
            problems.extend(exc.problems)
    try:
        scenario = scenario_row(args.scenario_key, args.effective_from, args.owner)
    except RateFileError as exc:
        problems.extend(exc.problems)
    if not re.fullmatch(r"[0-9]{1,19}", args.term_version) or not 1 <= int(args.term_version) < 2**63:
        problems.append("TERM_VERSION_INVALID")
    if problems:
        raise RateFileError(problems)
    rates, customers, aircraft = parsed["rates"], parsed["customers"], parsed["aircraft"]
    terms = penalty_terms(
        rates,
        customers,
        scenario=scenario,
        term_version=int(args.term_version),
        include_estimates=not args.exact_only,
        extra_customer_codes=(a.customer_code for a in aircraft),
    )
    unpriced = [
        r.as_dict()
        for r in unpriced_pairs(aircraft, rates, customers, include_estimates=not args.exact_only)
    ]
    estimated = [
        {k: t[k] for k in ("CustomerCode", "MinorModel", "DailyRate", "Methodology", "SourceReference")}
        for t in terms
        if t["Methodology"] != _METHODOLOGY
    ]
    counts = {
        "rates": len(rates.rows),
        "operators": rates.operator_count,
        "customers": len(customers.rows),
        "aircraft": len(aircraft),
        "terms": len(terms),
        "unpriced": len(unpriced),
    }
    files = {
        "economics_scenario.csv": _csv(scenario.keys(), [scenario]),
        "economics_term.csv": _csv(
            (key for key in REGISTRY["econ_term"].projection if key != "CreatedAtUtc"), terms
        ),
        "unpriced.csv": _csv(("LineNumber", "CustomerCode", "MinorModel", "Reason"), unpriced),
    }
    receipt = {
        "schema_version": 1,
        "input_sha256": digests,
        "counts": counts,
        "unpriced": unpriced,
        "scenario_revision_id": scenario["ScenarioRevisionId"],
        "term_version": int(args.term_version),
        "output_sha256": {name: sha256(raw).hexdigest() for name, raw in files.items()},
    }
    if not args.exact_only:
        receipt["schema_version"] = 2
        counts["estimated"] = len(estimated)
        receipt["estimated"] = estimated
    files["build_receipt.json"] = canonical_bytes(receipt) + b"\n"
    _replace_bundle(args.out, files)
    return {
        "status": "invalid" if unpriced else "ok",
        "outcome": "unpriced" if unpriced else "ok",
        "exit": 2 if unpriced else 0,
        "terms": len(terms),
        "unpriced": unpriced,
        **({"estimated": estimated} if not args.exact_only else {}),
    }


def build(argv: list[str]) -> dict:
    """The CLI supplies the envelope and maps valid partial results to exit 2."""
    from focus.commands import InvalidArguments, _Parser
    from focus.config import load_settings
    from focus.policy import load_policy

    parser = _Parser("rates build")
    for opt in ("--rates", "--aircraft", "--out"):
        parser.add_argument(opt, required=True, type=Path)
    parser.add_argument("--customers", "--customer-codes", type=Path, required=True)
    parser.add_argument("--scenario-key", required=True)
    parser.add_argument("--effective-from", required=True)
    parser.add_argument("--owner", required=True)
    parser.add_argument("--term-version", default="1")
    parser.add_argument("--exact-only", action="store_true")
    try:
        args = parser.parse_args(argv)
        cfg = load_settings()
        policy = load_policy(cfg.app_root, cfg.policy_id)
        return _build(args, policy_rate_column(policy))
    except InvalidArguments:
        return {"status": "error", "outcome": "invalid_input", "code": "INVALID_ARGUMENTS", "exit": 1}
    except RateFileError as exc:
        return {
            "status": "error",
            "outcome": "invalid_input",
            "exit": 1,
            "code": exc.code,
            "problems": exc.problems,
        }
    except OSError:
        return {"status": "error", "outcome": "write_failed", "exit": 1, "code": "RATE_OUTPUT_FAILED"}
