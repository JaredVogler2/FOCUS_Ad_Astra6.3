"""HMAC-SHA256 publication envelopes and signer-only key custody.

Authentication requires the same key as signing. Only the signer should perform
either operation. The random local key is for disposable fixture runtimes only.
"""

from __future__ import annotations

import hmac
import os
import re
import secrets
import stat
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path

from focus.codec import canonical_bytes, require_hashes, strict_loads
from focus.config import Secret, Settings
from focus.ids import require_id
from focus.policy import Policy, load_policy

_PLAN = b"FOCUS_PLAN_V1\0"
_DISPLAY = b"FOCUS_DISPLAY_V1\0"
_TEST_PREFIX = "TEST-"
_FIXTURE_FILE = "fixture.key"


class SigningError(ValueError):
    """Safe for command receipts. Never include the path, key or reference."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def plan_envelope(
    scope: str, purpose: str, source_sha: str, policy_sha: str, payload_sha: str
) -> bytes:
    if purpose not in ("EXECUTABLE", "FORECAST"):
        raise SigningError("PURPOSE_NOT_PUBLISHABLE")
    if type(scope) is not str or not scope.strip() or "\0" in scope:
        raise SigningError("INVALID_SIGNATURE_SCOPE")
    require_hashes(source_sha, policy_sha, payload_sha)
    return _PLAN + canonical_bytes(
        {
            "scope": scope,
            "purpose": purpose,
            "source_sha": source_sha,
            "policy_sha": policy_sha,
            "payload_sha": payload_sha,
        }
    )


def display_envelope(plan_id: str, manifest_sha: str) -> bytes:
    require_id(plan_id, "PLN")
    require_hashes(manifest_sha)
    return _DISPLAY + canonical_bytes({"plan_id": plan_id, "manifest_sha": manifest_sha})


@dataclass(frozen=True, slots=True, eq=False)
class SigningKey:
    key_id: str
    _secret: Secret = field(repr=False)
    _mode: str = field(repr=False)

    def __post_init__(self):
        if not isinstance(self.key_id, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}", self.key_id
        ):
            raise SigningError("INVALID_SIGNING_KEY_ID")
        if self._mode == "fixture":
            if not self.key_id.startswith(_TEST_PREFIX) or self.key_id == _TEST_PREFIX:
                raise SigningError("TEST_KEY_REQUIRED")
        elif self._mode != "live":
            raise SigningError("INVALID_SIGNING_MODE")
        if not isinstance(self._secret, Secret):
            raise SigningError("SIGNING_KEY_UNAVAILABLE")
        text = self._secret.reveal()
        if not text.strip() or re.search(r"[\x00\ud800-\udfff]", text) or len(text.encode()) < 32:
            raise SigningError("INVALID_SIGNING_KEY")


def _check_envelope(envelope: bytes, key: SigningKey) -> None:
    if type(envelope) is not bytes or not isinstance(key, SigningKey):
        raise SigningError("SIGNATURE_DOMAIN_INVALID")
    try:
        if envelope.startswith(_PLAN):
            body = strict_loads(envelope[len(_PLAN) :])
            if plan_envelope(**body) != envelope:
                raise SigningError("INVALID_SIGNATURE_ENVELOPE")
            if (
                key._mode == "live"
                and key.key_id.upper().startswith(_TEST_PREFIX)
                and body["purpose"] == "EXECUTABLE"
            ):
                raise SigningError("TEST_KEY_CANNOT_ACCEPT_LIVE_EXECUTABLE_PLAN")
        elif envelope.startswith(_DISPLAY):
            body = strict_loads(envelope[len(_DISPLAY) :])
            if display_envelope(**body) != envelope:
                raise SigningError("INVALID_SIGNATURE_ENVELOPE")
        else:
            raise SigningError("SIGNATURE_DOMAIN_INVALID")
    except SigningError:
        raise
    except (ValueError, TypeError):
        raise SigningError("INVALID_SIGNATURE_ENVELOPE") from None


def sign(envelope: bytes, key: SigningKey) -> bytes:
    _check_envelope(envelope, key)
    return hmac.digest(key._secret.reveal().encode(), envelope, "sha256")


def verify(envelope: bytes, signature: bytes, key: SigningKey) -> bool:
    if type(signature) is not bytes or len(signature) != sha256().digest_size:
        return False
    try:
        _check_envelope(envelope, key)
        expected = hmac.digest(key._secret.reveal().encode(), envelope, "sha256")
        return hmac.compare_digest(expected, signature)
    except SigningError:
        return False


def _fixture_directory(root: Path) -> int:
    """Pin each directory with a descriptor, refusing links throughout the path."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    path = root.absolute()
    handle = os.open(path.anchor, flags)
    try:
        for component in (*path.parts[1:], ".focus-signer"):
            if component == "..":
                raise SigningError("UNSAFE_FIXTURE_KEY")
            try:
                os.mkdir(component, mode=0o700, dir_fd=handle)
            except FileExistsError:
                pass
            previous, handle = handle, os.open(component, flags, dir_fd=handle)
            os.close(previous)
            st = os.fstat(handle)
            if st.st_mode & 0o022 and not st.st_mode & stat.S_ISVTX:
                raise SigningError("UNSAFE_FIXTURE_KEY")
        if st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != 0o700:
            raise SigningError("UNSAFE_FIXTURE_KEY")
        return handle
    except BaseException:
        os.close(handle)
        raise


def _create_key(directory: int) -> None:
    """Only publish a complete file, under the private directory's exclusive lock."""
    pending = secrets.token_hex(16) + ".new"
    fd = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(secrets.token_hex(32).encode("ascii"))
            output.flush()
            os.fsync(output.fileno())
        os.rename(pending, _FIXTURE_FILE, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    except BaseException:
        try:
            os.unlink(pending, dir_fd=directory)
        except FileNotFoundError:
            pass
        raise


def _fixture_key(root: Path) -> SigningKey:
    if os.name != "posix":
        raise SigningError("SIGNING_KEY_REFERENCE_REQUIRED")
    import fcntl

    directory = _fixture_directory(root)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        try:
            fd = os.open(_FIXTURE_FILE, flags, dir_fd=directory)
        except FileNotFoundError:
            _create_key(directory)
            fd = os.open(_FIXTURE_FILE, flags, dir_fd=directory)
        with os.fdopen(fd, "rb") as source:
            st = os.fstat(source.fileno())
            if (
                not stat.S_ISREG(st.st_mode)
                or stat.S_IMODE(st.st_mode) != 0o600
                or st.st_nlink != 1
                or st.st_uid != os.geteuid()
            ):
                raise SigningError("UNSAFE_FIXTURE_KEY")
            raw = source.read(65)
            if not re.fullmatch(b"[a-f0-9]{64}", raw):
                raise SigningError("INVALID_FIXTURE_KEY")
    finally:
        os.close(directory)
    return SigningKey(
        _TEST_PREFIX + sha256(raw).hexdigest()[:32], Secret(raw.decode("ascii")), "fixture"
    )


class KeyProvider:
    def __init__(self, settings: Settings, policy: Policy | None = None):
        self._settings = settings
        self._policy = policy

    def get(self) -> SigningKey:
        settings = self._settings
        if settings.role != "signer":
            raise SigningError("SIGNER_ROLE_REQUIRED")
        policy = self._policy or load_policy(settings.app_root, settings.policy_id)
        if (
            policy.str("publication.signature_domain") != _PLAN[:-1].decode("ascii")
            or policy.str("publication.fixture_key_prefix") != _TEST_PREFIX
        ):
            raise SigningError("SIGNATURE_DOMAIN_INVALID")
        if settings.sign_key_id is not None or settings.sign_key_ref is not None:
            if (
                not settings.sign_key_id
                or settings.sign_key_ref is None
                or settings.signing_secret is None
            ):
                raise SigningError("SIGNING_KEY_UNAVAILABLE")
            return SigningKey(settings.sign_key_id, settings.signing_secret, settings.mode)
        if settings.mode != "fixture":
            raise SigningError("SIGNING_KEY_UNAVAILABLE")
        try:
            return _fixture_key(settings.runtime_dir)
        except OSError:
            raise SigningError("UNSAFE_FIXTURE_KEY") from None
