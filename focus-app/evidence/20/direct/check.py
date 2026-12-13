"""Small, deterministic checks for direct emission plus the archived sizing receipt."""

import json
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from zoneinfo import ZoneInfo

from focus.codec import canonical_bytes

from .codec_trial import base, pack

HERE = Path(__file__).resolve().parent


@dataclass(frozen=True, slots=True)
class Evidence:
    dataset_id: str
    ordinal: int
    source_clock: datetime
    units: tuple


def main():
    check = base.check
    # The same local wall hour happens twice. Retain the true UTC instant of each.
    stamp = datetime(2026, 11, 1, 1, 30, tzinfo=ZoneInfo("America/New_York"))
    data = Evidence(
        "DS-" + "fd" * 32,
        3,
        stamp,
        (
            None,
            False,
            0,
            True,
            1,
            Decimal("1.00"),
            Decimal("1.0"),
            Fraction(1, 3),
            Fraction(-9, 8),
            date(2026, 11, 1),
            "",
            "K.雪",
            "1",
            "null",
            "a\\b",
            "😀" * 1000,
        ),
    )
    key = "ee" * 32
    other = replace(data, ordinal=4, source_clock=stamp.replace(fold=1))
    check(
        data.source_clock == other.source_clock
        and canonical_bytes(data.source_clock) != canonical_bytes(other.source_clock),
        "fold",
    )
    body = {
        "census": {"jobs": [{"id": "JOB-" + key, "line": 1301}]},
        "sections": {
            "graph": {"PHS-" + key: data, "EDG-" + key: other},
            "parts": {},
            "quality": [[], {}, [1]],
            "other": frozenset([1, 2, 3]),
        },
    }
    original = canonical_bytes(body)
    sha = base.digest(original)
    wire, stats = pack(body, len(original), sha)
    check(pack(body) == (wire, stats), "independent source framing")
    check(base.unpack(wire, original, sha)["restored_sha256"] == sha, "direct")
    check(wire == base.pack(original)[0], "scanner")
    check(stats["typed_digest_counts"] == {"JOB-": 1, "EDG-": 1, "PHS-": 1, "DS-": 1}, "type")
    for label, tamper in (
        ("ordinal", replace(other, ordinal=3)),
        ("clock", replace(other, source_clock=stamp)),
        ("dataset", replace(other, dataset_id="DS-" + "00" * 32)),
    ):
        body["sections"]["graph"]["EDG-" + key] = tamper
        forged, _ = pack(body, len(original), sha)
        try:
            base.unpack(forged, original, sha)
        except ValueError as exc:
            check(str(exc) == "different bytes", "unexpected rejection")
        else:
            raise ValueError(f"failed to detect {label}")

    report = json.loads((HERE / "result.json").read_bytes())
    reference = json.loads((HERE.parent / "packing" / "result.json").read_bytes())
    check(
        report["source_sha256"] == report["restored_sha256"] == reference["source_sha256"],
        "receipt source",
    )
    check(report["source_bytes"] == report["restored_bytes"] == reference["raw_bytes"], "receipt size")
    check(
        report["wire_sha256"]
        == report["repeat_wire_sha256"]
        == report["control_scanner_sha256"]
        == reference["wire_sha256"]
        and report["same_as_scanner"],
        "receipt wire",
    )
    check(report["encoded"]["typed_digest_counts"] == reference["typed_digests"], "typed ids")
    check(
        sum(v["events"] for v in report["encoded"]["counts"].values()) == reference["items"],
        "event counts",
    )
    check(
        report["wire_bytes"] == reference["wire_bytes"] and report["limit"] == base.BOUND, "wire size"
    )
    check(report["reader_rejections"] == base.checks(), "rejection checks")
    print(
        "Direct encoding, scanner parity, three provenance mutations, twelve reader rejections and receipt consistency passed."
    )


if __name__ == "__main__":
    main()
