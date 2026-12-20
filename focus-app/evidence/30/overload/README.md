# Shared-crew overload test

The [study](study.py) holds 6,200 open synthetic orders across 50 aircraft, using a single production team and a separate inspection team. Each arm has 800 baseline orders and 5,400 written repairs, all available at the initial cut, with no initial part shortages. Use all configured search limits and automatic intra-day repairs. The reference roster has 30 mechanics per shift. The constrained roster has ten. Both have four inspectors per shift. The question is how unreleased work, deferrals, prior commitments and unknown delivery prices survive three successive cuts under inadequate capacity. This extreme case is excluded from timing baselines, scoring comparisons and estimates of actual factory demand.

The [design check](test_overload_design.py) read 32,500 baseline and 561,600 repair person-minutes. Even assuming full activation, no leave, every day open, every person qualified and the full overtime limit, the smaller crew could provide at most 386,400 person-minutes across the 28-day calendar. Actual eligible time will be lower. The reference ceiling is 1,159,200 person-minutes. That upper bound alone proves no particular order is feasible.

Initially the comparison omitted the person-to-team relation from the expected roster changes. Checking it exposed another problem. Rebuilding a smaller roster changed the generated expiry dates of retained people. The isolated input factory now takes the exact subset of reference certifications and checks all four personnel relations. Only roster, team mapping, scheduled attendance and holdings vary. The remaining 41 source digests agree. Pre-shift admission excludes shift-start attendance. Downstream completion, absence, disruption and rework feedback can differ. The same planner, validator and policy run in both arms.

From a clean `focus-app/` checkout, select a new private directory with `out`. Run the reference first. A failed arm keeps its existing files.

```sh
mkdir "$out" || exit 1
export PYTHONHASHSEED=42
nice -n 8 python -m evidence.30.overload.study "$out" reference || exit 1
nice -n 8 python -m evidence.30.overload.study "$out" overload || exit 1
```

Retain partial failures, cold input digests, both purposes, every commitment outcome and every reason for unresolved jobs. A deadline invalidates repeatability. The study may describe independently validated deferrals even on such a run. Do not use that run as a timing, score or deterministic replay control.
