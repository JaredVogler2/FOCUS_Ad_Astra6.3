"""Bind a replayed PNET exchange to one revision and check reuse at a later cut.

The calling producer keeps the binding digest in protected storage and obtains
an independent as-of confirmation. No command issues a stage receipt.
"""

from __future__ import annotations

import argparse
import sys
from hashlib import sha256
from pathlib import Path

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.freshness import pnet_max_age_hours
from focus.data.pnet_generation import digest, identity, instant, matches
from focus.policy import load_policy
from tools.pnet_export import ExportError, _check, _digest, _small, validate_export


def _binding(manifest_sha, scope, revision):
    _check(digest(manifest_sha) and identity(scope) and identity(revision), "INVALID_BINDING")
    return content_sha256(
        {
            "kind": "PNET_PRELOAD_V1",
            "manifest_sha": manifest_sha,
            "scope": scope,
            "upstream_revision": revision,
        }
    )


def prepare(exchange: Path, *, manifest_sha: str, scope: str, upstream_revision: str) -> str:
    """Return a pin only after validating the complete raw audit and ordered data."""
    pin = _binding(manifest_sha, scope, upstream_revision)
    doc = validate_export(exchange, manifest_sha=manifest_sha)
    _check(instant(doc["latest_load_utc"]) <= instant(doc["receipt"]["captured_at_utc"]), "FUTURE_LOAD")
    return pin


def check(exchange: Path, *, binding_sha: str, scope: str, cutoff_utc: str, confirmation: dict) -> dict:
    """Verify immutable bytes and exact upstream coverage before reusing a full export."""
    _check(
        type(confirmation) is dict
        and set(confirmation)
        == {
            "scope",
            "upstream_revision",
            "confirmed_at_utc",
            "content_sha",
            "rows",
        }
        and type(confirmation["rows"]) is int
        and confirmation["rows"] > 0
        and confirmation["scope"] == scope
        and digest(confirmation["content_sha"]),
        "INVALID_CONFIRMATION",
    )
    cutoff = instant(cutoff_utc)
    _check(instant(confirmation["confirmed_at_utc"]) == cutoff, "CUTOFF_MISMATCH")
    manifest, audit, data = (exchange / p for p in ("manifest.json", "audit.jsonl", "pnet_dag.json"))
    _check(
        not exchange.is_symlink()
        and all(p.is_file() and not p.is_symlink() for p in (manifest, audit, data)),
        "INCOMPLETE_EXPORT",
    )
    blob = _small(manifest)
    manifest_sha = sha256(blob).hexdigest()
    _check(
        binding_sha == _binding(manifest_sha, scope, confirmation["upstream_revision"]),
        "REVISION_MISMATCH",
    )
    doc = strict_loads(blob)
    _check(
        doc["rows"] == confirmation["rows"] and doc["content_sha"] == confirmation["content_sha"],
        "FULL_REFRESH_REQUIRED",
    )
    receipt = doc["receipt"]
    marker = {
        "version": 1,
        "scope": scope,
        "upstream_revision": confirmation["upstream_revision"],
        "confirmed_at_utc": confirmation["confirmed_at_utc"],
        "manifest_sha": manifest_sha,
        "content_sha": doc["content_sha"],
        "source_timezone": receipt["source_timezone"],
        "captured_at_utc": receipt["captured_at_utc"],
        "latest_load_utc": doc["latest_load_utc"],
    }
    policy = load_policy(Path(__file__).resolve().parents[1], "rebuild-v1")
    _check(
        matches(
            marker,
            scope=scope,
            source_timezone=receipt["source_timezone"],
            content_sha=doc["content_sha"],
            latest=instant(doc["latest_load_utc"]),
            cutoff=cutoff,
            max_hours=pnet_max_age_hours(policy),
        ),
        "INVALID_SOURCE_CLOCK",
    )
    _check(_digest(audit) == doc["audit_sha"], "AUDIT_SHA_MISMATCH")
    _check(_digest(data) == doc["payload_sha"], "PAYLOAD_SHA_MISMATCH")
    return marker


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    bind = commands.add_parser("prepare")
    reuse = commands.add_parser("check")
    for command in (bind, reuse):
        command.add_argument("exchange", type=Path)
        command.add_argument("--scope", required=True)
    bind.add_argument("--manifest-sha", required=True)
    bind.add_argument("--upstream-revision", required=True)
    reuse.add_argument("--binding-sha", required=True)
    reuse.add_argument("--cutoff-utc", required=True)
    reuse.add_argument("--confirmation", type=Path, required=True)
    args = parser.parse_args(argv)
    result = {"approved_stage_receipt": False}
    try:
        if args.action == "prepare":
            result["binding_sha"] = prepare(
                args.exchange,
                manifest_sha=args.manifest_sha,
                scope=args.scope,
                upstream_revision=args.upstream_revision,
            )
        else:
            result["pnet_generation"] = check(
                args.exchange,
                binding_sha=args.binding_sha,
                scope=args.scope,
                cutoff_utc=args.cutoff_utc,
                confirmation=strict_loads(_small(args.confirmation)),
            )
    except ExportError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        print("INVALID_PNET_PRELOAD", file=sys.stderr)
        return 2
    print(canonical_bytes(result).decode())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
