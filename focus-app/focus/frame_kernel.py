"""Scoped dictionary operations for explicit synthetic measurements only.

This module never discovers, builds or imports an extension. The caller supplies
a protocol-checked module and owns the lifetime of the measurement.
"""

from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar

from focus.codec import CodecError

_ACTIVE = ContextVar("frame_trial", default=None)
_INVALID = "SNAPSHOT_REBUILD_MISMATCH"


class _Trial:
    def __init__(self, kernel):
        self.kernel = kernel
        self.calls = Counter(encode=0, restore=0, python_encode=0, python_restore=0)

    def tokenize(self, raw):
        fn = getattr(self.kernel, "digest_tokens", None)
        try:
            pair = fn(raw) if callable(fn) else None
        except (TypeError, RuntimeError, ValueError, OverflowError):
            raise CodecError("NATIVE_FRAME_ERROR") from None
        if pair is None:
            self.calls["python_encode"] += 1
            return None
        if type(pair) is not tuple or len(pair) != 2 or any(type(x) is not bytes for x in pair):
            raise CodecError(_INVALID)
        dictionary, stream = pair
        refs, residue = divmod(len(raw) - len(stream), 60)
        keys, trailing = divmod(len(dictionary), 32)
        if residue or trailing or not 0 <= keys <= refs <= len(raw) // 65 or bool(keys) != bool(refs):
            raise CodecError(_INVALID)
        self.calls["encode"] += 1
        return pair

    def restore(self, dictionary, stream, expected):
        fn = getattr(self.kernel, "restore_digest_tokens", None)
        try:
            raw = fn(dictionary, stream, expected) if callable(fn) else None
        except (TypeError, RuntimeError, OverflowError):
            raise CodecError("NATIVE_FRAME_ERROR") from None
        except ValueError as exc:
            # Unsupported types return None. Corruption is never a fallback.
            code = "PAYLOAD_TOO_LARGE" if str(exc) == "PAYLOAD_TOO_LARGE" else _INVALID
            raise CodecError(code) from None
        if raw is None:
            self.calls["python_restore"] += 1
            return None
        if type(raw) is not bytes or len(raw) != expected:
            raise CodecError(_INVALID)
        self.calls["restore"] += 1
        return raw


@contextmanager
def enabled(kernel):
    trial = _Trial(kernel)
    token = _ACTIVE.set(trial)
    try:
        yield trial.calls
    finally:
        _ACTIVE.reset(token)


def tokenizer():
    trial = _ACTIVE.get()
    return None if trial is None else trial.tokenize


def restore(dictionary, stream, expected):
    trial = _ACTIVE.get()
    return None if trial is None else trial.restore(dictionary, stream, expected)
