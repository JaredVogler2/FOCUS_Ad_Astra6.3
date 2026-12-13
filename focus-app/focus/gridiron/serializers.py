"""Canonical bytes for stored records. No direct publication of private player data."""

from focus.codec import canonical_bytes, content_sha256, decode_canonical
from focus.gridiron.contracts import RatingRunResult
from focus.gridiron.identity import gridiron_id


def feed_digest(rows):
    return content_sha256(sorted(rows))


def measure_payload(measure):
    return canonical_bytes(measure)


def reconciliation_payload(proof):
    return canonical_bytes({"checks": proof.checks, "inputs_sha": proof.inputs_sha})


def rating_payload(result: RatingRunResult) -> bytes:
    return canonical_bytes(result)


def decode_rating(payload: bytes | str) -> RatingRunResult:
    run = decode_canonical(payload, RatingRunResult)
    proofs = {item.franchise_id: item.sha for item in run.proofs}
    if (
        run.id != gridiron_id("GRR", run.week_id, run.revision, run.inputs_sha)
        or len(proofs) != len(run.proofs)
        or len(proofs) != len(run.franchises)
        or any(proofs.get(row.franchise_id) != row.reconciliation_sha for row in run.franchises)
        or run.inputs_sha != feed_digest(r.source_digest_sha for r in run.feeds)
        or any(
            r.revision != run.revision
            or r.week_id != run.week_id
            or r.id != gridiron_id("GFD", run.week_id, run.revision, r.code, r.source_digest_sha)
            for r in run.feeds
        )
    ):
        raise ValueError("GRIDIRON_RECEIPT_MISMATCH")
    return run


def lineup_payload(lineup):
    return canonical_bytes(lineup)
