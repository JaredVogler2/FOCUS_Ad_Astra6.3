"""Check archived counters, rollover, and a conservative V1 size floor. No fresh plan claims."""

from collections import Counter
from datetime import date, datetime, time, timedelta
from fractions import Fraction
from zoneinfo import ZoneInfo

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.contracts.runs import Edge, EvidenceRef
from focus.ids import digest_id
from focus.timebase import to_minute
from focus.validation.plan import REQUIRED_CHECKS

from .trial import HERE


def v1_floor(count):
    """Shortest V1 edge for this source. All other sections and delimiters cost extra."""
    digest = "0" * 64
    ref = EvidenceRef("DS-" + digest, 0, None, digest, digest, digest, None, None, "RUN-" + digest)
    pred, succ = "PHS-" + digest, "PHS-" + "1" * 64
    eid = digest_id("EDG", (pred, succ, "FS", 0, "SOURCE_PNET"))
    edge = Edge(
        eid,
        pred,
        succ,
        "FS",
        0,
        True,
        "TEMPLATE",
        "SOURCE_PNET",
        "FINISH <= START",
        "Y",
        None,
        None,
        (ref,),
    )
    each = len(canonical_bytes(edge))
    return {
        "links": count,
        "minimum_edge_bytes": each,
        "minimum_v1_bytes": count * each,
        "application_cap": 512 * 1024 * 1024,
    }


def read(name):
    return strict_loads((HERE / (name + ".json")).read_bytes())


def money(value):
    if type(value) is int:
        return Fraction(value)
    return Fraction(value["num"], value["den"])


def plan_summary(data):
    assert data["synthetic"] and data["source"]["datasets"] == 46
    settings = data["options"]
    result = data["result"]
    roster = result["resources"]["per_shift_roster"]
    assert all(pool["rostered"] * 85 // 100 == pool["activation_cap"] for pool in roster.values())
    assert result["resources"]["workers_across_lines"]
    assert not result["required_skips"] and not result["violations"] and result["rechecked"]
    coverage = result["coverage"]
    assert set(REQUIRED_CHECKS) == coverage.keys()
    for name, item in coverage.items():
        assert item["status"] == ("VACUOUS" if name == "E_COMMITMENT" else "CHECKED")
    lines = {r["line"]: r for r in result["lines"]}
    assert len(lines) == len(result["lines"]) == settings["lines"]
    assert result["membership_sha"] == content_sha256(tuple(sorted(lines)))
    definitions = sum(row["counts"]["baseline"] for row in lines.values())
    repairs = sum(row["counts"]["rework"] for row in lines.values())
    complete = sum(row["counts"].get("COMPLETE", 0) for row in lines.values())
    inventory = result["inventory"]
    summary = inventory["inventory"]
    dispositions = inventory["dispositions"]
    assert summary["CensusJobs"] == definitions + repairs == sum(dispositions.values())
    assert not summary["ExcludedJobs"] and not summary["QuarantinedJobs"]
    assert dispositions["VERIFIED_COMPLETE"] == complete
    assert dispositions["BLOCKED"] == sum(inventory["blocked_reasons"].values()) == 2
    assert inventory["blocked_reasons"] == {"PART_NOT_RECEIVED": 1, "STATUS_ON_HOLD": 1}
    assert inventory["aircraft_specific_repairs"] == repairs
    assert len(inventory["station_counts"]) == 4
    assert inventory["assignments"] == sum(inventory["by_phase"].values())
    graph = result["dependencies"]
    assert graph["job_edges"] == graph["template_edges"] + inventory["injected_rework_edges"]
    assert graph["phase_edges"] >= graph["job_edges"] and graph["cross_line_edges"] == 0
    assert (
        graph["completed_to_open"]
        >= graph["completed_to_started"]
        >= graph["started_before_other_release"]
        > 0
    )
    for example in graph["paired_examples"]:
        assert example["line"] != example["other_line"]
        assert example["pred_actual_finish"] <= example["successor_start"]
        assert (
            example["other_pred_release"] is None
            or example["successor_start"] < example["other_pred_release"]
        )
    economics = result["economics"]
    assert {r["line"] for r in economics["lines"]} == lines.keys()
    assert len(economics["lines"]) == len(lines)
    unknown = 0
    total = Fraction()
    for row in economics["lines"]:
        daily = money(row["daily_cents"])
        assert daily > 0 and row["pricing"] in {"exact_rate", "model_estimate"}
        due_day = date.fromisoformat(row["cs744_unload"]) + timedelta(days=3)
        due = datetime.combine(due_day, time.min, ZoneInfo("America/New_York"))
        assert row["due_local"] == due.isoformat()
        if row["finish_minute"] is None:
            unknown += 1
            assert row["delay_minutes"] is None and row["penalty_cents"] is None
        else:
            delay = max(0, row["finish_minute"] - to_minute(due))
            amount = daily * delay / 1440
            assert delay == row["delay_minutes"] and amount == money(row["penalty_cents"])
            total += amount
    assert unknown == economics["unknown_completions"] and total == money(
        economics["known_subtotal_cents"]
    )
    times = data["timing"]
    return {
        "lines": len(lines),
        "job_dispositions": dispositions,
        "unknown_completions": unknown,
        "measured_ms_excluding_generation": sum(
            r["wall_ms"] for k, r in times.items() if k != "generate_and_write_fixture"
        ),
        "peak_kib": max(r["peak_kib"] for r in times.values()),
        "warnings": result["search"]["warnings"],
    }


def verify():
    source = read("source-only")
    facts = read("source-audit")
    parity = read("stream-parity")
    assert facts["file_set_sha"] == content_sha256(source["files"])
    assert facts["files_verified"] == len(source["files"]) == 45
    assert source["fixture_bytes"] == sum(f["bytes"] for f in source["files"].values())
    assert (
        facts["statuses"]
        == source["statuses"]
        == dict(sum((Counter(l["status"]) for l in source["lines"]), Counter()))
    )
    assert sum(facts["statuses"].values()) == 375000
    assert (facts["counts"]["baseline"], facts["counts"]["rework"]) == (225000, 150000)
    assert (
        sum(l["status"].get("IN WORK", 0) for l in source["lines"])
        == source["files"]["work_progress"]["rows"]
    )
    links = sum(facts["model_degrees"][str(l["model"])]["edges"] for l in source["lines"])
    assert links == facts["line_local_edges"]["template_links"]
    floor = v1_floor(links)
    assert floor["minimum_v1_bytes"] > floor["application_cap"]
    entries = {key: read(key) for key in ("fleet", "rotated", "dense")}
    summary = {key: plan_summary(data) for key, data in entries.items()}
    initial, changed = entries["fleet"], entries["rotated"]
    assert initial["options"]["rotate"] == 0 and changed["options"]["rotate"] == 1
    assert initial["source"]["snapshot_id"] != changed["source"]["snapshot_id"]

    def membership(data):
        return {r["line"]: r for r in data["result"]["lines"]}

    a, b = membership(initial), membership(changed)
    assert a.keys() - b.keys() == {1301} and b.keys() - a.keys() == {1351}
    assert all(a[k] == b[k] for k in a.keys() & b.keys())
    assert (
        parity["reference_exact"]
        and parity["fixture_bytes"] == changed["source"]["source_fixture_bytes"]
    )
    for row in parity["lines"]:
        line = b[row["line"]]
        assert row["status"] == {
            k: v for k, v in line["counts"].items() if k not in ("baseline", "rework")
        }
    return {
        "archived_plans": summary,
        "unchanged_lines_in_rotation": len(a.keys() & b.keys()),
        "source_v1_floor": floor,
    }


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    print(canonical_bytes(verify()).decode())
