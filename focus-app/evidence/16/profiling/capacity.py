"""Compute the upper bound for regular rework capacity in the synthetic position fixture."""

from collections import Counter, defaultdict
from fractions import Fraction
from math import ceil

from focus.calendar import CalendarService, ShiftPolicy, admit_line_calendars
from focus.config import load_settings
from focus.data.duration_gauge import continuous_quantile
from focus.engine.ledger import activation_fraction
from focus.policy import load_policy_set
from focus.simulation.position_trial import build_position_fixture
from focus.timebase import to_minute


def estimate():
    # Use the small job sample for the shared calendars, roster and duration episodes.
    # This never loads or schedules all 375,000 jobs.
    lines = 50
    count = 3000
    team = "PROD-B"
    sample = build_position_fixture(lines)
    policy = load_policy_set(load_settings({})).planning
    rows = {key: dataset["rows"] for key, dataset in sample.datasets.items()}
    aircraft = sorted({j["LINE_NUMBER"] for j in rows["master_task_list"]})
    assert len(aircraft) == lines
    crews = {(j["LINE_NUMBER"], j["JOB_NUMBER"]): j["TOTAL_MECHANICS"] for j in rows["flow_budget"]}
    jobs = [j for j in rows["master_task_list"] if j["IS_REWORK"]]
    assert {j["TEAM"] for j in jobs} == {team}
    assert {crews[j["LINE_NUMBER"], j["SHOP_ORDER_IDENTIFIER"]] for j in jobs} == {2}
    assert {j["REWORK_CLASS"] for j in rows["rework_classification"]} == {"NC"}

    assert policy.str("duration.default_statistic") == "P75"
    episodes = defaultdict(list)
    for row in rows["duration_episodes"]:
        assert (row["TEAM"], row["CREW"], row["REWORK_CLASS"]) == (team, 2, "NC")
        episodes[row["MODEL"]].append(Fraction(row["ELAPSED_MINUTES"]))
    pooled = [x for cohort in episodes.values() for x in cohort]
    estimates = {
        ceil(continuous_quantile(sorted(values), Fraction(3, 4)))
        for values in [*episodes.values(), pooled]
    }
    assert estimates == {52}
    elapsed = estimates.pop()
    demand = lines * count * 2 * elapsed

    calendars = admit_line_calendars(rows["cday_op_plan"], policy, aircraft)
    calendar = CalendarService(calendars, ShiftPolicy.from_policy(policy), "DEMO")
    # Shifts are physical. Count a shared shift only once for the entire fleet.
    shifts = {
        s.id: s for line in calendars for s in calendar.line_shifts(line, to_minute(sample.cutoff))
    }
    assert not rows["ot_authorizations"]
    roster = Counter(r["SHIFT_NUMBER"] for r in rows["shift_roster"] if r["TEAM"] == team)
    assert all(roster[s.number] == 8 for s in shifts.values())
    numerator, denominator = activation_fraction(policy)
    seats = 8 * numerator // denominator
    regular = sum(s.regular_cap for s in shifts.values())
    capacity = regular * seats

    print(
        f"Sample: {lines} aircraft, {len(jobs)} rework rows. Cohort and pooled rounded P75: {elapsed} min."
    )
    print(f"All-open scenario: {lines} x {count} x 2 x {elapsed} = {demand:,} person-minutes.")
    print(
        f"{team}: 8 people per shift number x {numerator}/{denominator} -> {seats} active. Zero approved OT."
    )
    print(
        f"{len(shifts)} unique shifts, by regular minutes: {dict(sorted(Counter(s.regular_cap for s in shifts.values()).items()))}"
    )
    print(f"Upper bound: {regular:,} x {seats} = {capacity:,} person-minutes.")
    print(f"Rework demand / upper bound: {demand / capacity:.2f}x.")


if __name__ == "__main__":
    estimate()
