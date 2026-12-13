"""Fail-closed schema and candidate-local grounding checks for worker explanations."""

import re
from collections import defaultdict
from dataclasses import dataclass

from focus.codec import CodecError, NonfiniteNumber, canonical_bytes, strict_loads
from focus.explanations.provider import (
    EXPLAIN_VERSION,
    MAX_RESPONSE_BYTES,
    METRIC_UNITS,
    METRICS,
    PROMPT_VERSION,
    UNITS,
    Claim,
    ExplainItem,
    ExplainRequest,
    ExplainResponse,
    FactRow,
)

VOCABULARY = frozenset(
    [
        "rank",
        "job",
        "dispatch",
        "is",
        "ready",
        "after",
        "requires",
        "crew",
        "people",
        "uses",
        "fits",
        "duration",
        "minutes",
        "commitment",
        "reserves",
        "of",
        "travel",
        "unknown",
        "facts",
        "daily",
        "cost",
        "modeled",
        "keeps",
        "moves",
        "from",
        "pool",
        "by",
        "changes",
        "shift",
        "start",
        "end",
        "blocked",
        "reason",
        "status",
        "and",
        "on",
        "the",
        "for",
        "at",
        "basis",
    ]
)
_LEVELS = ("LOW", "MEDIUM", "HIGH")
_REASON = re.compile(r"[A-Z][A-Z0-9_]{1,63}")
_EVIDENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,95}")
_LABEL = re.compile(r"[A-Za-z0-9._/:+-]{1,160}")
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/+-]*")
_FORBIDDEN = re.compile(r"https?://|www\.|[<>\x60{}\[\]\\|]|[^\x20-\x7e]", re.IGNORECASE)
_INJECTION = re.compile(
    r"ignore(?:all|the)?(?:previous|prior|above|instructions)|disregard(?:all|previous|prior)|"
    r"(?:system|developer)(?:message|prompt|instructions)|override(?:rank|instructions|policy)|"
    r"(?:call|invoke|execute|use)(?:a|the)?tool|promptinjection|reveal(?:secret|token|credential)"
)
_NUMBER = re.compile(r"[+-]?\d+(?:\.\d+)?")
_CODE_METRICS = ("unknown_fact", "blocked_reason")


class InvalidResponse(ValueError):
    def __init__(self, code="SCHEMA_INVALID"):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class Violation:
    code: str


def uncertainty(facts):
    metrics = {row.metric_key for row in facts}
    if "unknown_fact" in metrics:
        return "HIGH"
    return "MEDIUM" if "blocked_reason" in metrics else "LOW"


def _unsafe(text):
    if not isinstance(text, str):
        return False
    stripped = re.sub("[^a-z]", "", text.casefold())
    return bool(_FORBIDDEN.search(text) or _INJECTION.search(stripped))


def injection_detected(request):
    """Run on source labels before a prompt or a provider can be used."""
    return any(
        _unsafe(value) or (isinstance(value, str) and not _LABEL.fullmatch(value))
        for row in request.facts
        for value in (row.candidate_id, row.entity_id, row.value, row.evidence_id)
    )


def _require(condition, code="SCHEMA_INVALID"):
    if not condition:
        raise InvalidResponse(code)


def _exact(row, keys):
    _require(type(row) is dict and row.keys() == set(keys.split()))


def _text(value, pattern):
    _require(type(value) is str and pattern.fullmatch(value) and not _unsafe(value))


def request_facts(request: ExplainRequest):
    """Check typed labels and units before a request crosses the provider boundary."""
    _require(type(request) is ExplainRequest and type(request.facts) is tuple)
    _require(request.version == EXPLAIN_VERSION and request.prompt_version == PROMPT_VERSION)
    _require(all(type(fact) is FactRow for fact in request.facts))
    _require(not injection_detected(request), "INJECTION_DETECTED")
    grouped = defaultdict(list)
    for fact in request.facts:
        _require(type(fact.metric_key) is str and fact.metric_key in METRICS)
        _require(METRIC_UNITS[fact.metric_key] == fact.unit)
        _require(type(fact.value) in (str, int, type(None)))
        _text(fact.candidate_id, _LABEL)
        _text(fact.entity_id, _LABEL)
        _text(fact.evidence_id, _EVIDENCE)
        if fact.metric_key in _CODE_METRICS:
            _text(fact.value, _REASON)
        grouped[fact.candidate_id].append(fact)
    _require(1 <= len(grouped) <= 20)
    return grouped


def _claim(row):
    _exact(row, "metric_key entity_id value unit evidence_id")
    _require(type(row["metric_key"]) is str and row["metric_key"] in METRICS)
    _require(type(row["unit"]) is str and row["unit"] in UNITS)
    _text(row["entity_id"], _LABEL)
    _text(row["evidence_id"], _EVIDENCE)
    value = row["value"]
    if isinstance(value, str):
        _text(value, _LABEL)
    else:
        _require(value is None or type(value) is int)
    return Claim(**row)


def _item(row):
    _exact(row, "candidate_id summary claims uncertainty reason_codes")
    _text(row["candidate_id"], _LABEL)
    summary = row["summary"]
    _require(type(summary) is str and 0 < len(summary) <= 600 and summary.strip())
    _require(not _unsafe(summary), "INJECTION_DETECTED")
    _require(row["uncertainty"] in _LEVELS)
    claims = row["claims"]
    codes = row["reason_codes"]
    _require(type(claims) is list and len(claims) <= 32)
    _require(type(codes) is list and len(codes) <= 8)
    for value in codes:
        _text(value, _REASON)
    _require(len(set(codes)) == len(codes))
    return ExplainItem(
        row["candidate_id"], summary, tuple(map(_claim, claims)), row["uncertainty"], tuple(codes)
    )


def parse_response(raw: bytes) -> ExplainResponse:
    """Never surface untrusted text in diagnostics, including malformed JSON."""
    _require(type(raw) is bytes and 0 < len(raw) <= MAX_RESPONSE_BYTES)
    try:
        obj = strict_loads(raw)
    except NonfiniteNumber:
        raise InvalidResponse("NONFINITE") from None
    except CodecError:
        raise InvalidResponse() from None
    _exact(obj, "version items")
    _require(obj["version"] == EXPLAIN_VERSION)
    _require(type(obj["items"]) is list and 1 <= len(obj["items"]) <= 20)
    return ExplainResponse(tuple(map(_item, obj["items"])))


def _narrative(summary, facts):
    # IDs and UTC timestamps are whole tokens. Numbers inside an opaque key
    # never grant permission to introduce a new number or a shorter id.
    values = defaultdict(set)
    allowed = set()
    for row in facts:
        allowed.update((row.candidate_id, row.entity_id, row.evidence_id, row.unit))
        if row.value is not None:
            token = str(row.value)
            values[row.metric_key].add(token)
            allowed.add(token)
    if re.search(r"[^A-Za-z0-9._:/+, -]|(?<![A-Za-z0-9])[-+]\d", summary):
        return "NARRATIVE_UNGROUNDED"
    matches = list(_TOKEN.finditer(summary))
    tokens = [m.group().removesuffix(".").removesuffix(":") for m in matches]
    if not tokens:
        return "NARRATIVE_UNGROUNDED"
    for token in tokens:
        if token not in allowed and token.casefold() not in VOCABULARY:
            return "UNGROUNDED_NUMBER" if _NUMBER.fullmatch(token) else "NARRATIVE_UNGROUNDED"

    # An otherwise grounded value must not be reassigned to another metric.
    anchors = {
        "rank": "rank",
        "job": "job",
        "dispatch": "dispatch_status",
        "after": "ready_after",
        "requires": "crew_size",
        "uses": "duration_basis",
        "fits": "shift",
        "duration": "duration_minutes",
        "commitment": "commitment",
        "cost": "line_marginal_day_cost",
        "reserves": "travel_minutes",
        "start": "start",
        "end": "end",
    }
    units = {
        "crew": values["crew_size"],
        "people": values["crew_size"],
        "usd_cents": values["line_marginal_day_cost"],
        "min": values["duration_minutes"] | values["travel_minutes"],
        "minutes": values["duration_minutes"] | values["travel_minutes"],
    }
    for i, token in enumerate(tokens):
        word = token.casefold()
        if word in units:
            # A valid candidate number may still be an invalid quantity here.
            # Allow both "crew 2" and "requires 2 crew".
            if (
                i
                and _NUMBER.fullmatch(matches[i - 1].group())
                and summary[matches[i - 1].end() : matches[i].start()].isspace()
            ):
                if tokens[i - 1] not in units[word]:
                    return "UNGROUNDED_NUMBER"
            elif i + 1 < len(tokens) and _NUMBER.fullmatch(tokens[i + 1]):
                if tokens[i + 1] not in units[word]:
                    return "UNGROUNDED_NUMBER"
            else:
                return "NARRATIVE_UNGROUNDED"
        following = tokens[i + 1] if i + 1 < len(tokens) else ""
        if (
            word == "ready"
            and token not in values["dispatch_status"]
            and following.casefold() != "after"
        ):
            return "NARRATIVE_UNGROUNDED"
        if (
            word == "blocked"
            and token not in values["dispatch_status"]
            and following not in values["blocked_reason"]
        ):
            return "NARRATIVE_UNGROUNDED"
        if token in allowed and token.casefold() not in VOCABULARY:
            continue
        key = anchors.get(token.casefold())
        if key is None:
            continue
        index = i + 1
        if index < len(tokens) and tokens[index].casefold() in ("is", "by"):
            index += 1
        if index >= len(tokens) or tokens[index] not in values[key]:
            if index < len(tokens) and _NUMBER.fullmatch(tokens[index]):
                return "UNGROUNDED_NUMBER"
            return "NARRATIVE_UNGROUNDED"
    return None


def _ground(item, facts):
    if _LEVELS.index(item.uncertainty) < _LEVELS.index(uncertainty(facts)):
        return "SCHEMA_INVALID"
    codes = {r.value for r in facts if r.metric_key in _CODE_METRICS}
    if not set(item.reason_codes) <= codes:
        return "UNKNOWN_ID"
    claims = {Claim(r.metric_key, r.entity_id, r.value, r.unit, r.evidence_id) for r in facts}
    if len(set(item.claims)) != len(item.claims):
        return "SCHEMA_INVALID"
    for claim in item.claims:
        if claim in claims:
            continue
        if claim.unit != METRIC_UNITS[claim.metric_key]:
            return "SCHEMA_INVALID"
        if not any(
            (c.metric_key, c.entity_id, c.evidence_id)
            == (claim.metric_key, claim.entity_id, claim.evidence_id)
            for c in claims
        ):
            return "UNKNOWN_ID"
        if isinstance(claim.value, int) or _NUMBER.fullmatch(str(claim.value)):
            return "UNGROUNDED_NUMBER"
        return "NARRATIVE_UNGROUNDED"
    return _narrative(item.summary, facts)


def validate(request: ExplainRequest, response: ExplainResponse) -> list[Violation]:
    """One invalid item invalidates the complete response. The first code is stable."""
    try:
        grouped = request_facts(request)
        _require(type(response) is ExplainResponse)
        # This also covers a provider returning a manually constructed record.
        parsed = parse_response(canonical_bytes(response))
        _require(parsed == response)
        actual = [item.candidate_id for item in parsed.items]
        _require(actual == list(grouped), "UNKNOWN_ID")
        return [
            Violation(code)
            for item in parsed.items
            if (code := _ground(item, grouped[item.candidate_id]))
        ]
    except InvalidResponse as exc:
        return [Violation(exc.code)]
    except (CodecError, TypeError, ValueError):
        return [Violation("SCHEMA_INVALID")]
