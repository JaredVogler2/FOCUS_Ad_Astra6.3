"""Shared read and command response contract (reference 11 §5)."""

import re

READY = "ready"
UNKNOWN = "unknown"
BLOCKED = "blocked"
STALE = "stale"
EMPTY = "empty"
STATUSES = frozenset({READY, UNKNOWN, BLOCKED, STALE, EMPTY})


class ApiError(Exception):
    """An HTTP failure with a caller-safe explanation and stable code."""

    def __init__(self, code: str, message: str, http_status: int):
        self.code = code
        self.message = message
        self.http_status = http_status
        super().__init__(code)


def error_body(err: ApiError, request_id: str) -> dict:
    message = "An internal error occurred." if err.http_status == 500 else err.message
    return {"error": {"code": err.code, "message": message, "request_id": request_id}}


def reason(code: str, message: str, next_action: str, facts=None) -> dict:
    return {
        "code": code,
        "message": message,
        "next_action": next_action,
        "facts": {} if facts is None else dict(facts),
    }


def envelope(ctx, data, *, status=READY, reasons=(), **fields) -> dict:
    """Keep missing provenance unknown. Never show a failed plan projection."""
    if status not in STATUSES:
        raise ValueError("INVALID_RESPONSE_STATUS")
    result = dict.fromkeys(
        (
            "source_run_id",
            "plan_id",
            "policy_id",
            "evaluation_id",
            "as_of_utc",
            "purpose",
            "coverage",
            "manifest",
            "next_cursor",
        )
    )
    if fields.keys() - result.keys():
        raise ValueError("UNKNOWN_ENVELOPE_FIELD")
    result.update(fields)
    messages = list(reasons)
    if result["plan_id"] is not None:
        manifest = result["manifest"] or {}
        digest = manifest.get("plan_projection_manifest_sha")
        purged = any(item["code"] == "READ_MODEL_PURGED" for item in messages)
        if purged or not (
            manifest.get("verified") is True
            and isinstance(digest, str)
            and re.fullmatch("[0-9a-f]{64}", digest)
        ):
            data = {}
            result.update(
                coverage=None,
                next_cursor=None,
                manifest={
                    "plan_projection_manifest_sha": digest,
                    "verified": False,
                },
            )
            status = UNKNOWN if purged else BLOCKED
            if not purged and not any(item["code"] == "READ_MODEL_NOT_VERIFIED" for item in messages):
                messages.append(
                    reason(
                        "READ_MODEL_NOT_VERIFIED",
                        "The plan display could not be verified.",
                        "Request verification of the published plan.",
                    )
                )
    return {"schema_version": 1, "status": status, **result, "data": data, "reasons": messages}
