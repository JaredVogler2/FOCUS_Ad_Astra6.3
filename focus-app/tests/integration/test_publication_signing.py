"""Stage 19 signing on private, randomly keyed synthetic runtimes."""

import hmac
import json
import os
import secrets
import stat
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace

import pytest

from focus.codec import canonical_bytes
from focus.config import ROLES, load_settings, public_view
from focus.publication.signing import (
    KeyProvider,
    SigningError,
    display_envelope,
    plan_envelope,
    sign,
    verify,
)

SCOPE = "Plant|1, équipe A"
ARGS = (SCOPE, "EXECUTABLE", "1" * 64, "2" * 64, "3" * 64)
PLAN_ID = "PLN-" + "4" * 64
MANIFEST = "5" * 64
POSIX = pytest.mark.skipif(os.name != "posix", reason="requires POSIX key isolation")


def _signer(root, **overrides):
    return load_settings({"FOCUS_RUNTIME_DIR": str(root), "FOCUS_ROLE": "signer", **overrides})


def _managed(root, **overrides):
    env = {
        "FOCUS_SIGN_KEY_ID": "TEST-fixture.one",
        "FOCUS_SIGN_KEY_REF": "env:PRIVATE_SIGNER_KEY",
        "PRIVATE_SIGNER_KEY": secrets.token_hex(32),
    }
    return _signer(root, **(env | overrides))


def test_exact_signed_domains_and_binding_to_all_fields(tmp_path, caplog):
    secret = secrets.token_hex(32)
    settings = _managed(tmp_path, PRIVATE_SIGNER_KEY=secret)
    assert not settings.auto_accept
    key = KeyProvider(settings).get()
    assert key.key_id == settings.sign_key_id
    plan = plan_envelope(*ARGS)
    display = display_envelope(PLAN_ID, MANIFEST)
    assert plan == b"FOCUS_PLAN_V1\0" + canonical_bytes(
        dict(zip(("scope", "purpose", "source_sha", "policy_sha", "payload_sha"), ARGS, strict=True))
    )
    assert display == b"FOCUS_DISPLAY_V1\0" + canonical_bytes(
        {"plan_id": PLAN_ID, "manifest_sha": MANIFEST}
    )
    for envelope in (plan, display):
        signature = sign(envelope, key)
        assert signature == hmac.digest(secret.encode(), envelope, "sha256")
        assert verify(envelope, signature, key)
        assert not verify(envelope, signature, KeyProvider(_managed(tmp_path)).get())
        for bad in (signature[1:], signature + b"\0", signature[::-1], None, signature.hex()):
            assert not verify(envelope, bad, key)
        for bad in (envelope + b" ", b"OTHER\0{}", envelope[1:], envelope.split(b"\0")[0] + b"\0{}"):
            assert not verify(bad, signature, key)
            with pytest.raises(SigningError):
                sign(bad, key)
    for i, change in enumerate(("another scope", "FORECAST", "a" * 64, "b" * 64, "c" * 64)):
        changed = plan_envelope(*ARGS[:i], change, *ARGS[i + 1 :])
        assert not verify(changed, sign(plan, key), key)
    for changed in (
        display_envelope(PLAN_ID, "a" * 64),
        display_envelope("PLN-" + "a" * 64, MANIFEST),
        plan,
    ):
        assert not verify(changed, sign(display, key), key)
    assert not list(tmp_path.iterdir())
    for output in (
        repr(key),
        repr(settings),
        repr(asdict(key)),
        repr(public_view(settings)),
        caplog.text,
    ):
        assert secret not in output and "PRIVATE_SIGNER_KEY" not in output


def test_strict_envelope_types_and_purposes():
    with pytest.raises(SigningError, match="PURPOSE_NOT_PUBLISHABLE"):
        plan_envelope(SCOPE, "SCENARIO", *ARGS[2:])
    for scope in ("", " ", "\0", 1):
        with pytest.raises(SigningError, match="INVALID_SIGNATURE_SCOPE"):
            plan_envelope(scope, *ARGS[1:])
    with pytest.raises(ValueError):
        plan_envelope(SCOPE, "FORECAST", "z" * 64, *ARGS[3:])
    with pytest.raises(ValueError):
        display_envelope("CND-" + "a" * 64, MANIFEST)
    with pytest.raises(ValueError):
        display_envelope(PLAN_ID, MANIFEST[:-1])


@pytest.mark.parametrize("role", [role for role in ROLES if role != "signer"])
def test_non_signer_never_resolves_or_creates_keys(tmp_path, role):
    class Guarded(dict):
        def get(self, key, default=None):
            assert key != "PRIVATE_SIGNER_KEY"
            return super().get(key, default)

    for overrides in ({}, {"FOCUS_SIGN_KEY_REF": "env:PRIVATE_SIGNER_KEY"}):
        settings = load_settings(Guarded(FOCUS_RUNTIME_DIR=str(tmp_path), FOCUS_ROLE=role, **overrides))
        assert settings.signing_secret is None
        with pytest.raises(SigningError, match="SIGNER_ROLE_REQUIRED"):
            KeyProvider(settings).get()
    assert not list(tmp_path.iterdir())


def test_role_change_drops_resolved_material(tmp_path):
    signer = _managed(tmp_path)
    assert signer.signing_secret is not None
    for role in set(ROLES) - {"signer"}:
        other = replace(signer, role=role)
        assert other.signing_secret is None
        with pytest.raises(SigningError, match="SIGNING_KEY_UNAVAILABLE"):
            KeyProvider(replace(other, role="signer")).get()


@pytest.mark.parametrize(
    "change,code",
    [
        ({"FOCUS_SIGN_KEY_ID": "live"}, "TEST_KEY_REQUIRED"),
        ({"FOCUS_SIGN_KEY_ID": "TEST-"}, "TEST_KEY_REQUIRED"),
        ({"FOCUS_SIGN_KEY_ID": "TEST-" + "1" * 60}, "INVALID_SIGNING_KEY_ID"),
        ({"FOCUS_SIGN_KEY_ID": "TEST-bad "}, "INVALID_SIGNING_KEY_ID"),
        ({"FOCUS_SIGN_KEY_REF": "env:FOCUS_SESSION_SECRET"}, "SIGNING_KEY_UNAVAILABLE"),
        ({"FOCUS_SIGN_KEY_REF": "env:MISSING"}, "SIGNING_KEY_UNAVAILABLE"),
        ({"PRIVATE_SIGNER_KEY": secrets.token_hex(15)}, "INVALID_SIGNING_KEY"),
        ({"PRIVATE_SIGNER_KEY": " " * 50}, "SIGNING_KEY_UNAVAILABLE"),
    ],
)
def test_bad_configured_reference_never_creates_local_fallback(tmp_path, change, code):
    with pytest.raises(SigningError, match=code):
        KeyProvider(_managed(tmp_path, **change)).get()
    assert not list(tmp_path.iterdir())


def test_managed_vcap_secret_and_missing_key_material(tmp_path):
    secret = secrets.token_hex(32)
    settings = _managed(
        tmp_path,
        VCAP_APPLICATION="{}",
        VCAP_SERVICES=json.dumps({"service": [{"name": "issuer", "credentials": {"sign": secret}}]}),
        FOCUS_SIGN_KEY_REF="vcap:issuer/sign",
    )
    key = KeyProvider(settings).get()
    envelope = plan_envelope(*ARGS)
    assert sign(envelope, key) == hmac.digest(secret.encode(), envelope, "sha256")
    for cfg in (
        _signer(tmp_path, FOCUS_MODE="live"),
        _signer(tmp_path, FOCUS_SIGN_KEY_ID="TEST-partial"),
        _signer(tmp_path, FOCUS_SIGN_KEY_REF="env:KEY", KEY=secret),
    ):
        with pytest.raises(SigningError, match="SIGNING_KEY_UNAVAILABLE"):
            KeyProvider(cfg).get()
    assert not list(tmp_path.iterdir())


def test_a52_live_executable_refusal_is_purpose_specific(tmp_path):
    # R04-09, provider policy test only. No live policy, database or acceptance.
    key = KeyProvider(_managed(tmp_path, FOCUS_MODE="live")).get()
    with pytest.raises(SigningError, match="TEST_KEY_CANNOT_ACCEPT_LIVE_EXECUTABLE_PLAN"):
        sign(plan_envelope(*ARGS), key)
    forecast = plan_envelope(SCOPE, "FORECAST", *ARGS[2:])
    assert verify(forecast, sign(forecast, key), key)
    assert not list(tmp_path.iterdir())


@POSIX
def test_fixture_signers_recover_same_key_and_isolate_runtimes(tmp_path):
    root = tmp_path / "one" / "runtime"
    settings = _signer(root)
    plan = plan_envelope(*ARGS)

    def issue(_):
        key = KeyProvider(settings).get()
        return key.key_id, sign(plan, key)

    with ThreadPoolExecutor(max_workers=6) as pool:
        issued = set(pool.map(issue, range(12)))
    assert len(issued) == 1
    key_id, signature = issued.pop()
    assert key_id.startswith("TEST-")
    folder = root / ".focus-signer"
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    path = folder / "fixture.key"
    assert list(folder.iterdir()) == [path]
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    recovered = KeyProvider(_signer(root)).get()
    assert recovered.key_id == key_id and verify(plan, signature, recovered)
    other = KeyProvider(_signer(tmp_path / "two")).get()
    assert other.key_id != key_id and not verify(plan, signature, other)


@POSIX
@pytest.mark.parametrize("damage", ["unsafe_dir", "mode", "truncated", "symlink", "hardlink", "fifo"])
def test_fixture_key_corruption_is_never_replaced(tmp_path, damage):
    provider = KeyProvider(_signer(tmp_path))
    provider.get()
    folder = tmp_path / ".focus-signer"
    path = folder / "fixture.key"
    if damage == "unsafe_dir":
        folder.chmod(0o755)
    elif damage == "mode":
        path.chmod(0o644)
    elif damage == "truncated":
        path.write_bytes(b"")
    elif damage == "symlink":
        path.rename(tmp_path / "original")
        path.symlink_to(tmp_path / "original")
    elif damage == "hardlink":
        (tmp_path / "alias").hardlink_to(path)
    else:
        path.unlink()
        os.mkfifo(path, mode=0o600)
    before = path.lstat()
    with pytest.raises(SigningError, match="(INVALID|UNSAFE)_FIXTURE_KEY"):
        provider.get()
    assert path.lstat() == before


@POSIX
def test_runtime_directory_link_cannot_redirect_fixture_keys(tmp_path):
    actual = tmp_path / "actual"
    actual.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(actual, target_is_directory=True)
    for root in (alias, alias / "nested"):
        with pytest.raises(SigningError, match="UNSAFE_FIXTURE_KEY"):
            KeyProvider(_signer(root)).get()
    assert not list(actual.iterdir())
