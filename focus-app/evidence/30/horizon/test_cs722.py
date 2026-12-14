"""Check the archived CS722 census and five forecasts without rerunning the solver."""

import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from fractions import Fraction
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from focus.calendar import ShiftPolicy, build_shift
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import load_settings
from focus.data.inspections import final_minutes, ip_minutes
from focus.policy import load_policy_set
from focus.validation.plan import REQUIRED_CHECKS

study = import_module("evidence.30.horizon.cs722")
HERE = Path(__file__).resolve().parent
ARCHIVE = HERE / "cs722.json"
DENSE = HERE.parent / "dated/50/native.json"
SHA = "dc69f5320fe2886374195f72b3bcbc8d5c70e8cf22e5a1cae589b5d97f5e900e"
CUT = date(2026, 10, 26)
CASES = ("control", "damage", "kit", "duration", "combined")
CHANGES = {"damage": {"extra_nc": 60}, "kit": {"kit_rows": 4}, "duration": {"longer_baseline": 1168}}
TIMINGS = ("admission_ns", "solve_ns", "cpu_ns")


def _read(path):
    return strict_loads(path.read_bytes())


def _stable(doc):
    observations = [doc["peak_mib"], *(r[k] for r in doc["scenarios"] for k in TIMINGS)]
    if any(type(v) is not int or v <= 0 for v in observations):
        raise ValueError("Missing timing or memory measurement")
    fixed = {k: v for k, v in doc.items() if k not in ("hardware", "peak_mib")}
    fixed["packages_sha"] = doc["hardware"]["packages_sha"]
    fixed["scenarios"] = [{k: v for k, v in r.items() if k not in TIMINGS} for r in doc["scenarios"]]
    return canonical_bytes(fixed)


def check_replay(path):
    original = _read(ARCHIVE)
    if content_sha256(original) != SHA or _stable(_read(path)) != _stable(original):
        raise ValueError("CS722 census, scenario inputs, forecasts or validation evidence changed")


def test_cut_and_experiment_identity():
    doc = _read(ARCHIVE)
    assert content_sha256(doc) == SHA
    assert doc["commit"] == "6f9ed40f0695ee93a47bae39d2770be6ddae27ea"
    assert doc["synthetic"] and doc["dirty"] is doc["published"] is doc["solver"] is False
    assert doc["max_moves"] == doc["max_repairs"] == 0
    assert doc["peak_mib"] == 561
    assert doc["spec"] == strict_loads(canonical_bytes(study.PROFILE))
    assert study.PROFILE.stations == (700, 9901, 722, 9903)
    assert study.PROFILE.profile.rework_split() == (4, 4, 16, 16)
    rows = doc["scenarios"]
    assert tuple(r["case"] for r in rows) == CASES
    assert len({r["snapshot"] for r in rows}) == 5
    assert len({r["facts"]["decision_digest"] for r in rows}) == 5
    for key in ("policy", "roster_sha", "cut"):
        assert len({r[key] for r in rows}) == 1
    local = ZoneInfo("America/New_York")
    cut = datetime.fromisoformat(rows[0]["cut"]).astimezone(local)
    assert cut.isoformat() == "2026-10-26T05:40:00-04:00"
    shift = build_shift(
        CUT, 1, ShiftPolicy.from_policy(load_policy_set(load_settings({})).planning), "DEMO"
    )
    assert (shift.start, shift.end) == (29883480, 29883990)
    snapshot = SimpleNamespace(cutoff=cut, sections={"calendars": SimpleNamespace(timezone=local.key)})
    assert [study.boundary(snapshot, day) for day in (3, 14, 21)] == [29887440, 29903340, 29913420]


def test_dense_census_against_independent_station_dates():
    census = _read(ARCHIVE)["census"]
    # The older dense receipt has the same station load dates by position, before CS722 was named.
    lines = _read(DENSE)["release_window"]["lines"]
    assert len(lines) == 50
    assert sum(station[2] for line in lines for station in line["stations"]) == 189000
    assert [row["released"] for row in census] == [214697, 211350, 204675, 201347]
    for row, weights in zip(census, study.RATIOS, strict=True):
        assert row["weights"] == list(weights)
        lifetime = [3000 * value // sum(weights) for value in weights]
        assert row["lifetime_per_aircraft"] == lifetime and sum(lifetime) == 3000
        writes = [Counter() for _ in range(4)]
        for line in lines:
            for i, (_, load, _, _) in enumerate(line["stations"]):
                day = date.fromisoformat(load)
                workdays = [day + timedelta(days=n) for n in range(7)]
                workdays = [d for d in workdays if d.weekday() < 5][:4]
                writes[i].update(workdays[j % 4] for j in range(lifetime[i]))
        assert row["written"] == [sum(n for d, n in daily.items() if d <= CUT) for daily in writes]
        assert row["released"] - sum(row["written"]) == row["baseline"] == 189000
        assert row["unwritten"] == 150000 - sum(row["written"])
        adds = row["future_cumulative_additions"]
        assert sorted(map(int, adds)) == [1, 3, 7, 14, 21, 28, 60]
        for lag, counts in adds.items():
            end = CUT + timedelta(days=int(lag))
            assert counts == [sum(n for d, n in daily.items() if CUT < d <= end) for daily in writes]
        assert sum(adds["60"]) == row["unwritten"]


@pytest.mark.parametrize("name", CASES)
def test_scenario_sources_and_person_minutes(name):
    row = _read(ARCHIVE)["scenarios"][CASES.index(name)]
    source, changes = study.source_case(name)
    expected = CHANGES.get(name, {})
    if name == "combined":
        expected = CHANGES["damage"] | CHANGES["kit"] | CHANGES["duration"]
    assert changes == row["input_changes"] == expected
    orders = {
        (o["LINE_NUMBER"], o["SHOP_ORDER_IDENTIFIER"]): o for o in source.iter_rows("master_task_list")
    }
    assert len(orders) == row["fleet"]["all_jobs"] == 2897 + changes.get("extra_nc", 0)
    assert sum(o["IS_REWORK"] for o in orders.values()) == row["repairs"] == len(orders) - 2688
    late = {k for k, o in orders.items() if o["CURRENT_CONTROL_STATION"] in ("722", "9903")}
    assert sum(not orders[k]["IS_REWORK"] for k in late) == 1168
    existing = [(line, job) for line, job in late if job.startswith("R-")]
    assert len(existing) == 96
    extra = {(line, job) for line, job in orders if job.startswith("EXTRA-")}
    if "extra_nc" in changes:
        selected = set()
        for line, job in existing:
            index = 64 + int(job.split("-")[-1]) - 1
            if index % 2 == 0:
                selected.add((line, f"EXTRA-{line}-{index}"))
        assert selected == extra
        assert Counter(orders[k]["CURRENT_CONTROL_STATION"] for k in extra) == {"722": 52, "9903": 8}
    else:
        assert not extra
    kit = [r for r in source.iter_rows("etracs_active") if r["ITEM_NUMBER"] == study.KIT]
    assert sorted(r["LINE_NUMBER"] for r in kit) == [1211, 1212, 1213, 1214]
    assert {r["ETRAC_ECD"] for r in kit} == (
        {"2026-11-06"} if "kit_rows" in changes else {"2026-10-30"}
    )
    policy = load_policy_set(load_settings({})).planning
    minutes = Counter()
    for flow in source.iter_rows("flow_budget"):
        key = flow["LINE_NUMBER"], flow["JOB_NUMBER"]
        assert flow["TOTAL_LABOR_MINUTES"] == flow["TOTAL_MECHANICS"] * flow["CRITICAL_FLOW_MINUTES"]
        if not orders[key]["IS_REWORK"]:
            standard = source.operations[int(key[1].split("-")[-1]) - 1].minutes
            if "longer_baseline" in changes and key in late:
                standard = (standard * 6 + 4) // 5
            assert flow["CRITICAL_FLOW_MINUTES"] == standard
        minutes[key] += flow["TOTAL_LABOR_MINUTES"]
    for buyoff in source.iter_rows("buyoff_plan"):
        key = buyoff["LINE_NUMBER"], buyoff["SHOP_ORDER_IDENTIFIER"]
        if buyoff["IN_PROCESS_QUALITY_INSP"]:
            minutes[key] += ip_minutes(policy)  # One budget across the job's in-process holds.
        if buyoff["FINAL_QUALITY_INSP"]:
            minutes[key] += final_minutes(policy)
    assert minutes.keys() == orders.keys()
    assert sum(minutes.values()) == row["all_person_minutes"]
    assert sum(minutes[k] for k in orders if orders[k]["IS_REWORK"]) == row["repair_person_minutes"]


def _fraction(value):
    return Fraction(value["num"], value["den"])


def test_price_every_aircraft_by_minute_after_two_full_local_days():
    reference = _read(DENSE)["purposes"]["FORECAST"]["deliveries"]
    rows = _read(ARCHIVE)["scenarios"]
    assert len(reference) == 50 and sum(o["model_estimate"] for o in reference) == 10
    for row in rows:
        total = Fraction()
        late = minutes = 0
        for (line, due, finish, rate, penalty), original in zip(
            row["outcomes"], reference, strict=True
        ):
            assert line == original["line"] and rate == original["daily_rate_cents"]
            day = date.fromisoformat(original["cs744_unload"]) + timedelta(days=3)
            instant = datetime.combine(day, datetime.min.time(), ZoneInfo("America/New_York"))
            assert due == int(instant.timestamp()) // 60
            delay = max(finish - due, 0)
            late += delay > 0
            minutes += delay
            assert _fraction(penalty) == _fraction(rate) * delay / 1440
            total += _fraction(penalty)
        longer = "longer_baseline" in row["input_changes"]
        assert late == row["late_aircraft"] == 18
        assert minutes == row["late_minutes"] == (93523 if longer else 93452)
        assert total == _fraction(row["facts"]["known_cents"])
        assert round(total) == (436752308 if longer else 436417569)
    control, damage, kit, duration, combined = [r["outcomes"] for r in rows]
    assert control == kit
    assert [(d[0], d[2] - c[2]) for c, d in zip(control, damage, strict=True) if c != d] == [
        (1205, 495)
    ]
    assert [o[4] for o in duration] == [o[4] for o in combined]
    finish_changes = [d[2] - c[2] for c, d in zip(control, duration, strict=True)]
    assert sum(v > 0 for v in finish_changes) == 31
    assert sum(v < 0 for v in finish_changes) == 5
    delta = sum(_fraction(d[4]) - _fraction(c[4]) for c, d in zip(control, duration, strict=True))
    assert round(delta) == 334739


def test_complete_forecasts_and_phase_comparisons():
    controls = [640, 1258, 2068, 2617]
    changes = [
        (0, 0, 0, 0),
        (357, 895, 941, 941),
        (0, 0, 20, 20),
        (245, 770, 1197, 1462),
        (428, 995, 1454, 1719),
    ]
    first_shift_counts = [(640, 0, 0), (676, 36, 72), (640, 0, 0), (626, 19, 5), (678, 36, 74)]
    for row, expected, first in zip(
        _read(ARCHIVE)["scenarios"], changes, first_shift_counts, strict=True
    ):
        shift = row["starts"]["first_shift"]
        assert (shift["trial"], shift["missing"], shift["added"]) == first
        fleet, facts, engine = row["fleet"], row["facts"], row["engine"]
        assert fleet["aircraft"] == 50 and fleet["people"] == 912 and row["shortages"] == 405
        assert engine["used"] == "native" and engine["calls"]["rust"] > 0 and engine["fallbacks"] == 0
        assert facts["required_skips"] == facts["violations"] == facts["unpriced"] == 0
        counts = facts["checks"]
        assert set(counts) == set(REQUIRED_CHECKS) and counts["E_COMMITMENT"] == 0
        assert all(n > 0 for k, n in counts.items() if k != "E_COMMITMENT")
        assert counts["E_INVENTORY"] == facts["dispositions"] == fleet["open_jobs"] == fleet["all_jobs"]
        assert counts["V2"] == fleet["edges"]
        assert counts["V3"] == fleet["phases"] - fleet["all_jobs"]
        assert counts["V6"] == facts["duties"]
        assert counts["E_CS"] == 168 and counts["E_ECONOMICS"] == 50
        assert all(counts[k] == facts["assignments"] for k in ("V1", "V4", "V5", "E_CAPABILITY"))
        hashes = [facts[k] for k in ("candidate_sha", "proof_sha", "decision_digest")]
        assert len(facts["retained"]) == 2
        for candidate, proof in facts["retained"]:
            hashes.extend((candidate, proof))
        assert len(set(hashes)) == 7 and all(re.fullmatch("[a-f0-9]{64}", h) for h in hashes)
        for key, limit, changed in zip(
            ("first_shift", "3", "14", "21"), controls, expected, strict=True
        ):
            stats = row["starts"][key]
            assert stats["control"] == limit
            assert stats["trial"] == limit - stats["missing"] + stats["added"]
            assert stats["changed"] == changed <= limit - stats["missing"]
            assert max(stats["crew_changed"], stats["time_changed"]) <= changed
            assert stats["trial"] <= counts["V3"]


@pytest.mark.parametrize("alter", ["census", "proof", "timing"])
def test_replay_rejects_changes(tmp_path, alter):
    doc = _read(ARCHIVE)
    row = doc["scenarios"][0]
    row["solve_ns"] += 1
    path = tmp_path / "repeat.json"
    path.write_bytes(canonical_bytes(doc))
    check_replay(path)
    if alter == "census":
        doc["census"][2]["written"][2] += 1
    elif alter == "proof":
        row["facts"]["required_skips"] = 1
    else:
        row["solve_ns"] = 0
    path.write_bytes(canonical_bytes(doc))
    with pytest.raises(ValueError, match="changed|measurement"):
        check_replay(path)


if __name__ == "__main__":
    check_replay(Path(sys.argv[1]))
    print("CS722 census, source changes, forecasts, validation hashes and engine counters match.")
