"""Read the synthetic generator's output independently, without constructing a schedule."""

from __future__ import annotations

import argparse
import json
import resource
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import file_digest
from itertools import groupby
from operator import itemgetter
from pathlib import Path
from time import perf_counter_ns, process_time_ns
from zoneinfo import ZoneInfo

from focus.codec import content_sha256, strict_loads

from .trial import HERE, limits

CHUNK = 64 * 1024
STAMP = "2026-10-26T09:40:00Z"


def _unique(items):
    result = dict(items)
    assert len(items) == len(result)
    return result


def rows(directory, manifest, name):
    """Read canonical fixture arrays only. Enforce bounded header and row size plus exact EOF."""
    decoder = json.JSONDecoder(object_pairs_hook=_unique)
    with (directory / f"{name}.json").open("r", encoding="utf-8", newline="") as stream:
        first = stream.read(CHUNK)
        header, sep, buf = first.partition(',"rows":[')
        assert sep
        metadata = strict_loads(header + "}")
        receipt = metadata["receipt"]
        count = manifest[name]["rows"]
        assert receipt["dataset"] == name and receipt["captured_at_utc"] == STAMP
        assert receipt["certified_empty"] == (count == 0)
        index = 0
        for i in range(count):
            if len(buf) - index < CHUNK:
                buf = buf[index:] + stream.read(CHUNK)
                index = 0
            if i:
                assert buf[index] == ","
                index += 1
            entry, end = decoder.raw_decode(buf, index)
            assert end - index <= CHUNK and isinstance(entry, dict)
            index = end
            yield entry
        assert buf[index:] + stream.read(3) == "]}" and not stream.read(1)


def _pnet(records):
    models = defaultdict(set)
    for row in records:
        m = row["PRED_MINOR_MODEL"]
        assert m == row["SUC_MINOR_MODEL"]
        assert row["OFFSET_MINUTES"] == 0 and row["IS_HARD"] == "Y"
        assert row["RELATIONSHIP_TYPE"] == "FINISH <= START"
        pair = row["PREDECESSOR_SOI"], row["SUCCESSOR_SOI"]
        # In this source template SOIs include a zero-padded topological ordinal.
        assert pair[0] < pair[1] and all(k.startswith(f"B-{m}-") for k in pair)
        assert pair not in models[m]
        models[m].add(pair)
    assert models.keys() == {"8", "9", "10"}
    return models


def _degrees(models, count):
    result = {}
    for model, edges in sorted(models.items()):
        keys = {f"B-{model}-{i:05}" for i in range(1, count + 1)}
        result[model] = {"edges": len(edges)}
        for name, side in (("incoming", 1), ("outgoing", 0)):
            degree = Counter(pair[side] for pair in edges)
            assert degree.keys() <= keys
            hist = Counter(str(degree[k]) for k in keys)
            assert set(hist) <= {"0", "2", "3", "4", "5"} and hist["0"]
            result[model][name] = hist
    return result


def _workdays(records, windows):
    calendar = defaultdict(dict)
    for row in records:
        line = row["LINE_NUMBER"]
        day = row["CALENDAR_DATE"]
        assert day not in calendar[line] and row["IS_ACTIVE"]
        calendar[line][day] = (row["DAY_STATUS"], row["POSITION"])
    stations = defaultdict(dict)
    for row in windows:
        section = stations[row["LINE_NUMBER"]]
        code = str(row["CONTROL_STATION"])
        assert code not in section and row["IS_ACTIVE"]
        section[code] = (row["CS_OP_LOAD"], row["CS_OP_UNLOAD"])
    positions = Counter()
    assert stations.keys() == calendar.keys()
    for line, days in calendar.items():
        active = days[STAMP[:10]]
        assert active[0] == "WORKING" and active[1] in ("0", "1", "2", "3")
        positions[active[1]] += 1
        targets = []
        for i, code in enumerate(("700", "9901", "9902", "9903")):
            four = sorted(day for day, pair in days.items() if pair == ("WORKING", str(i)))
            assert len(four) == 4
            assert stations[line][code] == (four[0], four[-1])
            targets.extend(four)
        assert (
            targets
            == sorted(day for day, pair in days.items() if day >= targets[0] and pair[0] == "WORKING")[
                :16
            ]
        )
        assert stations[line]["744"] == (targets[-1], targets[-1]) and max(days) > targets[-1]
    return positions, calendar


def _verify_historical(job, instant):
    start, end = job["ACT_START"], job["ACT_COMP"]
    status = job["SHOP_ORDER_STATUS"]
    if status == "COMPLETE":
        assert start and end and datetime.fromisoformat(start) < datetime.fromisoformat(end) <= instant
    elif status == "IN WORK":
        assert start and not end and datetime.fromisoformat(start) < instant
    else:
        assert status in ("AVAILABLE", "ON HOLD") and start is None and end is None


def _releases(graph, baseline):
    metrics = Counter()
    for predecessor, successor in graph:
        before = baseline[predecessor]["ACT_COMP"]
        after = baseline[successor]
        if after["ACT_START"]:
            assert before and before <= after["ACT_START"]
            metrics["started_with_completed_predecessor"] += 1
        if before and not after["ACT_COMP"]:
            metrics["completed_to_open"] += 1
        if not before:
            assert after["ACT_START"] is None
            metrics["open_to_open"] += 1
        metrics["template_links"] += 1
    return metrics


def check(directory, report):
    files = report["files"]
    assert report["synthetic"] is True and report["cutoff"] == STAMP
    assert len(files) == 45 and {p.name for p in directory.iterdir()} == {f"{n}.json" for n in files}
    for name, receipt in files.items():
        path = directory / f"{name}.json"
        assert path.is_file() and not path.is_symlink() and path.stat().st_size == receipt["bytes"]
        with path.open("rb") as stream:
            assert file_digest(stream, "sha256").hexdigest() == receipt["sha256"]

    def dataset(name):
        return rows(directory, files, name)

    models = _pnet(dataset("pnet_dag"))
    positions, clocks = _workdays(dataset("cday_op_plan"), dataset("cs_windows"))
    declared = {entry["line"]: entry for entry in report["lines"]}
    assert clocks.keys() == declared.keys() and len(declared) == report["options"]["lines"]
    cutoff = datetime.fromisoformat(STAMP).astimezone(ZoneInfo("America/New_York")).replace(tzinfo=None)
    profile = report["profile"]
    progress = list(dataset("work_progress"))
    open_minutes = {(r["LINE_NUMBER"], r["SOI"]): r for r in progress}
    assert len(open_minutes) == len(progress)
    starts = Counter()
    statuses = Counter()
    totals = Counter()
    checks = Counter()
    loaded = set()
    work = zip(dataset("master_task_list"), dataset("buyoff_plan"), dataset("flow_budget"), strict=True)
    repairs = zip(dataset("neo_graph_rework"), dataset("rework_classification"), strict=True)
    certs = iter(groupby(dataset("soi_cert_requirements"), itemgetter("LINE_NUMBER", "SOI_ID")))
    for line, group in groupby(work, lambda triple: triple[0]["LINE_NUMBER"]):
        assert line in declared and line not in loaded
        loaded.add(line)
        census = Counter()
        counts = Counter()
        baseline = {}
        model = str(declared[line]["model"])
        for job, buyoff, budget in group:
            soi = job["SHOP_ORDER_IDENTIFIER"]
            state = job["SHOP_ORDER_STATUS"]
            assert (
                buyoff["LINE_NUMBER"],
                buyoff["SHOP_ORDER_IDENTIFIER"],
                buyoff["SHOP_ORDER_STATUS"],
            ) == (line, soi, state)
            assert (budget["LINE_NUMBER"], budget["JOB_NUMBER"]) == (line, soi)
            cert_key, requirements = next(certs)
            assert cert_key == (line, soi)
            codes = tuple(row["CERT_CODE"] for row in requirements)
            assert 1 <= len(codes) <= 3 and codes == ("BASE", "SKILL", "RARE")[: len(codes)]
            assert job["MINOR_MODEL_IDENT"] == model
            _verify_historical(job, cutoff)
            counts[state] += 1
            if state == "IN WORK":
                mark = open_minutes.pop((line, soi))
                remaining = mark["REMAINING_ELAPSED_MINUTES"]
                performed = mark["PERFORMED_ELAPSED_MINUTES"]
                assert mark["AS_OF_UTC"] == STAMP and min(performed, remaining) > 0
                assert remaining + performed == budget["CRITICAL_FLOW_MINUTES"]
                starts["elapsed_remaining"] += remaining
                starts["elapsed_performed"] += performed
            if job["IS_REWORK"]:
                rel, cls = next(repairs)
                census["rework"] += 1
                assert soi == f"R-{line}-{census['rework']:05}"
                parent = job["PARENT_SOI"]
                assert baseline[parent]["TEAM"] == job["TEAM"]
                assert baseline[parent]["CURRENT_CONTROL_STATION"] == job["CURRENT_CONTROL_STATION"]
                assert (cls["LINE_NUMBER"], cls["CHILD_SOI"], cls["ROOT_SOI"]) == (line, soi, parent)
                assert (
                    rel["LINE_NUMBER"],
                    rel["CHILD_SOI"],
                    rel["PARENT_SOI"],
                    rel["CHILD_STATUS"],
                ) == (line, soi, parent, state)
                if baseline[parent]["ACT_START"]:
                    assert job["ACT_COMP"] and job["ACT_COMP"] <= baseline[parent]["ACT_START"]
                census["closed_repairs" if state == "COMPLETE" else "open_repairs"] += 1
            else:
                census["baseline"] += 1
                assert soi == f"B-{model}-{census['baseline']:05}" and job["PARENT_SOI"] is None
                baseline[soi] = job
                census["closed_baseline" if state == "COMPLETE" else "open_baseline"] += 1
        assert counts == declared[line]["status"] and census["open_baseline"] > 0
        assert (
            census["baseline"] == profile["baseline_tasks"]
            and census["rework"] == profile["rework_tasks"]
        )
        statuses.update(counts)
        totals.update(census)
        checks.update(_releases(models[model], baseline))
    assert next(repairs, None) is None and next(certs, None) is None and not open_minutes
    assert statuses == report["statuses"] and loaded == declared.keys()
    return {
        "source_only": True,
        "file_set_sha": content_sha256(files),
        "files_verified": len(files),
        "counts": totals,
        "statuses": statuses,
        "continuations": starts,
        "positions": positions,
        "model_degrees": _degrees(models, profile["baseline_tasks"]),
        "line_local_edges": checks,
    }


def main():
    limits()
    resource.setrlimit(resource.RLIMIT_AS, (185_000_000, 185_000_000))
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--receipt", type=Path, default=HERE / "source-only.json")
    args = parser.parse_args()
    start = perf_counter_ns()
    cpu = process_time_ns()
    output = check(args.directory, strict_loads(args.receipt.read_bytes()))
    output.update(
        wall_ms=(perf_counter_ns() - start) // 1_000_000,
        cpu_ms=(process_time_ns() - cpu) // 1_000_000,
        peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    print(json.dumps(output, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
