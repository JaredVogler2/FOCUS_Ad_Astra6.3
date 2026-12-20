"""The caller pins all upper revisions independently of the exchange."""

import secrets
from dataclasses import replace
from hashlib import sha256
from unittest.mock import patch

import pytest

from focus.codec import canonical_bytes, strict_loads
from tests.unit.test_order_delta import CUT, DONE, OTHER, SCOPE, A, B, C, change, ndjson
from tests.unit.test_order_history import BASE, _manifest
from tools import order_history
from tools import order_refresh as r

START = "2026-10-27T09:39:20Z"
INIT = [DONE, C, OTHER]
OPEN = A | {"LOAD_TIMESTAMP": "2026-10-24T05:00:00.000", "CURRENT_CONTROL_STATION": "723"}
TARGET = [OPEN, B, OTHER]
CHANGES = [change(DONE, OPEN), change(None, B), change(C, None)]


@pytest.fixture
def exchange(tmp_path):
    key = secrets.token_bytes(32)
    full = tmp_path / "full"
    delta = tmp_path / "delta"
    full.write_bytes(ndjson(INIT))
    delta.write_bytes(ndjson(CHANGES))
    source = {
        "scope": SCOPE,
        "generation": "DEMO-GEN-7",
        "cutoff_utc": BASE,
        "revisions": dict.fromkeys(r.FEEDS, 5),
    }
    prior = r.confirm(
        key, **source, first_pull_utc=BASE, captured_at_utc=BASE, census=_manifest(BASE, INIT)
    )
    base, initial = r.refresh(tmp_path, key, prior, full=full, **source)
    assert not initial["approved_stage_receipt"] and initial["mode"] == "full"
    full.write_bytes(ndjson(TARGET))
    target = {**source, "cutoff_utc": CUT, "revisions": dict.fromkeys(r.FEEDS, 7)}
    signed = dict(
        **target,
        first_pull_utc=START,
        captured_at_utc=CUT,
        census=_manifest(CUT, TARGET),
        prior=base.proof_sha,
        lower_revision=5,
        changes_sha=sha256(delta.read_bytes()).hexdigest(),
    )
    return key, target, signed, base, full, delta


def test_same_count_replace_reopen_backdate_and_replay(exchange, tmp_path):
    key, target, signed, base, full, delta = exchange
    proof = r.confirm(key, **signed)
    after, result = r.refresh(tmp_path, key, proof, **target, changes=delta, base=base)
    assert result["rows"] == 3 and result["mode"] == "changes"
    assert after.history_id == base.history_id
    assert result["start_utc"] == START and result["other_full_reads"] == 44
    assert result["approved_stage_receipt"] is False
    db = next(tmp_path.rglob("*.sqlite"))
    order_history.export(db, tmp_path / "prior", scope=SCOPE, cutoff_utc=BASE)
    order_history.export(db, tmp_path / "actual", scope=SCOPE, cutoff_utc=CUT)
    assert (tmp_path / "prior").read_bytes() == ndjson(INIT)
    assert (tmp_path / "actual").read_bytes() == full.read_bytes()
    rerun, verified = r.refresh(tmp_path, key, proof, **target, changes=delta, base=base)
    assert rerun == after and verified["mode"] == "replay"


@pytest.mark.parametrize(
    "bad",
    ["scope", "generation", "clock", "roster", "calendar", "schema", "hmac", "revoke", "incomplete"],
)
def test_wrong_target_never_falls_back_to_a_supplied_full_export(exchange, tmp_path, bad):
    key, target, signed, base, full, delta = exchange
    proof = r.confirm(key, **signed)
    if bad == "scope":
        target["scope"] = "other"
    elif bad == "generation":
        target["generation"] = "DEMO-GEN-8"
    elif bad == "clock":
        target["cutoff_utc"] = BASE
    elif bad in ("roster", "calendar", "revoke"):
        feed = {"roster": "shift_roster", "calendar": "cday_op_plan", "revoke": "mechanic_certs"}[bad]
        target["revisions"][feed] += 1
    elif bad == "schema":
        payload = strict_loads(proof)
        payload["body"]["schema"] = "0" * 64
        proof = canonical_bytes(payload)
    elif bad == "incomplete":
        target["revisions"].pop("scope_receipt")
    else:
        key = secrets.token_bytes(32)
    with pytest.raises(ValueError, match="UNTRUSTED_ORDER_CUT|WRONG_FROZEN_CUT"):
        r.refresh(tmp_path, key, proof, **target, changes=delta, base=base, full=full)
    assert len(list(tmp_path.rglob("*.cut"))) == 1


@pytest.mark.parametrize(
    "bad",
    [
        "missing",
        "truncated",
        "stale",
        "substitution",
        "digest",
        "base",
        "prior",
        "lower",
        "delete",
        "revision",
    ],
)
def test_bad_history_requires_verified_reload_and_preserves_prior(exchange, tmp_path, bad):
    key, target, signed, base, full, delta = exchange
    if bad == "missing":
        base = None
    elif bad == "truncated":
        delta.write_bytes(delta.read_bytes()[:-1])
    elif bad == "stale":
        delta.write_bytes(ndjson([CHANGES[0] | {"before_sha": "0" * 64}, *CHANGES[1:]]))
    elif bad == "substitution":
        delta.write_bytes(ndjson([change(DONE, A), *CHANGES[1:]]))
    elif bad == "digest":
        delta.write_bytes(ndjson(CHANGES[:-1]))
    elif bad == "base":
        base = replace(base, history_id="f" * 64)
    elif bad == "prior":
        signed["prior"] = "0" * 64
    elif bad == "lower":
        signed["lower_revision"] = 4
    elif bad == "revision":
        signed["revisions"]["mechanic_certs"] = 4
    else:
        delta.write_bytes(ndjson(CHANGES[:-1]))
    if bad in ("stale", "substitution", "delete"):
        signed["changes_sha"] = sha256(delta.read_bytes()).hexdigest()
    proof = r.confirm(key, **signed)
    with pytest.raises(ValueError):
        r.refresh(tmp_path, key, proof, **target, changes=delta, base=base)
    db = next(tmp_path.rglob("*.sqlite"))
    order_history.reconcile(db, scope=SCOPE, cutoff_utc=BASE, confirmation=_manifest(BASE, INIT))
    with pytest.raises(ValueError, match="FUTURE_CUTOFF"):
        order_history.reconcile(db, scope=SCOPE, cutoff_utc=CUT)
    if bad == "revision":
        for edits in (delta, None):
            with pytest.raises(ValueError, match="STALE_ORDER_CUT"):
                r.refresh(tmp_path, key, proof, **target, changes=edits, base=base, full=full)
        return
    after, result = r.refresh(tmp_path, key, proof, **target, changes=delta, base=base, full=full)
    assert result["mode"] == "full_recovery" and result["rows"] == 3
    assert result["content_sha"] == signed["census"]["content_sha"]
    assert after.history_id != db.stem


def test_interrupted_link_reconciles_committed_census_without_reapplying(exchange, tmp_path):
    key, target, signed, base, _, delta = exchange
    proof = r.confirm(key, **signed)
    with patch.object(r, "_remember", side_effect=OSError("interrupted")), pytest.raises(OSError):
        r.refresh(tmp_path, key, proof, **target, changes=delta, base=base)
    with patch.object(order_history, "apply", side_effect=AssertionError):
        _, result = r.refresh(tmp_path, key, proof, **target, changes=delta, base=base)
    assert result["mode"] == "replay"


def test_wrong_full_census_never_installs_a_second_database(exchange, tmp_path):
    key, target, signed, _, full, _ = exchange
    full.write_bytes(ndjson([A, B, OTHER]))
    with pytest.raises(ValueError, match="INPUT_DIGEST_MISMATCH"):
        r.refresh(tmp_path, key, r.confirm(key, **signed), full=full, **target)
    assert len(list(tmp_path.rglob("*.sqlite"))) == 1
