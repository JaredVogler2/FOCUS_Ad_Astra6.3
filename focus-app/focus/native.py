"""Optional scheduling kernel capability probe. Never builds code or changes a plan."""

from importlib import import_module

PROTOCOL = 3


def resolve_engine(requested: str = "python") -> dict:
    """Record the engine actually dispatched. A compatible wheel alone is insufficient.

    Until a kernel path has passed the parity gate, the Python implementation
    remains the only dispatcher. Probe only on an explicit native request.
    """
    if requested not in {"python", "native"}:
        raise ValueError("INVALID_ENGINE")
    reason = None
    if requested == "native":
        try:
            package = import_module("focus_native")
        except (ImportError, OSError):
            reason = "NATIVE_UNAVAILABLE"
        else:
            protocol = getattr(package, "PROTOCOL", None)
            reason = (
                "NATIVE_PROTOCOL_MISMATCH"
                if type(protocol) is not int or protocol != PROTOCOL
                else "NATIVE_UNAVAILABLE"
            )
    return {
        "requested": requested,
        "available": reason is None,
        "used": "python",
        "reason": reason,
        "protocol": PROTOCOL,
    }


def _trial_kernel():
    """Isolated differential measurements only. No scheduler dispatch or compilation."""
    try:
        package = import_module("focus_native")
    except (ImportError, OSError):
        return None
    protocol = getattr(package, "PROTOCOL", None)
    return package if type(protocol) is int and protocol == PROTOCOL else None


def trial_canonical_bytes(obj):
    """Try the bounded, exact-type kernel. Unsupported inputs use the reference."""
    from focus.codec import canonical_bytes

    encode = getattr(_trial_kernel(), "canonical_bytes", None)
    result = encode(obj) if callable(encode) else None
    if type(result) is bytes:
        return result
    return canonical_bytes(obj)


def trial_content_sha256(obj):
    """Keep record exclusions, envelope handling and typed values in the reference."""
    from focus.codec import content_sha256

    digest = getattr(_trial_kernel(), "content_sha256", None)
    result = digest(obj) if callable(digest) else None
    if type(result) is str:
        return result
    return content_sha256(obj)
