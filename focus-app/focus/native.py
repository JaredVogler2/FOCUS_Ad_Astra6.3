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
