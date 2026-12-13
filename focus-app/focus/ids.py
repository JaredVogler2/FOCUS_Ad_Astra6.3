"""Lossless source keys and deterministic identifiers for FOCUS (D-07, C60)."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from types import MappingProxyType
from typing import ClassVar, Literal, get_args

from .codec import content_sha256

# SQL schema guide §4, plus AdditionProposal from S13 (P02-05).
FOCUS_PREFIXES = frozenset(
    [
        "POL",
        "CND",
        "EVT",
        "WRK",
        "VAL",
        "AIV",
        "PIP",
        "STG",
        "DEF",
        "RET",
        "PLN",
        "AMD",
        "RUN",
        "GOAL",
        "CLM",
        "DS",
        "UNIT",
        "DEC",
        "DSC",
        "ASG",
        "SQV",
        "SNP",
        "SIG",
        "OBR",
        "JOB",
        "EVL",
        "SCN",
        "PHS",
        "REC",
        "XPL",
        "PER",
        "BDG",
        "DCK",
        "POOL",
        "RPR",
        "IER",
        "EDG",
        "REL",
        "DUR",
        "BND",
        "CRT",
        "HLD",
        "AVL",
        "RTB",
        "ADP",
    ]
)
# Gridiron §12 reserves a disjoint set. Stage 24 owns its game-specific ids.
GRIDIRON_PREFIXES = frozenset(
    [
        "GPO",
        "GLG",
        "GSN",
        "GFR",
        "GWK",
        "GPL",
        "GEN",
        "GRS",
        "GFD",
        "GWR",
        "GRR",
        "GFX",
        "GGR",
        "GAW",
        "GAU",
    ]
)
PREFIXES = FOCUS_PREFIXES | GRIDIRON_PREFIXES
_ID_PATTERNS = {prefix: re.compile(rf"{prefix}-[0-9a-f]{{64}}") for prefix in PREFIXES}
_STANDARD_DIGEST = content_sha256


class IdentityError(ValueError):
    """Expose the stable reason and field name, never the native identifier."""

    code: ClassVar[str]

    def __init__(self, field_name: str):
        super().__init__(f"{self.code}: {field_name}")


class UnknownIdPrefix(IdentityError):
    code = "UNKNOWN_ID_PREFIX"


class NativeKeyAltered(IdentityError):
    code = "NATIVE_KEY_ALTERED"


class IdCollisionError(IdentityError):
    code = "IDENTITY_COLLISION"


class RevisionConflict(IdentityError):
    code = "REVISION_CONFLICT"


def _require_prefix(prefix: str) -> None:
    if type(prefix) is not str or prefix not in PREFIXES:
        raise UnknownIdPrefix("prefix")


def require_id(value: str, prefix: str) -> str:
    """Check a stored digest id without accepting an id from another namespace."""
    _require_prefix(prefix)
    if type(value) is not str or not _ID_PATTERNS[prefix].fullmatch(value):
        raise NativeKeyAltered(prefix)
    return value


@lru_cache(maxsize=8192)
def _transport_id(prefix: str, parts: tuple, digest: Callable[[object], str]) -> str:
    # Retain only bounded primitive tuples. Include the hash implementation so
    # replacing the digest function cannot hide collisions in a rebuilt TransportIndex.
    return f"{prefix}-{digest(parts)}"


@lru_cache(maxsize=8)
def _edge_id(parts: tuple) -> str:
    """The Edge constructor checks the supplied ID immediately after it is computed."""
    return f"EDG-{_STANDARD_DIGEST(parts)}"


def digest_id(prefix: str, identity: object) -> str:
    """Hash one identity tuple or payload. Pipe symbols in S03–S13 separate tuple fields."""
    _require_prefix(prefix)
    if isinstance(identity, _Key):
        # Only these checked keys guarantee immutable, strictly typed tuple fields.
        # Generic payloads can be mutable and must always be hashed afresh.
        if type(identity) in (JobKey, PhaseKey, PersonKey, PoolKey):
            return _transport_id(prefix, identity.identity_tuple(), content_sha256)
        identity = identity.identity_tuple()
    elif isinstance(identity, tuple):
        if (
            prefix == "EDG"
            and type(identity) is tuple
            and len(identity) == 5
            and content_sha256 is _STANDARD_DIGEST
        ):
            # Compare the complete, strictly typed value on every call. In particular,
            # True and 1 must never share a digest. Keep arbitrary user payloads,
            # large values and custom hash implementations on the generic path.
            pred, succ, kind, lag, rule = identity
            if (
                type(pred) is str
                and len(pred) == 68
                and type(succ) is str
                and len(succ) == 68
                and type(kind) is str
                and len(kind) <= 32
                and type(lag) is int
                and lag.bit_length() <= 64
                and type(rule) is str
                and len(rule) <= 64
            ):
                return _edge_id(identity)
        # (job, kind, ordinal) and PhaseKey(job, kind, ordinal) must agree.
        identity = tuple(part.identity_tuple() if isinstance(part, _Key) else part for part in identity)
    return f"{prefix}-{content_sha256(identity)}"


def _text(value: str, name: str, width: int, *, allow_empty: bool = False) -> None:
    if (
        type(value) is not str
        or len(value) > width
        or (not allow_empty and (not value or value.isspace()))
    ):
        raise NativeKeyAltered(name)


class _Key:
    __slots__ = ()
    _prefix: ClassVar[str]

    def identity_tuple(self) -> tuple:
        raise NotImplementedError

    @property
    def transport_id(self) -> str:
        return digest_id(self._prefix, self)

    @property
    def id(self) -> str:
        return self.transport_id


@dataclass(frozen=True, slots=True)
class JobKey(_Key):
    """The full S05 identity includes both effectivity dates even when unknown."""

    site: str
    program: str
    line: int
    native_id: str
    revision: str | None
    operation: str | None
    effective_from: date | None
    effective_to: date | None
    _prefix = "JOB"

    def __post_init__(self) -> None:
        _text(self.site, "site", 32)
        _text(self.program, "program", 32)
        _text(self.native_id, "native_id", 40)
        if type(self.line) is not int or not -(2**31) <= self.line < 2**31:
            raise NativeKeyAltered("line")
        for name in ("revision", "operation"):
            if (value := getattr(self, name)) is not None:
                _text(value, name, 64, allow_empty=True)
        for name in ("effective_from", "effective_to"):
            if (value := getattr(self, name)) is not None and type(value) is not date:
                raise NativeKeyAltered(name)
        if self.effective_from and self.effective_to and self.effective_from > self.effective_to:
            raise RevisionConflict("effectivity")

    def identity_tuple(self) -> tuple:
        return (
            self.site,
            self.program,
            self.line,
            self.native_id,
            self.revision,
            self.operation,
            self.effective_from,
            self.effective_to,
        )


PhaseKind = Literal["WORK", "IP_QA", "FINAL_QA", "OTHER_BUYOFF", "RELEASE"]


@dataclass(frozen=True, slots=True)
class PhaseKey(_Key):
    """S05 numbers work segments by ordinal. Segment is not a fourth key field."""

    job: JobKey
    kind: PhaseKind
    ordinal: int
    _prefix = "PHS"

    def __post_init__(self) -> None:
        if type(self.job) is not JobKey:
            raise NativeKeyAltered("job")
        if type(self.kind) is not str or self.kind not in get_args(PhaseKind):
            raise NativeKeyAltered("kind")
        if type(self.ordinal) is not int or not 0 <= self.ordinal < 2**31:
            raise NativeKeyAltered("ordinal")

    def identity_tuple(self) -> tuple:
        return self.job.identity_tuple(), self.kind, self.ordinal


@dataclass(frozen=True, slots=True)
class PersonKey(_Key):
    native_id: str = field(repr=False)
    namespace: str
    _prefix = "PER"

    def __post_init__(self) -> None:
        _text(self.native_id, "native_id", 64)
        _text(self.namespace, "namespace", 32)
        if self.namespace not in ("BEMS", "fixture-demo") and not re.fullmatch(
            r"virtual:\S+", self.namespace
        ):
            raise NativeKeyAltered("namespace")

    def identity_tuple(self) -> tuple:
        # P02-09 and S06 put the authority first, independent of constructor order.
        return self.namespace, self.native_id


@dataclass(frozen=True, slots=True)
class PoolKey(_Key):
    site: str
    team: str
    shift_date: date
    shift_number: int
    source_run_id: str
    _prefix = "POOL"

    def __post_init__(self) -> None:
        _text(self.site, "site", 32)
        _text(self.team, "team", 80)
        if type(self.shift_date) is not date:
            raise NativeKeyAltered("shift_date")
        if type(self.shift_number) is not int or self.shift_number not in (1, 2, 3):
            raise NativeKeyAltered("shift_number")
        require_id(self.source_run_id, "RUN")

    def identity_tuple(self) -> tuple:
        return self.site, self.team, self.shift_date, self.shift_number, self.source_run_id


TransportKey = JobKey | PhaseKey | PersonKey | PoolKey


@dataclass(frozen=True, slots=True)
class TransportIndex:
    """A reversible, snapshot-local index. Identical inputs are idempotent."""

    keys: tuple[TransportKey, ...] = field(default=(), repr=False)
    # Derived views are rebuilt at decode. Only keys go on the wire.
    _by_id: Mapping[str, TransportKey] = field(init=False, repr=False, compare=False)
    _by_key: Mapping[TransportKey, str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if type(self.keys) is not tuple:
            raise NativeKeyAltered("keys")
        by_id: dict[str, TransportKey] = {}
        by_key: dict[TransportKey, str] = {}
        for key in self.keys:
            if not isinstance(key, TransportKey):
                raise NativeKeyAltered("key")
            if key in by_key:
                continue
            identifier = key.transport_id
            if identifier in by_id:
                raise IdCollisionError(identifier)
            by_id[identifier] = key
            by_key[key] = identifier
        object.__setattr__(self, "_by_id", MappingProxyType(by_id))
        object.__setattr__(self, "_by_key", MappingProxyType(by_key))
        object.__setattr__(self, "keys", tuple(by_id[k] for k in sorted(by_id)))

    @classmethod
    def build(cls, keys: Iterable[TransportKey]) -> TransportIndex:
        return cls(tuple(keys))

    def key_for(self, identifier: str) -> TransportKey:
        return self._by_id[identifier]

    def id_for(self, key: TransportKey) -> str:
        return self._by_key[key]

    def __len__(self) -> int:
        return len(self.keys)
