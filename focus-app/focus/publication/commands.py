"""Synthetic CLI with separate app, stager and signer invocations."""

from __future__ import annotations

from base64 import b64decode, b64encode
from dataclasses import fields

from focus.codec import canonical_bytes, decode_canonical
from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import load_settings
from focus.data.fixture_access import fixture_store
from focus.data.fixture_store import FixtureStore
from focus.data.payloads import Payload, decode_gzip
from focus.data.publication_store import find_stage
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlError
from focus.ids import require_id
from focus.publication.service import Prepared, Publisher, prepare_publication
from focus.runtime import build_services
from focus.validation.publication import ArtifactBindings


def _services(cfg, role):
    if cfg.role != role:
        raise SqlError(role.upper() + "_ROLE_REQUIRED")
    store = fixture_store(cfg)
    if store is None:
        raise SqlError("DISPOSABLE_REPLICA_REQUIRED")
    return build_services(cfg, repositories=RuntimeRepositories(store))


def _failure(exc):
    code = getattr(exc, "code", "INVALID_PUBLICATION")
    return {"status": "unavailable" if code.endswith("_REQUIRED") else "error", "code": code}


def _identifier(value, kind):
    try:
        return require_id(value, kind)
    except ValueError:
        raise InvalidArguments() from None


def _handoff(cfg, candidate, *, prepared=None, limit=None):
    """A private, immutable handoff for fixture processes only. Never a publication authority."""
    if cfg.mode != "fixture" or cfg.role != ("app" if prepared else "stager"):
        raise SqlError("ROLE_MISMATCH")
    store = FixtureStore(cfg.runtime_dir / ".publication" / cfg.scenario_id)
    slot = "prepared:" + cfg.scope_key + ":" + candidate
    if prepared:
        raw = Payload(prepared.raw)
        if raw.content_sha != prepared.expected.content_sha:
            raise SqlError("ARTIFACT_HASH_MISMATCH")
        with store.transaction(slot) as row:
            if row:
                if canonical_bytes(row["binding"]) != canonical_bytes(prepared.expected):
                    raise SqlError("STAGE_IDEMPOTENCY_CONFLICT")
                # Keep the original handoff on a retry.
            else:
                from focus.codec import strict_loads

                row.update(
                    binding=strict_loads(canonical_bytes(prepared.expected)),
                    gzip=b64encode(raw.payload_gzip).decode("ascii"),
                )
        return None
    row = store.get(slot)
    if not row:
        raise SqlError("PREPARED_PLAN_REQUIRED")
    binding = decode_canonical(canonical_bytes(row["binding"]), ArtifactBindings)
    if (binding.candidate_id, binding.scope) != (candidate, cfg.scope_key):
        raise SqlError("CANDIDATE_NOT_FOUND")
    raw = decode_gzip(b64decode(row["gzip"], validate=True), binding.content_sha, max_bytes=limit)
    return Prepared(raw, binding)


@_guard
def prepare(argv):
    parser = _Parser("prepare-publication")
    parser.add_argument("--candidate", required=True)
    args = parser.parse_args(argv)
    candidate = _identifier(args.candidate, "CND")
    cfg = load_settings()
    try:
        services = _services(cfg, "app")
        _, _, purpose = services.repositories.plans.candidate_binding(cfg.scope_key, candidate)
        ready = prepare_publication(services, candidate, purpose)
        _handoff(cfg, candidate, prepared=ready)
        return {
            "status": "ok",
            "candidate_id": candidate,
            "purpose": purpose,
            "content_sha": ready.expected.content_sha,
            "bytes": len(ready.raw),
            "mode": cfg.mode,
        }
    except (SqlError, ValueError) as exc:
        return _failure(exc)


@_guard
def publish(argv):
    parser = _Parser("publish")
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--until", choices=("readback", "accepted"), required=True)
    parser.add_argument("--mode", choices=("fixture", "live"))
    parser.add_argument("--key")
    args = parser.parse_args(argv)
    candidate = _identifier(args.candidate, "CND")
    cfg = load_settings()
    if args.mode is not None and cfg.mode != args.mode:
        return {"status": "invalid", "code": "MODE_MISMATCH"}
    try:
        role = "stager" if args.until == "readback" else "signer"
        services = _services(cfg, role)
        key = args.key if args.key is not None else "publish-" + candidate
        plans = services.repositories.plans
        existing = find_stage(plans, cfg.scope_key, key=key)
        ready = None
        if existing is None:
            if role == "signer":
                raise SqlError("STAGE_NOT_FOUND")
            ready = _handoff(cfg, candidate, limit=plans.limit)
            purpose = ready.expected.purpose
        else:
            purpose = existing.purpose
        publisher = Publisher(
            services, prepared=ready, accepted_by="fixture-manual" if role == "signer" else None
        )
        result = publisher.publish(candidate, purpose, key, until=args.until)
        return {
            "status": "ok",
            "mode": cfg.mode,
            "phase": "fixture_" + args.until,
            **{f.name: getattr(result, f.name) for f in fields(result)},
        }
    except (SqlError, ValueError) as exc:
        return _failure(exc)


@_guard
def dispatch(argv):
    from focus.publication.dispatch import dispatch_check

    parser = _Parser("dispatch-check")
    parser.add_argument("--plan", required=True)
    parser.add_argument("--assignment", required=True)
    args = parser.parse_args(argv)
    plan = _identifier(args.plan, "PLN")
    assignment = _identifier(args.assignment, "ASG")
    try:
        services = _services(load_settings(), "app")
        check = dispatch_check(services, plan, assignment)
        return {
            "status": "ok" if check.allowed else "blocked",
            "mode": services.settings.mode,
            "validation_persisted": check.validation_persisted,
            **{
                f.name: getattr(check, f.name) for f in fields(check) if f.name != "conflicting_receipt"
            },
        }
    except (SqlError, ValueError) as exc:
        return _failure(exc)
