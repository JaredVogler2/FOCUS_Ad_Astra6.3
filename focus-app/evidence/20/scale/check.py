"""Verify archived summaries and exercise negative controls without the full fixture run."""

import json
import sys
from copy import deepcopy
from pathlib import Path

from focus.codec import canonical_bytes, strict_loads

from .aggregate import (
    HERE,
    LIMIT,
    METRICS,
    PROFILE,
    base,
    baseline_degrees,
    check,
    envelope,
    manifest,
    total,
)
from .bridge import restore
from .economics import OFFSETS, ZONE


def reject(label, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError as exc:
        check(str(exc) == label, "unexpected failure " + str(exc))
        return
    raise RuntimeError("accepted " + label)


def packet_controls():
    """Small deterministic packets, separate from the admitted line evidence."""
    raw = canonical_bytes(["PHS-" + "f" * 64, "JOB-" + "f" * 64, "EDG-" + "f" * 64, -7, True])
    wire, metrics = base.pack(raw)
    row = {
        "line": 1,
        "wire_sha": base.digest(wire),
        "wire_bytes": len(wire),
        "v1_sha": base.digest(raw),
        "v1_bytes": len(raw),
        "event_count": metrics["items"],
    }
    index = {"lines": [row]}
    expected = canonical_bytes({"frames": [json.loads(wire)], "manifest": index})

    def fetch(_):
        return wire

    result, ids = envelope(index, fetch, audit=True, limit=len(expected))
    check(result["sha256"] == base.digest(expected) and result["remaining_bytes"] == 0, "exact fit")
    check(ids == {"JOB-": 1, "PHS-": 1, "EDG-": 1}, "identity namespaces")
    reject("payload too large", envelope, index, fetch, limit=len(expected) - 1)
    reject("frame hash", envelope, index, lambda n: wire + b" ")
    reject("frame hash", envelope, index, lambda n: wire[:-1] + b"]")
    reject("snapshot header", envelope, {"lines": [dict(row, v1_sha="0" * 64)]}, fetch, audit=True)
    reject("cross-frame duplicate ID", envelope, {"lines": [row, dict(row, line=2)]}, fetch, audit=True)
    check(restore(wire, row) == raw, "trusted readback")
    reject("frame", restore, wire + b" ", row)
    reject("count", restore, wire, dict(row, v1_bytes=base.LIMITS["raw"] + 1))
    reject("header binding", restore, wire, dict(row, v1_sha="0" * 64))
    reject("order", restore, wire, dict(row, event_count=1))
    for label, field in (("expansion", "]]"), ("expanded digest", "}")):
        bad = base.canonical(dict(json.loads(wire), tail=field))
        reject(label, restore, bad, dict(row, wire_sha=base.digest(bad), wire_bytes=len(bad)))
    return 11


def verify(report, probe):
    rows = [
        dict(r, policy_id=report["policy_id"], shared_sha=report["shared_captures"])
        for r in report["lines"]
    ]
    index = manifest(rows)
    data = canonical_bytes(index)
    packed = report["packed"]
    check(
        packed["manifest_bytes"] == len(data) and packed["manifest_sha256"] == base.digest(data),
        "manifest receipt",
    )
    check(canonical_bytes(report["profile"]) == canonical_bytes(PROFILE.parameters()), "profile")
    check(
        index["scope"] == report["source_scope"]
        and canonical_bytes(index["cutoff_utc"]) == canonical_bytes(report["cutoff_utc"]),
        "scope",
    )
    totals = {k: sum(r[k] for r in rows) for k in METRICS}
    check(report["totals"] == totals, "totals")
    for stem, out in (("counts", "job_dispositions"), ("rules", "edge_rules"), ("gaps", "gaps")):
        check(report[out] == total(rows, stem), "summary " + out)
    check(report["baseline_networks"] == baseline_degrees(rows), "degree histograms")
    check(
        report["distinct_id_counts"] == {"JOB-": 375000, "PHS-": 750400, "EDG-": 1295853},
        "distinct IDs",
    )
    check(
        report["job_dispositions"]["CensusJobs"] == 375000 and totals["job_edges"] == 920451,
        "inventory",
    )
    framing = len(b'{"frames":[],"manifest":}') + len(rows) - 1
    check(packed["bytes"] == framing + len(data) + totals["wire_bytes"], "byte count")
    check(
        report["packet_cap_bytes"] == LIMIT == packed["bytes"] + packed["remaining_bytes"]
        and packed["remaining_bytes"] >= 0,
        "cap",
    )
    check(packed["sha256"] == report["repeat_sha256"], "determinism")
    check(
        report["peak_worker_rss_sum_kib"] == sum(w["peak_rss_kib"] for w in report["workers"]),
        "worker peak",
    )
    check(
        report["summary_timings_ns"]["cpu_sum"]
        == sum(w["cumulative_cpu_ns"] for w in report["workers"]),
        "worker CPU",
    )
    first = rows[0]
    for field in ("line", "source_run_id", "v1_sha", "wire_sha", "policy_id", "phases", "rework"):
        check(probe[field] == first[field], "reader " + field)
    check(
        probe["jobs"] == probe["estimates"] == probe["requirements"] == 7500
        and probe["edges"] == first["phase_edges"],
        "reader coverage",
    )
    return rows


def manifest_controls(rows):
    reject("missing or unordered line", manifest, rows[:-1])
    reject("missing or unordered line", manifest, rows[::-1])
    reject("missing or unordered line", manifest, [rows[1], *rows[1:]])
    changes = (
        ("line/model", {"model": 8}),
        ("source binding", {"source_run_id": rows[0]["source_run_id"]}),
        ("shared inputs", {"shared_sha": dict(rows[1]["shared_sha"], shift_roster="f" * 64)}),
        ("model template", {"template_sha": "0" * 64}),
        ("datasets", {"dataset_count": 45}),
        ("phase links", {"phases": 15007}),
        ("duplicate wire_sha", {"wire_sha": rows[0]["wire_sha"]}),
        ("frame size", {"wire_bytes": True}),
        ("expanded size", {"v1_bytes": base.LIMITS["raw"] + 1}),
        ("invalid digest", {"source_sha": "abc"}),
    )
    for reason, changeset in changes:
        bad = deepcopy(rows)
        bad[4].update(changeset)
        reject(reason, manifest, bad)
    return 3 + len(changes)


def prices(report, rows, receipt):
    check(receipt["manifest_sha256"] == report["packed"]["manifest_sha256"], "economics receipt")
    for model in ("8", "9", "10"):
        subset = [r for r in rows if r["model"] == int(model)]
        n = sum(r["estimated_price"] for r in subset)
        check(receipt["counts"][model] == {"model_mean": n, "exact": len(subset) - n}, "rates")
    check(receipt["offsets_minutes"] == list(OFFSETS) and receipt["timezone"] == ZONE, "price offsets")
    check(
        receipt["rate_probes"] == len(OFFSETS) * len(rows)
        and receipt["unknown_finish_preserved"] == len(rows),
        "price checks",
    )
    check(sum(receipt["first_instant_after_grace"].values()) == len(rows), "due counts")


if __name__ == "__main__":
    checks = {"packet_rejections": packet_controls(), "codec_rejections": len(base.checks())}
    if sys.argv[1:] != ["--packet-only"]:
        paths = tuple(map(Path, sys.argv[1:])) or tuple(
            HERE / name for name in ("result.json", "readback.json", "prices.json")
        )
        report, probe, p = (strict_loads(path.read_bytes()) for path in paths)
        rows = verify(report, probe)
        prices(report, rows, p)
        checks.update(
            archived_lines=len(rows),
            manifest_rejections=manifest_controls(rows),
            boundary_probes=p["rate_probes"],
        )
    print(json.dumps(checks, sort_keys=True))
