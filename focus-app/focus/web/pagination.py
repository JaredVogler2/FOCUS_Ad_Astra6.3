"""Signed keyset pagination over a single authorized revision (A162)."""

import base64
import binascii
import hmac
import re
from hashlib import sha256

from focus.codec import canonical_bytes, strict_loads
from focus.web.envelope import ApiError
from focus.web.security import public_scope


def _tag(ctx, raw):
    key = sha256(b"FOCUS_CURSOR_V1\0" + ctx.settings.session_secret.reveal().encode()).digest()
    return hmac.digest(key, raw, "sha256")[:16]


def _identity(ctx, op, filters):
    # Compact digests keep the token size independent of roster and filter lengths.
    scope = (ctx.scope_key, public_scope(ctx.identity), sorted(ctx.identity.grants))
    return {
        "op": getattr(op, "name", op),
        "subject": sha256(canonical_bytes(ctx.subject)).hexdigest(),
        "scope": sha256(canonical_bytes(scope)).hexdigest(),
        "filters": sha256(canonical_bytes(filters)).hexdigest(),
    }


def cache_key(ctx, op, filters, revision):
    return canonical_bytes((_identity(ctx, op, filters), revision))


def _encode(raw):
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def encode_cursor(ctx, op, filters, revision, keyset):
    if not isinstance(keyset, (list, tuple)) or not keyset:
        raise ValueError("EMPTY_KEYSET")
    payload = dict(_identity(ctx, op, filters), revision=revision, keyset=keyset)
    raw = canonical_bytes(payload)
    token = _encode(raw + _tag(ctx, raw))
    if len(token) > 2048:
        raise ValueError("OVERSIZE_CURSOR")
    return token


def decode_cursor(ctx, op, filters, token, *, revision=None):
    try:
        if not isinstance(token, str) or not re.fullmatch("[A-Za-z0-9_-]{24,2048}", token):
            raise ValueError
        signed = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        raw, tag = signed[:-16], signed[-16:]
        if _encode(signed) != token or not hmac.compare_digest(_tag(ctx, raw), tag):
            raise ValueError
        data = strict_loads(raw)
        if not isinstance(data, dict):
            raise TypeError
        keyset = data.pop("keyset")
        stamp = data.pop("revision")
        if not isinstance(keyset, list) or not keyset:
            raise ValueError
    except (binascii.Error, ValueError, TypeError, KeyError):
        raise ApiError("BAD_CURSOR", "The page token is invalid.", 400) from None
    if data != _identity(ctx, op, filters):
        raise ApiError("CURSOR_SCOPE_MISMATCH", "Start again with the current filters.", 400)
    if revision is None:
        from focus.web.serializers import revision_stamp

        revision = revision_stamp(ctx)
    if canonical_bytes(stamp) != canonical_bytes(revision):
        raise ApiError("CURSOR_STALE", "The data changed. Refresh from the first page.", 409)
    return keyset
