import pytest

from focus.web.envelope import ApiError, envelope, error_body, reason

PLAN = "PLN-" + "1" * 64
SHA = "2" * 64


def test_unknown_does_not_invent_evidence_and_empty_is_distinct():
    details = reason("NO_SOURCE_RUN", "No source run is available.", "Check the source worker.")
    body = envelope(None, {"work": None}, status="unknown", reasons=[details])
    assert body == {
        "schema_version": 1,
        "status": "unknown",
        "source_run_id": None,
        "plan_id": None,
        "policy_id": None,
        "evaluation_id": None,
        "as_of_utc": None,
        "purpose": None,
        "coverage": None,
        "manifest": None,
        "data": {"work": None},
        "next_cursor": None,
        "reasons": [
            {
                "code": "NO_SOURCE_RUN",
                "message": "No source run is available.",
                "next_action": "Check the source worker.",
                "facts": {},
            }
        ],
    }
    empty = envelope(None, {"work": []}, status="empty", coverage={"admitted": 0})
    assert empty["coverage"]["admitted"] == 0
    assert empty["data"]["work"] == []
    assert not empty["reasons"]


@pytest.mark.parametrize(
    "manifest",
    [
        None,
        {},
        {"verified": False, "plan_projection_manifest_sha": SHA},
        {"verified": 1, "plan_projection_manifest_sha": SHA},
        {"verified": True, "plan_projection_manifest_sha": "invalid"},
    ],
)
def test_unverified_plan_never_exposes_details(manifest):
    body = envelope(
        None,
        {"work": ["private"]},
        plan_id=PLAN,
        manifest=manifest,
        coverage={"admitted": 3},
        next_cursor="private",
    )
    assert body["status"] == "blocked"
    assert body["reasons"][0]["code"] == "READ_MODEL_NOT_VERIFIED"
    assert body["data"] == {}
    assert body["coverage"] is body["next_cursor"] is None


def test_verified_and_purged_projections():
    manifest = {"verified": True, "plan_projection_manifest_sha": SHA}
    body = envelope(None, {"work": [1]}, plan_id=PLAN, manifest=manifest, status="stale")
    assert body["status"] == "stale" and body["data"]["work"] == [1]
    purged = reason("READ_MODEL_PURGED", "The display expired.", "Request a rebuild.", {"days": 90})
    body = envelope(None, {"work": [1]}, plan_id=PLAN, reasons=[purged])
    assert body["status"] == "unknown" and body["reasons"] == [purged]
    assert body["data"] == {}


def test_status_and_fields_checked():
    with pytest.raises(ValueError):
        envelope(None, {}, status="loading")
    with pytest.raises(ValueError):
        envelope(None, {}, schema_version=9)


def test_error_shape_and_internal_detail_redaction():
    err = ApiError("NOT_FOUND", "Not found.", 404)
    assert err.http_status == 404
    assert error_body(err, "request-1") == {
        "error": {"code": "NOT_FOUND", "message": "Not found.", "request_id": "request-1"}
    }
    private = ApiError("INTERNAL_ERROR", "secret material", 500)
    assert "secret" not in str(private)
    assert "secret" not in str(error_body(private, "request-1"))
