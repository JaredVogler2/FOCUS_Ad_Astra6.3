"""Audit synthetic source arrivals and stable aircraft/job identities over three cuts."""

from datetime import timedelta
from hashlib import sha256
from time import perf_counter_ns

from focus.codec import canonical_bytes
from focus.data.fullscale_fixture import CUTOFF, build_staggered_fixture
from focus.simulation.benchmark_receipts import provenance
from focus.simulation.release_window import expected


def measure():
    stamps = []
    # Keep only the exact identifiers and stable source ordinals between cuts.
    seen = {}
    for delta in (0, 7, 30):
        start = perf_counter_ns()
        source = build_staggered_fixture(50, cutoff=CUTOFF + timedelta(days=delta))
        inventory = source.inventory_summary()
        wait = loaded = duplicate = new = 0
        stations = {}
        for line in inventory["lines"]:
            for row in line["stations"]:
                key = line["line"], str(row["station"])
                stations[key] = row["load_date"]
        if not delta:
            control = expected(50)
            assert inventory["all_jobs"] == control["visible_jobs"]
            for entry, item in zip(inventory["lines"], control["lines"], strict=True):
                assert entry["line"] == item["line"]
                for actual, want in zip(entry["stations"], item["stations"], strict=True):
                    assert [
                        actual[k] for k in ("station", "load_date", "baseline_jobs", "rework_jobs")
                    ] == want
        digest = sha256()
        previous = len(seen)
        for row in source.iter_rows("master_task_list"):
            line = row["LINE_NUMBER"]
            job = line, row["SHOP_ORDER_IDENTIFIER"]
            ordinal = row["RECORD_KEY"]
            value = ordinal, row["CURRENT_CONTROL_STATION"], row["PARENT_SOI"]
            if job in seen:
                assert seen[job][0] == value and seen[job][1] != delta
                duplicate += 1
            else:
                new += 1
            seen[job] = value, delta
            load = stations[line, row["CURRENT_CONTROL_STATION"]]
            if load <= source.cut_date.isoformat():
                loaded += 1
            else:
                assert not row["IS_REWORK"]
                assert load <= (source.cut_date + timedelta(days=30)).isoformat()
                wait += 1
            digest.update(canonical_bytes((job, value)))
        assert duplicate == previous
        assert inventory["all_jobs"] == len(seen) == loaded + wait == new + previous
        assert inventory["visible_aircraft"] == 50
        assert inventory["open_jobs"] == len(seen)
        stamps.append(
            {
                "cut": source.cutoff,
                "identities_sha": digest.hexdigest(),
                "source_check_ms": (perf_counter_ns() - start) // 1_000_000,
                "visible": len(seen),
                "arrivals_since_previous": new if delta else None,
                "prior_rows_unchanged": previous,
                "load_reached": loaded,
                "load_pending": wait,
                "baseline": inventory["baseline_jobs"],
                "written_repairs": inventory["rework_jobs"],
                "line_count": inventory["visible_aircraft"],
                "shortages": sum(source.affected.values()),
            }
        )
    print(canonical_bytes({"synthetic": True, **provenance(), "cuts": stamps}).decode())


if __name__ == "__main__":
    measure()
