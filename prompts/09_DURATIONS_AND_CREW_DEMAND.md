# Prompt 09 — Durations, crew demand and SQL statistics

> Stage 09 of 31 · Needs: 06 (admitted source runs and snapshots), 08 (job teams and requirement bundles) · Produces:
> `focus/data/durations.py`, `focus/data/duration_gauge.py`, the `DurationEstimate` contract, the snapshot's duration
> section, the projection rows `focus.SnapshotDurationEpisode` / `focus.SnapshotDurationStatistic` and the duration columns
> of `focus.SnapshotJob`, the SQL parity view, the `duration-stats` CLI · Requirement IDs: C08, C09, C14 (and C59 for
> the SQL objects) · Acceptance cases: A15, A16, A17, A18 (plus A221–A224 proposed in §9)

## 1. Why this stage matters

Every placement the scheduler makes is `start + elapsed minutes` with `crew` distinct people on the job at once. If the
elapsed minutes are wrong, every downstream date, delivery forecast and late-delivery dollar is wrong; if the crew
size is wrong, the plan is either infeasible on the floor (too few people) or wastes the scarcest resource (too many).
If units are confused — person-minutes taken as elapsed minutes, or effort divided by "the current crew" — the plan is
silently wrong while every test still passes.

This stage turns two kinds of evidence into exact, auditable estimates:

1. **Flow standards** (`WEB_APP.FOCUS_FLOW_BUDGET`) for normal work: `CRITICAL_FLOW_MINUTES` is the elapsed duration and
   `TOTAL_MECHANICS` is the number of mechanics that must be on the job **at the same time** (owner decision OD-01,
   2026-10-31, label `owner_decision`).
2. **Completed rework episodes** (NC, PU, CI) for rework jobs: the scheduled elapsed duration is the **P75 of comparable
   completed active-elapsed episodes** (user requirement), never a flat number, never person effort, never effort ÷ crew.

It also satisfies the user's requirement that SQL Server computes and keeps the descriptive statistics (P50, P55, mean,
P75, P90) with a future toggle of the selected statistic (C09). Missing evidence makes a job **unavailable with a reason
code**. There is no default duration and no default crew — ever.

## 2. Read first

| Read | Why |
| --- | --- |
| `docs/reference/06_SCHEDULING_CONSTRAINTS.md` groups **G04, G05, G06** | The constraint groups this stage owns and how V1/V5 prove them |
| `docs/reference/09_DATA_SOURCES.md` — `flow_budget`, `work_progress`, `rework_classification`, `duration_episodes`, `clock_observations`, `actual_labor`, `labor_shift` | Every input column and its gap codes |
| `docs/sql/01_source_web_app.md` — `WEB_APP.FOCUS_FLOW_BUDGET`, `FOCUS_ACTUAL_LABOR`, `FOCUS_LABOR_SHIFT` | Verified source types (read-only) |
| `docs/sql/02_landing_supplemental_feeds.md` — `focus_stage.DurationEpisode`, `focus_stage.ClockObservation`, `focus_stage.ReworkClassification`, `focus_stage.WorkProgress`, `focus_stage.ProducerReceipt` | The producer feeds you read |
| `docs/sql/05_focus_snapshot_work.md` — `focus.SnapshotJob`, `focus.SnapshotDurationEpisode`, `focus.SnapshotDurationStatistic` | The projection rows you write |
| `docs/reference/03_POLICY_REGISTRY.md` — every `duration.*` key | Values and authority labels (never hard-code them) |
| `docs/reference/04_DECISIONS_AND_LESSONS.md` — OD-01, OD-02, OD-08, the duration lessons | What is decided and what is open |
| `docs/reference/13_ACCEPTANCE_CATALOG.md` — A15–A18 | Exact acceptance wording |
| `docs/reference/14_SYNTHETIC_FIXTURES.md` — the duration fixture (30 episodes per class, the clock-union demo) | Expected numbers for your tests |

## 3. Inputs you can rely on

From stage 06 (one admitted, immutable source run per snapshot):

- The captured rows of `flow_budget`, `work_progress` (`focus_stage.WorkProgress`), `rework_classification`
  (`focus_stage.ReworkClassification`), `duration_episodes` (`focus_stage.DurationEpisode`) and `clock_observations`
  (`focus_stage.ClockObservation`), each with its capture status (`ROWS`, `CERTIFIED_EMPTY`, `EMPTY_UNCERTIFIED`,
  `FAILED`, `NOT_PROBED`) and its `SourceDatasetId` for evidence references.
- The census jobs (stage 05/06): `JobKey`, `LineNumber`, native SOI, `StatusClass` (`OPEN`, `IN_PROGRESS`,
  `TERMINAL_COMPLETE`, …), `Team`, `MinorModel`, `IS_REWORK`, and the rework classification/root from the link resolution
  (stage 11 uses the same rows; this stage needs only `ReworkClass`).
- The snapshot cutoff (`SourceRun.CutoffUtc`) and the active policy revision.

From stage 08: the job's team (the duration group key uses the team text exactly as the census carries it).

## 4. Deliverables

### 4.1 `focus/data/durations.py` — the only producer of duration estimates

```python
@dataclass(frozen=True, slots=True)
class FlowStandard:
    line: int; job_number: str                      # exact composite key (LINE_NUMBER, JOB_NUMBER)
    critical_flow_minutes: int | None               # elapsed minutes (NOT person-minutes)
    total_mechanics: int | None                     # simultaneous crew (OD-01)
    primary_mechanic_count: int | None; primary_mechanic_duration: int | None
    assist_count: int | None; assist_labor_minutes: int | None
    total_labor_minutes: int | None                 # person-minutes
    duration_source: str | None; load_timestamp: str
    evidence: EvidenceRef

def flow_index(rows) -> tuple[dict[tuple[int, str], FlowStandard], dict[tuple[int, str], str]]:
    """(index, conflicts). Identical repeats on the 8 standard fields collapse (latest LOAD_TIMESTAMP kept);
    any difference removes the key and records FLOW_CONFLICT naming the differing fields."""

@dataclass(frozen=True, slots=True)
class DurationEstimate:
    job_id: str
    elapsed_minutes: int                    # whole scheduling minutes (ceiling applied after the statistic was chosen)
    precise_elapsed: Fraction               # the exact value before the ceiling (kept for audit and slack)
    crew_size: int                          # simultaneous distinct people (>= 1)
    standard_person_minutes: int            # per policy duration.standard_effort_basis
    basis: Literal["FLOW_CRITICAL_MINUTES", "REMAINING_ELAPSED", "ELAPSED_ACTIVE_EPISODES"]
    statistic: str | None                   # e.g. "P75" for rework; None otherwise
    statistic_id: str | None                # DUR-… when basis is ELAPSED_ACTIVE_EPISODES
    group_level: Literal["EXACT", "CLASS_TEAM", "CLASS"] | None
    policy_id: str
    source_hash: str                        # SHA-256 of the exact inputs used
    evidence: tuple[EvidenceRef, ...]

@dataclass(frozen=True, slots=True)
class Unavailable:
    job_id: str
    reasons: tuple[str, ...]                # "CODE: detail", first one is the disposition's first reason
    crew_size: int | None                   # sourced TOTAL_MECHANICS when valid (> 0), else None — never 1 by default

def resolve(job: CensusJob, policy: Policy, snapshot: SnapshotInputs) -> DurationEstimate | Unavailable: ...
def resolve_all(census, policy, snapshot) -> dict[str, DurationEstimate | Unavailable]: ...
```

### 4.2 `focus/data/duration_gauge.py` — clocks, episodes and statistics (exact arithmetic)

```python
def revision_rank(revision: str) -> tuple[int, int, bytes]: ...       # whole numbers outrank text, then larger wins
def admit_latest_revisions(rows) -> list[ClockRow]: ...              # latest SourceRevision per SourceEventKey; voided removed
def interval_union(intervals: Iterable[tuple[int, int]]) -> list[tuple[int, int]]: ...   # running-max islands, µs
def union_length(intervals) -> int: ...
def episode_metrics(clocks: Sequence[ClockRow]) -> EpisodeMetrics: ...   # active, effort, cycle, gaps, crew profile, peak
def continuous_quantile(ordered: Sequence[Fraction], p: Fraction) -> Fraction: ...
def quantile_interval(ordered: Sequence[Fraction], p: Fraction, level: Fraction) -> tuple[Fraction, Fraction, Fraction] | None: ...
def admit_episodes(rows, policy, cutoff) -> tuple[list[Episode], list[ExcludedEpisode]]: ...
def compute_statistics(episodes, excluded, policy, cutoff, policy_id) -> list[DurationStatistic]: ...
def statistic_for(job, statistics, policy) -> DurationStatistic | None: ...    # exact group, then duration.group_fallback
def display_minutes(value: Fraction) -> Decimal: ...                  # 6 dp, ROUND_HALF_EVEN (one rule everywhere)
```

### 4.3 Snapshot section and projection rows

- The `PlanningSnapshot` payload gains `durations = {estimates: {job_id: DurationEstimate|Unavailable}, statistics:
  [DurationStatistic], episodes: [Episode|ExcludedEpisode], flow_conflicts: {...}}` with exact Fractions encoded as
  `{num, den}` (canonical JSON, stage 02).
- Your mappers in `focus/data/work_projection.py` (the one S05 writer, completed in prompt 12 §4.4 and called by stage
  06's projection step) produce one `focus.SnapshotDurationEpisode` row per offered episode, one
  `focus.SnapshotDurationStatistic` row per group, and the duration columns of `focus.SnapshotJob`
  (`CriticalFlowMinutes`, `TotalMechanics`, `PrimaryMechanicCount`, `AssistCount`, `TotalLaborMinutes`, `CrewDemand`,
  `DurationBasis`, `ScheduledElapsedMinutes`, `StandardPersonMinutes`, `DurationStatisticId`, `DurationGroupLevel`).
  Values in `…Display`/`…Minutes decimal(19,6)` columns use `display_minutes` (6 dp half-even); the exact Fraction stays in
  the payload. Use the bulk path (stage 04: `fast_executemany` or OPENJSON batches ≤ 10,000 rows).
- Column map. `SnapshotDurationEpisode`: `EpisodeSeq` ← offer order (admitted then excluded, each sorted by episode key
  and revision); `EpisodeKey`, `ReworkClass`, `Team`, `MinorModel`, `Crew`, `SourceStatus`, `CompletedAtUtc` ← the
  episode row; `ActiveElapsedMinutesDisplay`, `PersonEffortMinutesDisplay`, `CycleMinutesDisplay` ← `display_minutes` of
  active elapsed, person effort and cycle; `Admitted` ← 1/0; `ExclusionReason` ← the exclusion code (NULL when admitted);
  `SourceEvidenceRef` ← `<dataset>#<ordinal>`. `SnapshotDurationStatistic`: `StatisticId` ← `DUR-` id; `PolicyId`;
  `GroupLevel`, `ReworkClass`, `Team`, `MinorModel`, `Crew` ← the group key (NULL above its level); `GroupKeySha` ←
  SHA-256 of the canonical group key; `MeasurementBasis` ← `ELAPSED_ACTIVE`; `RawCount`, `AdmittedCount`,
  `ExcludedCount`, `ExclusionsJson` ← counts and `{reason: count}`; `MeanMinutes`, `P50Minutes`, `P55Minutes`,
  `P75Minutes`, `P90Minutes`, `P75LowerMinutes`, `P75UpperMinutes`, `ConfidenceLevel` ← `display_minutes` of the exact
  values and the `quantile_interval` bounds and level; `SampleStartUtc`/`SampleEndUtc` ← oldest/newest admitted
  completion; `Sufficient`, `Stale`, `Usable` ← R9.16; `SelectedStatistic`, `SelectedMinutes`, `ScheduledTicks` ← R9.18
  (ticks NULL when unusable); `SourceSha`, `MethodSha` ← hashes of the admitted inputs and of the method parameters.

### 4.4 SQL objects (provided: `sql/programmability/11_durations.sql`, engine-tested by `sql/tests/11_duration_parity_test.sql`)

1. **Parity view** `focus.vDurationStatisticSql` — already in this repository; install it with the rest of the
   programmability, do not rewrite it. SQL Server recomputes the descriptive statistics from
   `focus.SnapshotDurationEpisode` (admitted rows) for the three group levels with `PERCENTILE_CONT` (the same continuous
   definition):

   ```sql
   CREATE OR ALTER VIEW focus.vDurationStatisticSql AS
   WITH Ep AS (
       SELECT SnapshotId, ReworkClass, Team, MinorModel, Crew, ActiveElapsedMinutesDisplay AS X
       FROM focus.SnapshotDurationEpisode WHERE Admitted = 1
   ), Grouped AS (
       SELECT SnapshotId, 'EXACT' AS GroupLevel, ReworkClass, Team, MinorModel, Crew, X FROM Ep
        WHERE Team IS NOT NULL AND MinorModel IS NOT NULL AND Crew IS NOT NULL
       UNION ALL SELECT SnapshotId, 'CLASS_TEAM', ReworkClass, Team, NULL, NULL, X FROM Ep WHERE Team IS NOT NULL
       UNION ALL SELECT SnapshotId, 'CLASS', ReworkClass, NULL, NULL, NULL, X FROM Ep
   )
   SELECT DISTINCT SnapshotId, GroupLevel, ReworkClass, Team, MinorModel, Crew,
          COUNT(*) OVER (PARTITION BY SnapshotId, GroupLevel, ReworkClass, Team, MinorModel, Crew) AS AdmittedCount,
          AVG(CONVERT(decimal(28,12), X)) OVER (PARTITION BY SnapshotId, GroupLevel, ReworkClass, Team, MinorModel, Crew) AS MeanMinutes,
          PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY X) OVER (PARTITION BY SnapshotId, GroupLevel, ReworkClass, Team, MinorModel, Crew) AS P50Minutes,
          PERCENTILE_CONT(0.55) WITHIN GROUP (ORDER BY X) OVER (PARTITION BY SnapshotId, GroupLevel, ReworkClass, Team, MinorModel, Crew) AS P55Minutes,
          PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY X) OVER (PARTITION BY SnapshotId, GroupLevel, ReworkClass, Team, MinorModel, Crew) AS P75Minutes,
          PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY X) OVER (PARTITION BY SnapshotId, GroupLevel, ReworkClass, Team, MinorModel, Crew) AS P90Minutes
   FROM Grouped;
   ```

   `focus.usp_CheckDurationParity @SnapshotId` compares the view with `focus.SnapshotDurationStatistic` (same group key)
   and returns every row whose `ABS(difference) > 0.000001` for any statistic, or whose `AdmittedCount` differs. The
   source worker runs it after the projection write; any returned row raises readiness gap `DURATION_SQL_PARITY_DRIFT`
   (scope DATASET, effect `BLOCKS_RUN` in CI and fixture mode; the live effect is `BLOCKS_EXECUTABLE` until the owner
   decides). PERCENTILE_CONT returns `float`: compare after `CONVERT(decimal(19,6), …)`. Your CI runs it on the fixture on a
   disposable SQL Server 2022 (requirement C59).
2. Grants: `focus_source_worker` INSERT on the two duration projection tables and EXECUTE on the parity procedure;
   `focus_app_reader` SELECT on the tables and the view. Use the role matrix (`schema/roles.yaml` in this repository).

### 4.5 CLI

```
python -m focus.cli duration-stats --source-run <id> [--episode <key>] [--measurement elapsed] [--policy <id>] [--json]
```

Prints, with receipts: for `--episode`, the union metrics from `focus_stage.ClockObservation` (active, effort, cycle,
islands, gaps, peak crew, voided/invalid counts); otherwise every group's statistics, sufficiency, staleness, the P75
interval and the parity result. Exit codes: 0 ok; 2 a group the census needs is unusable; 3 parity drift; 1 error.

## 5. Rules

**Flow standards and crew**

- **R9.1 (C08, C14)** Look standards up by the exact composite key `(LINE_NUMBER, JOB_NUMBER)` — the same job number on two
  lines is two standards (fixture `FGI`: 30 min on line 1301, 40 min on line 1302). Never trim, case-fold or prefix-match.
- **R9.2 (C14)** The crew demand of every WORK phase is `TOTAL_MECHANICS`, interpreted as **simultaneous distinct people**
  (policy `duration.total_mechanics_semantics = SIMULTANEOUS`, `owner_decision` OD-01). `PRIMARY_MECHANIC_COUNT` never
  replaces it (line 1305 `ROOT5`: TOTAL 3, PRIMARY 2 → crew 3).
- **R9.3 (C14)** Null, zero or negative `TOTAL_MECHANICS` → `FLOW_CREW_INVALID: TOTAL_MECHANICS=<v> (no default or clamp to
  1)`; the job is BLOCKED. Never default to 1, never clamp to the pool size.
- **R9.4 (C14)** If the policy value of `duration.total_mechanics_semantics` is anything but `SIMULTANEOUS`, every job is
  blocked `FLOW_SEMANTICS_<value>` until explicit role phases exist (a sequential interpretation needs a new design).
- **R9.5 (C08)** `CRITICAL_FLOW_MINUTES` null or ≤ 0 → `STANDARD_INVALID: CRITICAL_FLOW_MINUTES=<v>`; no row →
  `STANDARD_MISSING`; repeated keys whose 8 standard fields differ → `FLOW_CONFLICT: … disagree on <fields>` (takes
  precedence over `STANDARD_MISSING`); identical repeats collapse and the latest `LOAD_TIMESTAMP` is kept.
- **R9.6 (C08)** Every open job — normal, IN_PROGRESS and NC/PU/CI rework alike — needs a flow row with a valid
  `TOTAL_MECHANICS`: crew always comes from the flow standard, even when the elapsed minutes come from episodes or work
  progress.
- **R9.7** A BLOCKED job keeps its sourced crew when valid (> 0) for display; otherwise its crew is NULL ("demand
  unavailable"). It is never 1.
- **R9.8** Standard person effort follows `duration.standard_effort_basis`: `ELAPSED_TIMES_CREW` (fixture default:
  elapsed × crew) or `TOTAL_LABOR_MINUTES` (then null/0 → `STANDARD_EFFORT_UNAVAILABLE: basis <b>`). Never multiply an
  already person-minute value by crew again.

**Resolution order (one function, `resolve`)**

- **R9.9 (C08)** For each open job, in this order:
  1. `IN_PROGRESS` → `REMAINING_ELAPSED_MINUTES` from `focus_stage.WorkProgress` (exact `(LineNumber, Soi)`); missing →
     `REMAINING_UNKNOWN`; ≤ 0 → `REMAINING_NONPOSITIVE`. Basis `REMAINING_ELAPSED`. This holds for in-progress rework too.
  2. `ReworkClass ∈ duration.rework_classes` (NC, PU, CI) → the selected statistic of the job's comparable group (§6.4);
     unusable everywhere → `DURATION_UNAVAILABLE: no sufficient, current comparable <class> cohort (no flat default)`.
     Basis `ELAPSED_ACTIVE_EPISODES`.
  3. Otherwise → `CRITICAL_FLOW_MINUTES`. Basis `FLOW_CRITICAL_MINUTES`.
- **R9.10 (C08)** An open job flagged `IS_REWORK = true` with no classification row is BLOCKED `REWORK_CLASS_UNKNOWN`
  (OD-08 correction — not `DURATION_UNAVAILABLE`). A classification row applies even when `IS_REWORK` is false or null.
  `IS_REWORK` is read as a real bit; never use string truthiness (`bool("0")` is true in Python).
- **R9.11** Verified-complete jobs get no estimate (they are anchors). Blocked/quarantined jobs from other stages still
  get their estimate computed when possible (for display), but an estimate never un-blocks a job.

**Rework episodes and statistics**

- **R9.12 (C08)** The statistic is computed on **active elapsed minutes** of **verified completed** episodes: the running-max
  union of every owner's clock intervals in the episode (§6.2). Never person effort, never a person-effort percentile divided
  by the current crew, never `FOCUS_ACTUAL_LABOR` (aggregate person effort with no intervals), never `FOCUS_LABOR_SHIFT`.
- **R9.13 (C08)** Admit an episode only when its status is exactly `verified_complete` (case-sensitive), its elapsed is a
  positive exact decimal and its completion instant exists. Exclusion checks in this order, first failure wins:
  `ELAPSED_INVALID` → `STATUS_<VALUE upper-cased>` (e.g. `STATUS_REOPENED`, `STATUS_UNVERIFIED`) → `ELAPSED_NONPOSITIVE` →
  `COMPLETED_AT_MISSING`. Excluded episodes are **kept and counted with reasons** (censoring, not deletion — no survivor
  bias).
- **R9.14** One episode key counts once: admit the latest `SourceRevision` per `EpisodeKey` (revision ranking of §6.1); a
  voided latest revision removes the episode. (The first build counted duplicate episode rows twice; the landing key now
  prevents it — still test it.)
- **R9.15 (C08)** Groups, from most to least specific: `EXACT (class, team, MODEL=<m>, CREW=<c>)` — only when the episode's
  model and crew are known —, then `CLASS_TEAM (class, team)`, then `CLASS (class)`. A job uses the exact group first, then
  the levels listed in `duration.group_fallback` ([`CLASS_TEAM`, `CLASS`], `fixture_default`). The estimate records the level.
  Process and revision are not matched because no source carries them; say so in the method text.
- **R9.16 (C08, C09)** A group is **usable** only when `AdmittedCount ≥ duration.minimum_fixture_sample` (30,
  `manual_specified`) **and** it is not stale: `(cutoff − newest admitted completion)` in whole days `>
  duration.stale_after_days` (365, `fixture_default`) means stale. Episodes completed after the cutoff are not dropped (the
  producer's as-of filter governs), but staleness is measured against the cutoff.
- **R9.17 (C09)** Persist P50, P55, mean, P75 and P90 for every group, plus raw/admitted/excluded counts and exclusion
  reasons, sample window, measurement basis `ELAPSED_ACTIVE`, the P75 order-statistic interval at
  `duration.confidence_level` (0.90), source hash, method hash and policy id. The mean is NOT asserted to lie between P55
  and P75 (A18).
- **R9.18 (C08)** The consumed statistic is `duration.default_statistic` (P75, `user_requirement`; available P50, P55,
  MEAN, P75, P90). Scheduled minutes = **ceiling of the exact selected value** (`duration.tick = CEIL_MINUTE`): 51.75 → 52.
  The precise value and the ceiling are both kept.
- **R9.19 (C09)** A different statistic selection is a **new policy revision** (new `PolicyId`) and therefore a new
  snapshot built from the same immutable datasets; statistic ids include the policy id. Accepted plans, frozen goals and
  historical scores keep the statistics they were made from. The UI select control requests a scenario or a future
  replan; it never recalculates an issued plan or score.
- **R9.20 (C09)** SQL Server keeps and recomputes the descriptive statistics (projection rows + parity view, §4.4). The
  Python exact computation is the authority the planner reads; the SQL computation must agree within 0.000001 minute after
  6-dp rounding, or the run raises `DURATION_SQL_PARITY_DRIFT`.
- **R9.21** One rounding rule for persisted and displayed minutes: 6 dp `ROUND_HALF_EVEN` (`display_minutes`). (The first
  build had half-even in Python and half-away-from-zero in SQL builders — two rules in one pipeline. Do not repeat that.)

**Unknown stays unknown**

- **R9.22** No flat 60, no 1, no average, no median, no "similar job" substitute, no engineered estimate without a sourced,
  approved dataset. The fallback chain ends at **unavailable**.
- **R9.23** A missing or uncertified duration feed (`NOT_PROBED`, `EMPTY_UNCERTIFIED`, `FAILED`) is a readiness gap; it
  makes rework jobs unavailable — never "no rework needed".

## 6. Algorithms and data flow

### 6.1 Revision ranking (clocks and episodes)

```python
INT_RE = re.compile(r"^ *[+-]?[0-9]+ *$")
def revision_rank(rev: str) -> tuple[int, int, bytes]:
    if INT_RE.match(rev) and -2**63 <= int(rev) < 2**63:
        return (1, int(rev), b"")                 # whole numbers outrank text
    return (0, 0, rev.encode("utf-8"))           # then binary text order (mirrors COLLATE Latin1_General_BIN2)
# latest = max(rows for key, key=lambda r: revision_rank(r.source_revision)); IsVoided on the latest removes the key
```

SQL mirror: `ROW_NUMBER() OVER (PARTITION BY SourceEventKey ORDER BY TRY_CONVERT(bigint, SourceRevision) DESC,
SourceRevision COLLATE Latin1_General_BIN2 DESC)` — note `TRY_CONVERT` returns NULL for text, and NULLs sort last in DESC,
which matches "numbers outrank text". `IsVoided` is a bit; a text loader must never turn `"0"`/`"false"` into true.

### 6.2 Running-max interval union (the island method)

```python
def interval_union(intervals):                    # half-open [start, end) in integer microseconds
    ordered = sorted((s, e) for s, e in intervals if e > s)     # e <= s is invalid: counted and dropped
    islands, cur_s, cur_e = [], None, None
    for s, e in ordered:
        if cur_s is None:            cur_s, cur_e = s, e
        elif s <= cur_e:             cur_e = max(cur_e, e)       # running MAX, not the previous raw end
        else:                        islands.append((cur_s, cur_e)); cur_s, cur_e = s, e
    if cur_s is not None:            islands.append((cur_s, cur_e))
    return islands
```

Worked example (A16): `[0,60], [10,20], [60,90]` → one island `[0,90]` (nested and touching intervals merge); adding
`[100,110]` → active elapsed **100**, gap **10** preserved. Short gaps are never bridged, long clocks never capped, short
clocks never dropped.

Episode metrics (`episode_metrics`):

- **active elapsed** = union length over **all owners'** intervals of the episode;
- **person effort** = Σ over owners (`PersonKey`) of the union length of that owner's own intervals (an actor who entered or
  audited a clock is not its owner);
- **cycle** = last end − first start;
- **crew profile** = a sweep over the owner unions: +1 at each owner-island start, −1 at each end; report the peak and the
  minutes at each concurrency level;
- exact microseconds; minutes as `Fraction(us, 60_000_000)`; display through `display_minutes`.

Fixture `UNION-DEMO` (5 clocks CLK-1…5, line 1303, one voided): active **100**, effort **110**, cycle **110**, one 10-minute
gap, CLK-5 excluded as voided.

### 6.3 Exact continuous percentile and the P75 interval

```python
def continuous_quantile(ordered: Sequence[Fraction], p: Fraction) -> Fraction:
    h = (len(ordered) - 1) * p            # exact
    lo = int(h); hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (h - lo) * (ordered[hi] - ordered[lo])

def quantile_interval(ordered, p, level):      # distribution-free order-statistic interval (exact integers)
    n = len(ordered)
    if n < 2 or n > 5000: return None
    num, den = p.numerator, p.denominator
    w = [comb(n, k) * num**k * (den - num)**(n - k) for k in range(n + 1)]; total = den**n
    lo = min(max(1, (n * num) // den), n - 1); hi = lo + 1; covered = w[lo]
    while covered * level.denominator < level.numerator * total:
        down = w[lo - 1] if lo - 1 >= 1 else -1
        up   = w[hi]     if hi <= n - 1 else -1
        if down < 0 and up < 0: return None
        if down >= up: lo -= 1; covered += down          # ties extend downward
        else:          covered += up; hi += 1
    return ordered[lo - 1], ordered[hi - 1], Fraction(covered, total)   # 1-indexed ranks lo < hi
```

Fixture (A17): elapsed values 30, 31, …, 59 (n = 30): mean **44.5**, P50 **44.5**, P55 **45.95**, P75 **51.75**, P90
**56.1**, P75 90% interval **[48, 56]**, scheduled ticks **52**, effort at crew 2 = **104** person-minutes.

### 6.4 Statistics and the job lookup

```python
def compute_statistics(episodes, excluded, policy, cutoff, policy_id):
    by_group = defaultdict(list)                       # every admitted episode joins up to three groups
    for ep in episodes:
        if ep.team is not None and ep.model is not None and ep.crew is not None:
            by_group[("EXACT", ep.cls, ep.team, ep.model, ep.crew)].append(ep)
        if ep.team is not None:
            by_group[("CLASS_TEAM", ep.cls, ep.team, None, None)].append(ep)
        by_group[("CLASS", ep.cls, None, None, None)].append(ep)
    for key, eps in by_group.items():
        xs = sorted(ep.elapsed for ep in eps)          # exact Fractions
        newest = max(ep.completed_at for ep in eps)
        sufficient = len(xs) >= policy.int("duration.minimum_fixture_sample")
        stale = (cutoff - newest).days > policy.int("duration.stale_after_days")
        selected = {"P50": q(.5), "P55": q(.55), "MEAN": mean, "P75": q(.75), "P90": q(.9)}[policy.str("duration.default_statistic")]
        yield DurationStatistic(id=digest_id("DUR", policy_id, *key), ..., usable=sufficient and not stale,
                                selected_minutes=selected, scheduled_ticks=ceil(selected) if usable else None)
    # excluded episodes are attributed to the groups they would have joined (raw and excluded counts per group)

def statistic_for(job, stats, policy):
    exact = ("EXACT", job.rework_class, job.team, job.model, job.total_mechanics)
    for key in [exact] + [fallback_key(level, job) for level in policy.seq("duration.group_fallback")]:
        s = stats.get(key)
        if s is not None and s.usable: return s
    return None                                         # → DURATION_UNAVAILABLE
```

### 6.5 Estimate assembly

```python
def resolve(job, policy, snap):
    reasons = []
    flow = snap.flow.get((job.line, job.soi))
    if (job.line, job.soi) in snap.flow_conflicts:      reasons.append(snap.flow_conflicts[(job.line, job.soi)])
    elif flow is None:                                  reasons.append("STANDARD_MISSING: no FOCUS_FLOW_BUDGET row for <job>@<line>")
    semantics = policy.str("duration.total_mechanics_semantics")
    if semantics != "SIMULTANEOUS":                     reasons.append(f"FLOW_SEMANTICS_{semantics}")
    crew = flow.total_mechanics if flow else None
    if flow and (crew is None or crew <= 0):            reasons.append(f"FLOW_CREW_INVALID: TOTAL_MECHANICS={crew} (no default or clamp to 1)")
    # elapsed: §5 R9.9 order → precise (Fraction), basis, statistic
    ...
    if reasons: return Unavailable(job.id, tuple(reasons), crew if crew and crew > 0 else None)
    ticks = ceil(precise)                                # only after the statistic was chosen
    effort = ticks * crew if policy.str("duration.standard_effort_basis") == "ELAPSED_TIMES_CREW" else flow.total_labor_minutes
    return DurationEstimate(job.id, ticks, precise, crew, effort, basis, statistic, stat_id, level, policy_id, source_hash, evidence)
```

Segmentation of long WORK pieces (`duration.max_segment_minutes`, 240) and the split at in-process holds belong to stage 12
(phase model); this stage hands over the job's total production elapsed and standard effort, which stage 12 conserves.

### 6.6 Worked examples (all must be tests)

| Job | Inputs | Estimate |
| --- | --- | --- |
| 1301/A1 | flow 120, TOTAL 2 | 120 min, crew 2, effort 240, basis FLOW_CRITICAL_MINUTES |
| 1301/FGI vs 1302/FGI | flow 30 on 1301, 40 on 1302 | two standards; 30 and 40 |
| 1305/ROOT5 | flow 90, TOTAL 3, PRIMARY 2, ASSIST 1, TOTAL_LABOR 270 | crew 3 (not 2), effort 270 |
| 1303/NC3 | NC, team PROD-B, model 9, TOTAL 2; 30 verified episodes 30…59 | 52 min (P75 51.75), crew 2, effort 104, group EXACT |
| 1304/ROOT4 | IN WORK, performed 40, remaining 60, TOTAL 2 | 60 min, crew 2, effort 120, basis REMAINING_ELAPSED |
| 1306/TST6B | TOTAL_MECHANICS 0 | BLOCKED `FLOW_CREW_INVALID: TOTAL_MECHANICS=0` |
| any job, flow rows disagree | two rows, CRITICAL_FLOW 60 vs 70 | BLOCKED `FLOW_CONFLICT … critical_flow_minutes` |
| NC job, 29 admitted episodes | below the minimum sample | BLOCKED `DURATION_UNAVAILABLE` (no flat 60) |

## 7. SQL Server objects

| Object | Use | Dictionary |
| --- | --- | --- |
| `WEB_APP.FOCUS_FLOW_BUDGET` | read (projection `JOB_NUMBER, LINE_NUMBER, CRITICAL_FLOW_MINUTES, TOTAL_MECHANICS, PRIMARY_MECHANIC_COUNT, PRIMARY_MECHANIC_DURATION, ASSIST_COUNT, ASSIST_LABOR_MINUTES, TOTAL_LABOR_MINUTES, DURATION_SOURCE, LOAD_TIMESTAMP`) | `docs/sql/01_source_web_app.md` |
| `focus_stage.WorkProgress`, `focus_stage.ReworkClassification`, `focus_stage.DurationEpisode`, `focus_stage.ClockObservation`, `focus_stage.ProducerReceipt` | read (current batch per producer receipt) | `docs/sql/02_landing_supplemental_feeds.md` |
| `focus.SnapshotJob` (duration columns), `focus.SnapshotDurationEpisode`, `focus.SnapshotDurationStatistic` | write (projection step) | `docs/sql/05_focus_snapshot_work.md` |
| `focus.vDurationStatisticSql`, `focus.usp_CheckDurationParity` | provided in `sql/programmability/11_durations.sql` (the mean is averaged at decimal(28,12) before the 6-dp comparison); run after the projection write | §4.4 |
| `focus.ReadinessGap` | write `DURATION_SQL_PARITY_DRIFT`, `DATASET_*` gaps, `OD-02`/`OD-08` live gaps | `docs/sql/04_focus_source_runs.md` |

`FOCUS_ACTUAL_LABOR` and `FOCUS_LABOR_SHIFT` are captured only for freshness and display. They never feed an estimate.

## 8. Failure behavior and reason codes

| Code | Disposition / effect | Trigger |
| --- | --- | --- |
| `STANDARD_MISSING` | job BLOCKED | no flow row for the exact (line, job) |
| `STANDARD_INVALID` | job BLOCKED | `CRITICAL_FLOW_MINUTES` null or ≤ 0 (normal job) |
| `FLOW_CONFLICT` | job BLOCKED | repeated keys disagree on standard fields |
| `FLOW_CREW_INVALID` | job BLOCKED | `TOTAL_MECHANICS` null/0/negative |
| `FLOW_SEMANTICS_<v>` | every job BLOCKED | policy semantics not SIMULTANEOUS |
| `STANDARD_EFFORT_UNAVAILABLE` | job BLOCKED | effort basis TOTAL_LABOR_MINUTES and it is null/0 |
| `REMAINING_UNKNOWN` / `REMAINING_NONPOSITIVE` | job BLOCKED | IN_PROGRESS without a work-progress row / remaining ≤ 0 |
| `REWORK_CLASS_UNKNOWN` | job BLOCKED | open IS_REWORK job without classification (OD-08) |
| `DURATION_UNAVAILABLE` | job BLOCKED | no usable comparable cohort at any allowed level |
| `PREDECESSOR_NOT_SCHEDULABLE` | successors BLOCKED (stage 11 propagation) | a predecessor is blocked here |
| `ELAPSED_INVALID`, `STATUS_<V>`, `ELAPSED_NONPOSITIVE`, `COMPLETED_AT_MISSING` | episode excluded (counted) | §5 R9.13 |
| `DURATION_SQL_PARITY_DRIFT` | readiness gap (BLOCKS_RUN in CI/fixture) | SQL statistics differ from the exact ones |
| `DATASET_NOT_PROBED` / `DATASET_EMPTY_UNCERTIFIED` / `DATASET_FAILED` | readiness gap | duration feeds unavailable |
| `OD-02`, `OD-08` | live readiness gaps while open | no approved episode / classification producer |

A data value that cannot be parsed at all (e.g. a non-integer `LINE_NUMBER`) rejects the source run with
`SOURCE_VALUE_INVALID` (stage 06); it never leaves the run CAPTURING.

## 9. Tests to write

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_flow_lookup_is_exact_composite_key` | FGI 30 on 1301, 40 on 1302 → two estimates 30 and 40; a near-match SOI (`FGI ` with a trailing space) → `STANDARD_MISSING` | A15, A04 |
| `test_total_mechanics_is_simultaneous_crew_not_primary` | TOTAL 3, PRIMARY 2 → crew 3, effort elapsed×3 | A15 |
| `test_invalid_crew_never_defaults_to_one` | TOTAL null / 0 / −1 → BLOCKED `FLOW_CREW_INVALID`; projected `CrewDemand` NULL | A15 |
| `test_sequential_semantics_blocks_every_job` | policy semantics `SEQUENTIAL` → every job `FLOW_SEMANTICS_SEQUENTIAL` | A15 |
| `test_flow_conflict_beats_missing_and_identical_repeats_collapse` | two differing rows → `FLOW_CONFLICT` naming fields; two identical rows → one standard, latest load kept | A15 |
| `test_in_progress_uses_remaining_elapsed` | ROOT4 performed 40 remaining 60 → 60 min, basis REMAINING_ELAPSED; no progress row → `REMAINING_UNKNOWN` | A26 (shared) |
| `test_rework_without_classification_is_blocked` | open IS_REWORK, no classification → `REWORK_CLASS_UNKNOWN`; classification row with IS_REWORK false → used | A14 (shared) |
| `test_union_running_max_example` | `[0,60],[10,20],[60,90],[100,110]` → active 100, 2 islands, gap 10 | A16 |
| `test_union_owner_effort_and_cycle` | UNION-DEMO fixture → active 100, effort 110, cycle 110, voided CLK-5 excluded | A16 |
| `test_latest_revision_wins_and_void_removes` | revisions "2" vs "10" vs "B" → "10" wins; latest voided → event removed; text `"0"` is not voided | A16 |
| `test_percentiles_exact_on_fixture` | 30…59 → mean 44.5, P50 44.5, P55 45.95, P75 51.75, P90 56.1, interval [48,56] | A17 |
| `test_scheduled_minutes_are_ceiling_of_elapsed_p75_not_effort` | P75 51.75 → 52; person-effort values present but unused; never effort/crew | A17 |
| `test_reopened_and_unverified_are_censored_not_dropped` | 30 verified + 1 reopened + 1 unverified → raw 32, admitted 30, exclusions {STATUS_REOPENED:1, STATUS_UNVERIFIED:1} | A17 |
| `test_skewed_sample_mean_above_p75_is_legal` | sample with a long right tail → stored, no ordering assertion on the mean | A18 |
| `test_insufficient_or_stale_cohort_is_unavailable` | 29 admitted, or newest completion 366 days before cut → `DURATION_UNAVAILABLE`; never 60 | A18 |
| `test_group_fallback_order` | exact group missing, CLASS_TEAM usable → level CLASS_TEAM recorded; fallback list emptied → unavailable | A17 |
| `test_statistic_toggle_creates_new_policy_and_keeps_old_goals` | switch to P90 → new policy id, new snapshot id, new statistic ids; the accepted plan and frozen goals built on P75 are byte-identical | A18 |
| `test_sql_parity_view_matches_exact_statistics` (integration, SQL Server 2022) | fixture projection → `usp_CheckDurationParity` returns no rows; corrupt one episode row → drift row returned and gap raised | A221 |
| `test_one_rounding_rule` | values with a 7th-decimal tie (e.g. 0.0000005) → half-even in every persisted/display path | A222 |
| `test_actual_labor_never_feeds_elapsed` | remove episodes, keep ACTUAL_LABOR → NC job unavailable, not estimated from labor | A223 |
| `test_episode_duplicate_key_counts_once` | same EpisodeKey at revisions 1 and 2 → one admitted episode (revision 2) | A224 |

Proposed new acceptance cases (add to the catalog):
- **A221 · 09** — SQL Server's `PERCENTILE_CONT` statistics over the projected episodes equal the exact Python statistics
  within 0.000001 minute for every group; a corrupted episode row produces `DURATION_SQL_PARITY_DRIFT`.
- **A222 · 09** — Every persisted or displayed minute value uses 6-dp half-even rounding; no second rounding rule exists.
- **A223 · 09** — Aggregate person effort (`FOCUS_ACTUAL_LABOR`, `FOCUS_LABOR_SHIFT`) never produces an elapsed estimate.
- **A224 · 09** — An episode key counts once (latest revision); a voided latest revision removes it.

## 10. Lessons from the first build

1. **The P75 comes only from completed episodes.** The first build's policy text claimed the live P75 needed raw clock
   observations; the correction (DECISIONS, OD-02) is that only `duration_episodes` feeds the planner and raw clocks feed the
   `duration-stats` report. Keep that separation and say it in the method text.
2. **`IS_REWORK` without a class is a blocking gap, not a missing duration** (OD-08 correction). Report it under its own
   code so the data owner fixes the right feed.
3. **Duplicate episode rows were counted twice.** The landing key `(EpisodeKey, SourceRevision)` now prevents it; the
   latest-revision rule makes it explicit.
4. **Two rounding rules crept in** (Python half-even, SQL half-away-from-zero). One rule, one function.
5. **984 live flow rows had invalid crew sizes** on 2026-10-27. They become BLOCKED jobs with a reason — that is correct and
   visible, not a reason to default.
6. **Truthiness bugs**: text `"0"`/`"false"` evaluated as true for `IS_REWORK` and `IS_VOIDED`. Parse bits explicitly.
7. **The SQL statistics were drafted but never installed or run.** Here they run in CI on a disposable SQL Server 2022 and
   are compared with the exact computation on every fixture run.
8. **Process and revision were part of the spec's comparable context but no source carries them.** Do not pretend to match
   them; record the limitation in the method text and in the IE view.

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_durations.py tests/unit/test_duration_gauge.py tests/integration/test_duration_policy.py
python -m pytest -q -m sqlserver tests/integration/test_duration_sql_parity.py   # disposable SQL Server 2022
python -m focus.cli duration-stats --source-run <fixture run id> --json          # exit 0; groups and parity printed
python -m focus.cli duration-stats --source-run <fixture run id> --episode UNION-DEMO --json   # active 100, effort 110, cycle 110
```

Expected: all tests green; the fixture census has exactly the estimates of §6.6; `usp_CheckDurationParity` returns no rows;
`evidence/09/REPORT.md` records the commands, the statistic table for NC/PU/CI, the parity output, case results A15–A18 and
A221–A224 with expected vs observed, and the remaining live gaps (OD-02, OD-08 producers). Update `STATUS.json` stage 09 to
`fixture_verified` only when all of that is true.

## 12. Do not

- Do not default, clamp or infer a crew size or a duration (no 1, no 60, no average, no "similar job").
- Do not use `PRIMARY_MECHANIC_COUNT` as the crew, or person effort as elapsed, or effort ÷ crew as elapsed.
- Do not drop excluded episodes; count them with reasons.
- Do not recompute an issued plan's or goal's durations when the statistic policy changes.
- Do not compute a score, a cost or a placement here; this stage only produces estimates and evidence.
- Do not read `FOCUS_CERT_ELIGIBILITY`, `FOCUS_ACTUAL_LABOR` or `FOCUS_LABOR_SHIFT` for any estimate.

## 13. Hand-off to the next stage

Stages 10–12 and 15 receive, per job: `DurationEstimate` (elapsed ticks, precise elapsed, crew, effort, basis, statistic,
group level) or `Unavailable` (reasons, sourced crew or None). Stage 12 splits the production elapsed into WORK segments
and QA phases and must conserve these totals exactly; stage 13 books `crew_size` distinct people per WORK phase; stage 18
(V1) re-derives the estimate from the snapshot independently and checks conservation. The projection rows let the IE and
Schedule Budget views explain every number without decoding a payload.
