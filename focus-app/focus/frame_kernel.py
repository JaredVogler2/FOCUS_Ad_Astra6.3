"""Scoped dictionary operations for explicit synthetic measurements only.

This module never discovers, builds or imports an extension. The caller supplies
a protocol-checked module and owns the lifetime of the measurement.
"""

from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar

from focus.codec import CodecError, encode_plain

_ACTIVE = ContextVar("frame_trial", default=None)
_INVALID = "SNAPSHOT_REBUILD_MISMATCH"
_WRITER = ContextVar("initial_fixture_encoder", default=None)


@contextmanager
def initial_writer():
    """Only for the first write. Independent replay and stored reads use Python."""
    trial = _ACTIVE.get()
    fn = getattr(trial.kernel, "canonical_bytes", None) if trial is not None else None
    if not callable(fn):
        yield
        return
    calls = trial.calls
    calls.setdefault("json", 0)
    calls.setdefault("python_json", 0)

    def encode(value):
        # Receives only normalized, bounded lists, mappings and tuples. Fallback
        # keeps the reference errors for unsupported integers and Unicode.
        try:
            raw = fn(value)
        except (TypeError, RuntimeError, ValueError, OverflowError):
            raise CodecError("NATIVE_FRAME_ERROR") from None
        if raw is None:
            calls["python_json"] += 1
            return encode_plain(value)
        if type(raw) is not bytes or not raw or len(raw) > 8 << 20:
            raise CodecError(_INVALID)
        if type(value) is dict:
            if raw[0] != 123 or raw[-1] != 125:
                raise CodecError(_INVALID)
        elif raw[0] != 91 or raw[-1] != 93:
            raise CodecError(_INVALID)
        calls["json"] += 1
        return raw

    token = _WRITER.set(encode)
    try:
        yield
    finally:
        _WRITER.reset(token)


def writer():
    return _WRITER.get() or encode_plain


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


@contextmanager
def benchmark(kernel):
    """Scope the optional fragment checker to synthetic acquisition and file trials."""
    from focus.data.dense_snapshot import _discarded_ascii_trial

    with enabled(kernel) as calls, _discarded_ascii_trial(kernel, report=calls):
        yield calls


def tokenizer():
    trial = _ACTIVE.get()
    return None if trial is None else trial.tokenize


def restore(dictionary, stream, expected):
    trial = _ACTIVE.get()
    return None if trial is None else trial.restore(dictionary, stream, expected)


class _ReadWindow:
    """Choose one decoder for the entire V3 stream. Never switch after a frame."""

    def __init__(self, trial, reference, slots):
        self.calls = trial.calls
        factory = getattr(trial.kernel, "DigestWindow", None)
        self.native = slots == 1 << 22 and callable(factory)
        try:
            self.window = factory() if self.native else reference()
        except (TypeError, RuntimeError, ValueError, OverflowError):
            raise CodecError("NATIVE_FRAME_ERROR") from None
        self.calls.setdefault("window", 0)
        self.calls.setdefault("python_window", 0)

    def unpack(self, data, max_ids):
        if not self.native:
            result = self.window.unpack(data, max_ids)
            self.calls["python_window"] += 1
            return result
        try:
            result = self.window.unpack(data, max_ids)
        except ValueError:
            raise CodecError(_INVALID) from None
        except (AttributeError, TypeError, RuntimeError, OverflowError):
            raise CodecError("NATIVE_FRAME_ERROR") from None
        if type(result) is not bytes:
            raise CodecError(_INVALID)
        # Every 32-byte digest consumes either a 3-byte reference or a
        # 33-byte literal. Frame order, uniqueness and hashes are still checked.
        keys, partial = divmod(len(result), 32)
        literals, extra = divmod(len(data) - 3 * keys, 30)
        if partial or extra or not 0 <= literals <= keys <= max_ids:
            raise CodecError(_INVALID)
        self.calls["window"] += 1
        return result


def read_window(reference, slots):
    """Only the explicit synthetic benchmark may dispatch a native V3 reader."""
    trial = _ACTIVE.get()
    return reference() if trial is None else _ReadWindow(trial, reference, slots)
