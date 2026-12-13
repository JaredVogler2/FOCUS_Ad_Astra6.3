"""Explicit SQL Server connections and retry policy. No drivers load on import."""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from focus.config import Settings

# Only native error numbers select public codes. Driver text can contain secrets,
# SQL values and server names. The contract test checks every named THROW in
# sql/programmability, including the separate numbers allocated in RSG-01.
_THROW_CODES = MappingProxyType(
    {
        51001: "INVALID_PIPELINE_INPUT",
        51002: "CONTENDED",
        51003: "ROLE_MISMATCH",
        51004: "INVALID_PIPELINE_INPUT",
        51005: "PAYLOAD_SHA_MISMATCH",
        51006: "IDEMPOTENCY_CONFLICT",
        51007: "CONTENDED",
        51008: "ROLE_MISMATCH",
        51009: "INVALID_PIPELINE_INPUT",
        51011: "LEASE_LOST",
        51012: "CONTENDED",
        51013: "ROLE_MISMATCH",
        51014: "ALREADY_COMPLETED",
        51015: "LEASED",
        51016: "INVALID_PIPELINE_INPUT",
        51017: "EXHAUSTED",
        51018: "CONTENDED",
        51019: "ROLE_MISMATCH",
        51020: "IDEMPOTENCY_CONFLICT",
        51021: "ROLE_MISMATCH",
        51022: "LEASE_LOST",
        51023: "CONTENDED",
        51024: "LEASED",
        51025: "BLOCKED",
        51026: "EXHAUSTED",
        51027: "ALREADY_COMPLETED",
        51028: "INVALID_PIPELINE_INPUT",
        51029: "PAYLOAD_SHA_MISMATCH",
        51030: "DOMAIN_EVENT_NOT_ALLOWED",
        51031: "INVALID_PIPELINE_INPUT",
        51032: "PAYLOAD_SHA_MISMATCH",
        51033: "IDEMPOTENCY_CONFLICT",
        51034: "LEASE_LOST",
        51035: "PAYLOAD_SHA_MISMATCH",
        51036: "SHIFT_ALREADY_PLANNED",
        51101: "SOURCE_LOCK_UNAVAILABLE",
        51102: "IDEMPOTENCY_CONFLICT",
        51103: "SOURCE_RUN_NOT_FOUND",
        51104: "SOURCE_RUN_ALREADY_COMPLETE_WITH_DIFFERENT_MANIFEST",
        51105: "ONLY_A_CAPTURING_RUN_CAN_COMPLETE",
        51106: "MANDATORY_DATASET_NOT_CAPTURED",
        51107: "CS_WINDOWS_NOT_IN_RUN",
        51108: "ONLY_A_CAPTURING_RUN_CAN_BE_REJECTED",
        51109: "SOURCE_HEAD_LOCK_UNAVAILABLE",
        51110: "SOURCE_RUN_SEALED",
        51111: "HEAD_REQUIRES_COMPLETE_RUN_OF_THIS_SCOPE",
        51112: "SOURCE_HEAD_VERSION_CONFLICT",
        51113: "SOURCE_HEAD_ONLY_MOVES_FORWARD_IN_CUTOFF_TIME",
        51130: "RATE_TABLE_PAYLOAD_MISSING",
        51131: "RATE_TABLE_FILE_SHA_MISMATCH",
        51132: "RATE_TABLE_CUSTOMER_FILE_SHA_MISMATCH",
        51133: "RATE_TABLE_ID_MISMATCH",
        51134: "RATE_TABLE_CONFLICT",
        51135: "RATE_TABLE_EMPTY",
        51136: "RATE_MODEL_INVALID",
        51137: "RATE_VALUE_INVALID",
        51138: "RATE_OPERATOR_INVALID",
        51139: "RATE_CONFLICT",
        51140: "CUSTOMER_CODE_INVALID",
        51141: "CUSTOMER_MAP_CONFLICT",
        51142: "RATE_TABLE_NOT_FOUND",
        51143: "RATE_TABLE_SCOPE_MISMATCH",
        51144: "RATE_TABLE_DECISION_REQUIRED",
        51145: "RATE_TABLE_HEAD_LOCK_UNAVAILABLE",
        51146: "RATE_TABLE_HEAD_MOVED",
        51147: "RATE_TABLE_HEAD_ONLY_MOVES_FORWARD_IN_EFFECTIVE_TIME",
        51150: "SOURCE_RUN_SEALED",
        51201: "TEAM_INFERENCE_WINDOW_INVALID",
        51202: "TEAM_INFERENCE_ALGORITHM_VERSION_MISSING",
        51203: "TEAM_INFERENCE_RUN_NOT_FOUND",
        51204: "TEAM_INFERENCE_RUN_NOT_CAPTURING",
        51205: "TEAM_INFERENCE_LOCK_UNAVAILABLE",
        51206: "TEAM_INFERENCE_PERSON_KEY_AMBIGUOUS",
        51207: "TEAM_INFERENCE_LOCAL_DATE_INVALID",
        51250: "SOURCE_RUN_SEALED",
        51301: "DURATION_PARITY_UNKNOWN_SNAPSHOT",
        51401: "COMMITMENT_OBSERVATION_REQUIRES_AN_ACCEPTED_PLAN",
        51403: "ORIGINAL_COMMITMENT_DATE_NEVER_CHANGES",
        51404: "DELIVERY_RECEIPT_REPLAYED_WITH_DIFFERENT_CONTENT",
        51405: "DELIVERY_RECEIPT_COUNT_MISMATCH",
        51406: "DELIVERY_RECEIPT_SEALED",
        51407: "DELIVERY_OBSERVATION_CONFLICT",
        51408: "DELIVERY_RECEIPT_REQUIRES_AN_ACCEPTED_PLAN",
        51420: "COMMITMENT_VERSION_MOVED",
        51500: "OBSERVATION_LOCK_UNAVAILABLE",
        51501: "REVISION_CONTENT_CONFLICT",
        51502: "HEAD_MOVED",
        51503: "OBSERVATION_HEAD_ONLY_MOVES_FORWARD_IN_AS_OF_TIME",
        51504: "RECEIPTS_INCOMPLETE",
        51505: "PAYLOAD_SHA_MISMATCH",
        51506: "SUPERSEDED_EVENT_NOT_FOUND",
        51507: "PAYLOAD_SHA_MISMATCH",
        51508: "PAYLOAD_SHA_MISMATCH",
        51509: "PAYLOAD_SHA_MISMATCH",
        51510: "REVISION_CONTENT_CONFLICT",
        51511: "SUPERSEDED_CLAIM_NOT_FOUND",
        51512: "UNIT_NOT_IN_GOAL",
        51513: "CLAIM_UNITS_REQUIRED",
        51514: "PAYLOAD_SHA_MISMATCH",
        51515: "PAYLOAD_SHA_MISMATCH",
        51519: "PAYLOAD_SHA_MISMATCH",
        51520: "REVISION_CONTENT_CONFLICT",
        51521: "CLAIMS_ACROSS_GOALS",
        51522: "SELF_REVIEW",
        51523: "CLAIM_NOT_EFFECTIVE",
        51524: "PLAN_CHURN_SEPARATE_REVIEW",
        51525: "APPROVAL_UNITS_INVALID",
        51526: "UNIT_NOT_IN_REVIEWED_CLAIMS",
        51527: "EXCEPTION_NOT_FLAGGED",
        51528: "SUPERSEDED_DECISION_NOT_FOUND",
        51529: "DECISION_ALREADY_SUPERSEDED",
        51530: "REVISION_CONTENT_CONFLICT",
        51531: "SHIFT_NOT_STARTED",
        51532: "SHIFT_ENDED",
        51533: "ALREADY_IN_GOAL",
        51534: "ALREADY_AMENDED",
        51535: "GOAL_NOT_FOUND",
        51536: "PAYLOAD_SHA_MISMATCH",
        51601: "READBACK_RECEIPT_REQUIRES_STAGER",
        51602: "VALIDATION_ID_REUSED_WITH_DIFFERENT_CONTENT",
        51603: "VIOLATION_COUNT_MISMATCH",
        51604: "CANDIDATE_NOT_FOUND",
        51605: "PURPOSE_NOT_PUBLISHABLE",
        51606: "NO_VALID_FINAL_VALIDATION_FOR_THESE_BYTES",
        51607: "NO_VALID_DETACHED_VALIDATION_FOR_THESE_BYTES",
        51608: "PLAN_ID_REUSED_WITH_DIFFERENT_CONTENT",
        51609: "SIGNATURE_DOMAIN_INVALID",
        51610: "STAGE_IDEMPOTENCY_CONFLICT",
        51611: "STAGE_PAYLOAD_SHA_MISMATCH",
        51612: "TEST_KEY_CANNOT_ACCEPT_LIVE_EXECUTABLE_PLAN",
        51613: "GOALS_ARE_FROZEN_ONLY_FROM_EXECUTABLE_PLANS",
        51614: "GOAL_UNIT_COUNT_MISMATCH",
        51615: "PLAN_NOT_ACCEPTED",
        51616: "PROJECTION_MANIFEST_MISSING_OR_MISMATCHED",
        51617: "READ_MODEL_ROW_COUNTS_DO_NOT_MATCH_THE_MANIFEST",
        51618: "PLAN_HEAD_ONLY_MOVES_FORWARD_IN_ACCEPTANCE_TIME",
        51620: "PUBLICATION_LOCK_UNAVAILABLE",
        51621: "NO_STAGE_WITH_EXACTLY_THESE_BYTES",
        51622: "NO_CLEAN_READBACK_VALIDATION_FOR_THESE_BYTES",
        51623: "PLAN_HEAD_MOVED",
        51624: "PUBLICATION_LOCK_UNAVAILABLE",
        51701: "SCENARIO_BASE_SNAPSHOT_NOT_FOUND",
        51702: "SCENARIO_SNAPSHOT_SHA_MISMATCH",
        51703: "SCENARIO_SNAPSHOT_ID_REUSED_WITH_DIFFERENT_CONTENT",
        51800: "EVALUATION_SERIES_LOCK_UNAVAILABLE",
        51801: "HEAD_MOVED",
        51802: "REVISION_SEQUENCE",
        51803: "PAYLOAD_SHA_MISMATCH",
        51804: "EVIDENCE_SHA_MISMATCH",
        51805: "EVALUATION_ID_CONFLICT",
        51807: "KEEP_DAYS_TOO_SHORT",
        51808: "ROW_FOR_AGGREGATE",
        51809: "ROW_REQUIRED",
        51810: "ROW_EVALUATION_MISMATCH",
        51812: "JOB_RECORD_DOES_NOT_ADD_UP",
        51813: "TEAM_SHIFT_ROW_INVALID",
        51901: "READ_MODEL_RETENTION_TOO_SHORT",
        51902: "RETENTION_LOCK_UNAVAILABLE",
        51903: "SNAPSHOT_PROJECTION_RETENTION_TOO_SHORT",
        51904: "RETENTION_LOCK_UNAVAILABLE",
        51905: "RETENTION_LOCK_UNAVAILABLE",
        51906: "TWIN_RETENTION_TOO_SHORT",
        51907: "READ_MODEL_GRACE_INVALID",
        51908: "RETENTION_SCOPE_REQUIRED",
        51909: "RETENTION_ID_REUSED",
        52001: "GRIDIRON_LOCK_UNAVAILABLE",
        52002: "GRIDIRON_LEAGUE_UNKNOWN",
        52003: "GRIDIRON_VERSION_CONFLICT",
        52004: "GRIDIRON_FRANCHISE_IDENTITY_IMMUTABLE",
        52005: "GRIDIRON_LOCK_UNAVAILABLE",
        52006: "GRIDIRON_LOCK_UNAVAILABLE",
        52007: "GRIDIRON_LOCK_UNAVAILABLE",
        52008: "GRIDIRON_LOCK_UNAVAILABLE",
        52009: "GRIDIRON_LOCK_UNAVAILABLE",
        52010: "GRIDIRON_IDEMPOTENCY_CONFLICT",
        52011: "GRIDIRON_ROSTER_SCOPE",
        52012: "GRIDIRON_ROSTER_AVATAR_RECEIPT",
        52013: "TEAM_MEMBERSHIP_UNVERIFIED",
        52014: "GRIDIRON_NOT_OPTED_IN",
        52015: "GRIDIRON_ROSTER_OVERLAP",
        52016: "GRIDIRON_ROSTER_UNKNOWN",
        52017: "GRIDIRON_ROSTER_ALREADY_ENDED",
        52018: "GRIDIRON_ROSTER_END_INVALID",
        52019: "GRIDIRON_WEEK_UNKNOWN",
        52020: "GRIDIRON_VERSION_CONFLICT",
        52021: "GRIDIRON_ILLEGAL_TRANSITION",
        52022: "GRIDIRON_WEEK_NOT_STARTED",
        52023: "GRIDIRON_EVIDENCE_CUTOFF_NOT_REACHED",
        52024: "GRIDIRON_RATING_RUN_INVALID",
        52025: "GRIDIRON_RESULTS_INCOMPLETE",
        52026: "GRIDIRON_STANDINGS_MISSING",
        52027: "GRIDIRON_REVISION_TOO_EARLY",
        52028: "GRIDIRON_REVISION_INVALID",
        52029: "GRIDIRON_REVISION_REASON_REQUIRED",
        52030: "GRIDIRON_LOCK_UNAVAILABLE",
        52031: "GRIDIRON_RESULT_UNKNOWN",
        52032: "GRIDIRON_RESULT_RUN_WEEK_MISMATCH",
        52033: "GRIDIRON_LINEUP_INCOMPLETE",
        52034: "GRIDIRON_LINEUP_FOREIGN_FRANCHISE",
        52035: "GRIDIRON_LINEUP_NOT_ROSTERED",
        52036: "GRIDIRON_SQUAD_MIXED",
        52037: "GRIDIRON_PLAY_LOG_GAP",
        52038: "GRIDIRON_SCORE_MISMATCH",
        52039: "GRIDIRON_FINAL_PLAY_MISMATCH",
        52040: "GRIDIRON_WINNER_INCONSISTENT",
        52041: "GRIDIRON_BOX_SCORE_MISSING",
        52042: "GRIDIRON_RETENTION_TOO_SHORT",
        52043: "GRIDIRON_RETENTION_TOO_SHORT",
        52044: "GRIDIRON_PLAYER_UNKNOWN",
        52045: "GRIDIRON_ERASE_AVATAR",
        52046: "GRIDIRON_WEEK_UNKNOWN",
        52047: "GRIDIRON_VERSION_CONFLICT",
    }
)

_PERMISSION = frozenset({229, 230, 262, 297, 300, 916, 18452, 18456})
# Deadlock, lock timeout, dropped connections, throttling and service failover.
_TRANSIENT = frozenset({1205, 1222, 10053, 10054, 10060, 20003, 20006, 40197, 40501, 40613})
_TRANSIENT_STATES = frozenset({"08S01", "40001", "HYT00", "HYT01"})


class SqlError(Exception):
    """Sanitized store failure with a native SQL Server number when available."""

    def __init__(self, code: str, number: int | None = None):
        self.code = code
        self.number = number
        self.transient = code == "SQL_UNAVAILABLE" and number in _TRANSIENT
        super().__init__(code if number is None else f"{code} ({number})")


def sql_error(exc: Exception) -> SqlError:
    """Normalize pymssql (including nested login failures) and pyodbc diagnostics."""
    if isinstance(exc, SqlError):
        return exc

    number = None
    state = None
    first = exc.args[0] if exc.args else None
    if isinstance(first, tuple) and first:
        first = first[0]
    if type(first) is int:
        number = first
    elif isinstance(first, str) and re.fullmatch("[A-Z0-9]{5}", first):
        state = first
        if len(exc.args) > 1 and isinstance(exc.args[1], str):
            # ODBC appends "(native number) (function)" to the first diagnostic.
            match = re.search(r"\((-?\d{1,10})\)(?: \(SQL\w+\))?\s*(?:;|$)", exc.args[1])
            if match:
                number = int(match[1])

    if number in _PERMISSION or state == "28000":
        return SqlError("SQL_PERMISSION_DENIED", number)
    error = SqlError(_THROW_CODES.get(number, "SQL_UNAVAILABLE"), number)
    if number in (None, 0) and state in _TRANSIENT_STATES:
        error.transient = True
    return error


def retry_sql[T](
    operation: Callable[[], T],
    *,
    idempotent: bool,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Retry only a complete idempotent operation raising a transient SqlError.

    The operation owns transaction cleanup and reconnects on each attempt.
    """
    delays = iter((0.1, 0.2))
    while True:
        try:
            return operation()
        except SqlError as error:
            delay = next(delays, None)
            if idempotent is not True or not error.transient or delay is None:
                raise
        sleep(delay)


def _pymssql(settings: Settings, *, autocommit: bool) -> Any:
    # pymssql 2.4.7 exposes require, not strict. The FreeTDS trust profile
    # still needs independent CA and wrong-hostname tests on the target runner.
    # Until then only an explicitly trusted disposable server is permitted.
    if (
        settings.mode != "fixture"
        or not settings.sql_trust_server_certificate
        or settings.sql_auth != "sql"
    ):
        raise SqlError("SQL_UNAVAILABLE")
    import pymssql

    return pymssql.connect(
        server=settings.sql_host,
        port=str(settings.sql_port),
        database=settings.sql_database,
        user=settings.sql_user,
        password=settings.sql_password.reveal(),
        encryption="require" if settings.sql_encrypt else "off",
        login_timeout=settings.sql_login_timeout_seconds,
        timeout=settings.sql_read_timeout_seconds,
        autocommit=autocommit,
    )


def _quote(value: str) -> str:
    """Escape a single ODBC attribute, including embedded semicolons and braces."""
    return "{" + value.replace("}", "}}") + "}"


def _odbc(settings: Settings) -> Any:
    import pyodbc

    server = f"tcp:{settings.sql_host},{settings.sql_port}"
    attributes = (
        f"DRIVER={_quote(settings.sql_odbc_driver)};"
        f"SERVER={_quote(server)};"
        f"DATABASE={_quote(settings.sql_database)};"
        f"Encrypt={'yes' if settings.sql_encrypt else 'no'};"
        f"TrustServerCertificate={'yes' if settings.sql_trust_server_certificate else 'no'};"
    )
    match settings.sql_auth:
        case "sql":
            attributes += (
                f"UID={_quote(settings.sql_user)};PWD={_quote(settings.sql_password.reveal())};"
            )
        case "integrated":
            attributes += "Trusted_Connection=yes;"
        case "entra":
            attributes += "Authentication=ActiveDirectoryIntegrated;"
        case _:
            raise SqlError("SQL_UNAVAILABLE")

    connection = pyodbc.connect(
        attributes, timeout=settings.sql_login_timeout_seconds, autocommit=False
    )
    try:
        connection.timeout = settings.sql_read_timeout_seconds
    except Exception:
        connection.close()
        raise
    return connection


@dataclass(frozen=True, slots=True)
class SqlConnectionFactory:
    settings: Settings

    def connect(self) -> Any:
        """Return a raw transactional DB-API connection. The caller owns close."""
        return self._connect(source_reader=False)

    def connect_reader(self) -> Any:
        """New pymssql reader. The source reader starts its own explicit SNAPSHOT.

        Never change autocommit on an existing session. Doing so can end
        someone else's transaction. Keep the same TLS and timeout checks.
        """
        if self.settings.sql_driver != "pymssql":
            raise SqlError("SQL_DRIVER_UNSUPPORTED")
        return self._connect(source_reader=True)

    def _connect(self, *, source_reader: bool) -> Any:
        settings = self.settings
        if (
            not settings.sql_configured
            or not 1 <= settings.sql_login_timeout_seconds <= 600
            or not 1 <= settings.sql_read_timeout_seconds <= 3600
            or (
                settings.mode != "fixture"
                and (not settings.sql_encrypt or settings.sql_trust_server_certificate)
            )
            or any(
                "\0" in value
                for value in (
                    settings.sql_host,
                    settings.sql_odbc_driver,
                    settings.sql_database,
                    settings.sql_user or "",
                    settings.sql_password.reveal() if settings.sql_password else "",
                )
            )
        ):
            raise SqlError("SQL_UNAVAILABLE")

        try:
            if settings.sql_driver == "pymssql":
                return _pymssql(settings, autocommit=source_reader)
            if settings.sql_driver == "pyodbc":
                return _odbc(settings)
            raise SqlError("SQL_UNAVAILABLE")
        except Exception as exc:  # noqa: BLE001 - redact every driver and import failure
            failure = sql_error(exc)
        # Raise outside the handler to discard the original exception context.
        raise failure
