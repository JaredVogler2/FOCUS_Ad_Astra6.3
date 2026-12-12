"""Domain failures and documented outcomes of the pure rule interfaces.

Codes retain the spelling used in payloads. The namespace identifies which
contract owns the meaning of a code. A failure has no decision status and
cannot be used to grant permission. Add outcomes alongside each new rule.
"""

from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from .codec import CodecError, Record
from .contracts.runs import EvidenceRef

DecisionStatus = Literal["allowed", "denied", "unknown"]


@dataclass(frozen=True, slots=True)
class Reason:
    namespace: str
    description: str
    status: DecisionStatus | None = None


REASONS = MappingProxyType(
    {
        # Stage 02 section 8, with the G01 identity names (P02-30).
        "INVALID_MONEY": Reason("money", "The dollar value is not an exact decimal string."),
        "MONEY_OUT_OF_RANGE": Reason("money", "The amount exceeds the supported source precision."),
        "DISPLAY_OUT_OF_RANGE": Reason("money", "The amount exceeds the display precision."),
        "DST_GAP_UNRESOLVED": Reason("time", "The local clock time has no resolved UTC instant."),
        "NAIVE_DATETIME": Reason("time", "An instant has no UTC offset."),
        "INTERVAL_EMPTY_OR_REVERSED": Reason("time", "The interval end must be after its start."),
        "INVALID_JSON": Reason("codec", "The input is not a valid UTF-8 JSON value."),
        "INVALID_UNICODE": Reason("codec", "Text cannot be encoded as UTF-8."),
        "INVALID_FRACTION": Reason(
            "codec", "A rational must be reduced and have a positive denominator."
        ),
        "MISSING_FIELD": Reason("codec", "A required member is absent from the input."),
        "MUTABLE_RECORD": Reason("codec", "A domain record cannot be mutable."),
        "DUPLICATE_ITEM": Reason("codec", "A set contains a repeated member."),
        "INVALID_DATE": Reason("codec", "A date does not match the calendar date format."),
        "INVALID_DATETIME": Reason("codec", "An instant is not a valid UTC timestamp."),
        "INVALID_DECIMAL": Reason("codec", "The text does not encode an exact decimal value."),
        "NON_STRING_KEY": Reason("codec", "A JSON object member name must be a string."),
        "TYPE_MISMATCH": Reason("codec", "The value does not match the declared field type."),
        "UNSUPPORTED_TYPE": Reason("codec", "No canonical encoding is defined for the provided type."),
        "DUPLICATE_SCHEMA": Reason("codec", "The schema and version have already been registered."),
        "NONFINITE_NUMBER": Reason("codec", "An exact number cannot be NaN or infinite."),
        "FLOAT_NOT_ALLOWED": Reason(
            "codec", "A floating-point number cannot represent an exact quantity."
        ),
        "DUPLICATE_JSON_KEY": Reason("codec", "An object contains a repeated member name."),
        "UNKNOWN_FIELD": Reason("codec", "A field is absent from the declared schema."),
        "SCHEMA_VERSION_UNSUPPORTED": Reason("codec", "The selected schema version is unavailable."),
        "IDENTITY_COLLISION": Reason(
            "identity", "Different identities produced the same transport ID."
        ),
        "REVISION_CONFLICT": Reason("identity", "The source supplies conflicting revision evidence."),
        "UNKNOWN_ID_PREFIX": Reason("identity", "The transport ID prefix is unregistered."),
        "NATIVE_KEY_ALTERED": Reason("identity", "Native source text was changed."),
        "UNKNOWN_REASON_CODE": Reason("decision", "The decision code is unregistered."),
        "REASON_STATUS_MISMATCH": Reason("decision", "The code cannot express this decision status."),
        # R08.12, calendar decisions in stage 10 section 8, dispatch in stage 19.
        "AFFIRMATIVELY_NONE": Reason(
            "eligibility", "Evidence confirms no certificate is required.", "allowed"
        ),
        "CERT_BUNDLE_HELD": Reason(
            "eligibility", "The person meets every group for the full interval.", "allowed"
        ),
        "CERT_BUNDLE_NOT_HELD": Reason(
            "eligibility", "The person lacks full coverage in a group.", "denied"
        ),
        "REQUIREMENTS_UNKNOWN": Reason(
            "eligibility", "Certificate requirements are unresolved.", "unknown"
        ),
        "WORKDAY": Reason("calendar", "The line is working on the shift start date.", "allowed"),
        "S3_EXCEPTION": Reason("calendar", "Third shift leads into a working date.", "allowed"),
        "NONWORKING_DAY": Reason("calendar", "The line is off on the shift date.", "denied"),
        "S3_NONWORKING": Reason("calendar", "Both dates of third shift are nonworking.", "denied"),
        "CALENDAR_DATE_UNKNOWN": Reason(
            "calendar", "The shift start date has no known status.", "unknown"
        ),
        "S3_NEXT_DAY_UNKNOWN": Reason("calendar", "The next date has no known status.", "unknown"),
        "CALENDAR_MISSING": Reason("calendar", "The line has no admitted calendar.", "unknown"),
        "CALENDAR_CONFLICT": Reason(
            "calendar", "The line has conflicting calendar evidence.", "unknown"
        ),
        "DISPATCH_OK": Reason("dispatch", "All current dispatch checks allow the action.", "allowed"),
    }
)


@dataclass(frozen=True, slots=True)
class RuleDecision(Record):
    code: str
    status: DecisionStatus
    reason: str
    evidence: tuple[EvidenceRef, ...]

    def __post_init__(self) -> None:
        Record.__post_init__(self)
        definition = REASONS.get(self.code)
        if definition is None:
            raise CodecError("UNKNOWN_REASON_CODE")
        if definition.status != self.status:
            raise CodecError("REASON_STATUS_MISMATCH")
