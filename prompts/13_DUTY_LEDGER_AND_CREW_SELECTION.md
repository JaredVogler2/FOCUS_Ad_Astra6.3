# Prompt 13 — Duty ledger, travel, capacity, activation and crew selection

> Stage 13 of 31 · **Needs:** 08 (eligibility), 09 (durations/crew demand), 10 (shifts/calendars), 11 (graph), 12 (phases/QA)
> · **Produces:** `focus/engine/travel.py`, `focus/engine/ledger.py`, `focus/engine/crew_selection.py`, the crew/duty parts of
> `focus/engine/model.py` (`EngineContext`), the duty-reconstruction contract the validator mirrors, and their tests
> · **Requirement IDs:** C05, C06, C14, C15, C17, C18, C19, C20, C21, C22 · **Acceptance cases:** A22 (cutoff boundary on
> the ledger), A34, A35, A36, A37, A38, A39, A40, A41

## 1. Why this stage matters

Every placement FOCUS ever makes — the seed, the economic redispatch, delay repair, the neighbourhood search, commitment
defense, plan repair and any optional solver proposal — books named people through **one** per-person chronological duty
ledger. If that ledger lets a person be in two places at once, forgets a walk between aircraft, double-counts overtime,
or lets a team activate more people than the 85% rule allows, then every plan built on it is wrong, however good the
objective. The crew selector on top of it decides *who* works each job: exactly the demanded number of distinct,
individually qualified people from the job's own team and shift — never a clamp, a loan from another team or an anonymous
fallback — preferring people whose scarce certificates are not needed elsewhere. These two modules are the physical
reality of the shop floor inside the scheduler.

## 2. Read first

| Read | Why |
| --- | --- |
| `docs/reference/06_SCHEDULING_CONSTRAINTS.md` §1–§3 groups G13, G15–G20, §4 policy rows for `shift.*`, `travel.*`, `activation.*`, `crew.*`, `tools.*` | The rules this stage owns and how the validator proves them |
| `docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md` (role bundles, whole-interval qualification, pools, the eligible-people projection) | The eligibility interface you call — never re-implement it here |
| `prompts/10_CALENDARS_SHIFTS_AND_CS_WINDOWS.md` §4 (the `Shift` object: `regular_windows`, `protected_windows`, `ot_windows`, `cutoff_instant`, `next_open`, `valid_start`, `advance`) | Shift geometry is the calendar authority's; the ledger consumes it |
| `prompts/12_QUALITY_AND_PHASES.md` (WAIT duty during IP holds, inspector role demands) | WAIT duty and inspector crews are booked through this ledger |
| `docs/reference/03_POLICY_REGISTRY.md` | Authority labels of every constant used here |
| `docs/reference/13_ACCEPTANCE_CATALOG.md` A22, A34–A41 | Exact acceptance wording |

## 3. Inputs you can rely on

From stages 06–12 (all immutable, bound to one snapshot):

- **Pools.** `Pool(id, key=PoolKey(site, team, shift_start_date, shift_number, source_run_id), purpose_members: dict[Purpose,
  frozenset[PersonId]], cap_denominator_n: Mapping[Purpose, int], activation_cap: Mapping[Purpose, int])` (prompt 07 §4) —
  the distinct admitted available people per purpose; always read `pool.cap_denominator_n[ctx.purpose]` and
  `pool.activation_cap[ctx.purpose]`, never one number for both purposes. EXECUTABLE members
  have availability basis ATTENDANCE_CONFIRMED or SCHEDULED_ROSTER; FORECAST members may also be INFERRED_NOMINAL or
  SYNTHETIC (virtual support, exactly 10 per configured MHE/PSC/TST team/shift).
- **Person windows.** For each `(person, shift_id)` with admitted availability: physical regular windows and authorized OT
  windows as integer UTC minutes (protected breaks already removed), `regular_cap` (≤ the shift's regular minutes, DST-
  capped) and `ot_cap` (0 without an authorization, ≤ 60).
- **Qualification service.** `Eligibility.check_bundle(person, bundle, start, end) -> RuleDecision`, `Eligibility.rare_holders(
  members, bundle, window, ...)` and `focus.eligibility.match_crew(slots, people, qualifies, *, preference, feasible,
  max_nodes)` from stage 08 (prompt 08 §4) and their whole-interval semantics (validity is interval-monotone: qualified over `[a, b)` ⇒ qualified over any sub-interval).
- **Phase role demands.** Each crewed phase has `role_demands: tuple[RoleDemand(team, role, count, bundle)]`; `count` is the
  simultaneous crew (`TOTAL_MECHANICS`, OD-01) for production, one per inspection for QA.
- **Shifts.** `Shift` objects per line from the calendar authority, including `id` (`<site>:<start date>:S<n>`),
  `cutoff_instant` (no-start coordinate mapped to an instant), and the open-window helpers.
- **Carry-in.** Locked actual duty that started before the cut (person, interval, line or unknown location, kind).
- **Policy.** `travel.*`, `activation.*`, `crew.rare_holders_max`, `tools.reservation_policy`, `shift.maximum_ot_minutes`.

## 4. Deliverables

### 4.1 `focus/engine/travel.py`

```python
@dataclass(frozen=True)
class TravelPolicy:
    same_aircraft_minutes: int            # travel.same_aircraft_minutes (0, fixture_default)
    changed_aircraft_minutes: int         # travel.changed_aircraft_minutes (15, fixture_default; live metrics OD-11)
    unknown_origin_minutes: int | None    # travel.unknown_origin_minutes (15); None → transfer impossible after unknown origin
    shift_start_origin: str               # must be "MUSTER_AT_FIRST_ASSIGNMENT" (anything else: ValueError at load)
    allow_during_protected: bool          # must be False (travel never crosses a protected break)

    @classmethod
    def from_policy(cls, policy: Policy) -> "TravelPolicy": ...
    def minutes(self, origin_line: int | None, origin_known: bool, target_line: int) -> int | None: ...
```

`minutes` returns `unknown_origin_minutes` when the origin is unknown (possibly `None` = impossible), otherwise
`same_aircraft_minutes` if `origin_line == target_line` else `changed_aircraft_minutes`.

### 4.2 `focus/engine/ledger.py`

```python
class LedgerError(Exception):            # .code (stable, e.g. "PERSON_OVERLAP"), .detail (human text, no names)
@dataclass(frozen=True) class PersonWindow:   person, shift_id, pool_id, regular: tuple[(int,int)], ot: tuple[(int,int)],
                                              regular_cap: int, ot_cap: int; span; open_windows()
@dataclass(frozen=True) class DutyItem:       id, person, start, end, kind: DutyKind, line: int|None, origin_line: int|None,
                                              location_known: bool, shift_id, pool_id: str|None, assignment_id: str|None,
                                              locked: bool = False; minutes
@dataclass(frozen=True) class Booking:        assignment_id, kind, line, shift_id, pool_id, crew: tuple[str], segments:
                                              tuple[(start, end, is_ot)], tools: tuple[str], new_shift_items: dict[person, tuple[DutyItem]]
class ToolCalendar:   __init__(capacity: Mapping[str,int]); check(tool, start, end) -> str|None; reserve(...); release(assignment_id)
class DutyLedger:
    __init__(windows: Mapping[(person, shift_id), PersonWindow], travel: TravelPolicy, pool_caps: Mapping[pool_id, int],
             counted_kinds: Iterable[DutyKind], tools: ToolCalendar | None = None)
    # queries
    shift_items(person, shift_id) -> tuple[DutyItem]; items(person) -> list[DutyItem]; all_items() -> list[DutyItem]
    bookings() -> dict[str, Booking]; active(pool_id) -> frozenset[str]; duty_minutes(person, shift_id) -> (regular, ot)
    last_located(person, shift_id, before) -> DutyItem | None; free_points(person, shift_id) -> list[int]
    # mutation
    add_locked(item_id, person, start, end, kind, line, shift_id, pool_id) -> None     # carry-in: physical, never rejected
    plan(assignment_id, crew, line, shift_id, pool_id, segments, kind=WORK, tools=()) -> Booking   # changes nothing
    commit(booking) -> None; book(...) -> Booking  (= plan + commit); remove(assignment_id) -> Booking
    swap(first_id, second_id, first_new: BookingRequest, second_new: BookingRequest) -> tuple[Booking, Booking]   # in a transaction
    transaction() -> context manager        # any exception restores the complete previous state
    # exact pre-checks (the same checks plan() would make first; never pruning heuristics)
    person_conflict(person, shift_id, pool_id, segments) -> LedgerError | None
    cap_problem(pool_id, crew, kind, active=None) -> LedgerError | None
    problems: list[str]                     # recorded facts about locked history (e.g. a carry-in that overruns a budget)
```

`DutyKind` (from `focus/domain.py`) is `WORK, TRAVEL, TOOL, WAIT, OTHER`; locked carry-in uses `OTHER` (or the actual kind)
with `locked=True`.

### 4.3 `focus/engine/crew_selection.py`

```python
MAX_COMBINATIONS = 2000                      # crew search bound; exceeding it returns CREW_SEARCH_BOUND (never a relaxed crew)

@dataclass(frozen=True)
class CrewChoice:
    crew: tuple[str, ...]; booking: Booking; considered: int; qualified: int
    preference: tuple[tuple[str, tuple], ...]          # (person, key) in the order tried — for explanations

def preference_key(ctx, ledger, person, team, line, shift_id, start, end) -> tuple
def choose_crew(ctx, ledger, *, phase_id, assignment_id, line, team, shift_id, pool_id, count, bundle,
                segments, kind=DutyKind.WORK, exact_crew=None, tools=(), window=None) -> tuple[CrewChoice | None, str]
```

### 4.4 `EngineContext` helpers (in `focus/engine/model.py`, built by stage 15 from the snapshot)

```python
pool_members(pool_id) -> frozenset[str]                     # members for ctx.purpose only (synthetic never in EXECUTABLE)
pool_for(team, shift) -> Pool | None
qualifies(person, bundle, start, end) -> bool               # delegates to focus/eligibility.py
qualifies_within(person, bundle, window, start, end) -> bool  # exact memo: whole-shift-window answer reused (monotone)
usable_applicable(person, team, start, end) -> int          # count of the person's VALID certs that appear in the team's demanded set
crew_reserve() -> dict[(person, shift_id), int]             # rare bundles of ready work the person is one of ≤ rare_holders_max holders of
new_ledger() -> DutyLedger                                  # windows, travel, pool caps, counted kinds, tools, locked carry-in loaded
```

### 4.5 Native-core parity hook (optional, recommended for scale)

If you implement a compiled core (see prompt 30 and §10), it must expose the same `plan/commit/remove/transaction/
person_conflict/cap_problem/choose_crew` contract, declare a protocol version, fall back to the Python reference with a
reason when unavailable or mismatched, and produce byte-identical plans (parity tests §9). The Python modules here are the
reference; any rule change is made in policy, Python, the native core and tests together.

## 5. Rules

**Ledger**

- **R13.1 (C18)** One chronological list of `DutyItem`s per person per shift is the only placement authority. No algorithm
  writes duty anywhere else.
- **R13.2 (C18)** A person can never hold two overlapping duties, of any kind, at any instant — checked on physical UTC
  minutes **across shift and day labels** (`_check_cross_shift`) and within the shift (`_derive`). Locked carry-in counts.
- **R13.3 (C20)** Inside a shift, transfers are **derived, never stored as anchors**: whenever a person's located duty
  changes, all transfers of that shift are recomputed from the sequence of located (non-TRAVEL) duties. A→B→A yields two
  transfers. A transfer is the first contiguous open slot of the required minutes after the previous duty's end that ends
  no later than the next duty's start; it never crosses a protected break (protected time is not open time). The first
  located duty of a shift has no transfer (muster at first assignment). After a duty with unknown location, the transfer
  is `travel.unknown_origin_minutes`, or impossible (`TRAVEL_ORIGIN_UNKNOWN`) when that policy is absent. Locked duty is
  never preceded by a derived transfer (history is physical).
- **R13.4 (C20)** Insert, remove and swap re-derive **both** neighbouring transitions for every affected person and either
  commit the complete mutation once or leave nothing behind (`plan` changes nothing; `transaction()` restores everything).
- **R13.5 (C15, C18)** Budgets: duty minutes inside the person's regular windows count against `regular_cap`; minutes
  inside authorized OT windows count against `ot_cap` (≤ `shift.maximum_ot_minutes` = 60, user_requirement; 0 without an
  authorization). **Every** duty kind consumes budget — WORK + TRAVEL + TOOL + WAIT + OTHER — each minute once (which kinds
  *activate* a person is a separate set, `activation.counted_duty_kinds`, R13.7). A non-locked duty outside the open windows is rejected
  (`OUTSIDE_ADMITTED_WINDOW`). A locked carry-in that overruns is recorded in `problems` and blocks further booking for
  that person; it is never rejected (it already happened).
- **R13.6 (C19)** The no-start cutoff (`shift.cutoff_instant`, from `regular_minutes − 30` mapped through open windows) is a
  property of the *start* of new work: `start ≤ cutoff_instant` is allowed (equality allowed), `cutoff_instant + 1` is not.
  Authorized OT never moves the cutoff. Finish fit is a separate check. The ledger enforces windows and budgets; the
  decoder (stage 15) only proposes starts that are `valid_start`; the validator (V4) checks both.
- **R13.7 (C17)** Activation cap per pool = `(activation.fraction_numerator × N) // activation.fraction_denominator` with N
  the pool's **distinct admitted available** members for the purpose. N = 0, 1, 2, 10 → 0, 0, 1, 8. No minimum-one
  exception (`activation.minimum_one_exception = false`). Activated people = union of people holding counted duty in the
  pool; reusing an already-active person adds no head; a crew that would push the union above the cap is rejected
  (`ACTIVATION_CAP`). No second 15% derate of anyone's minutes.
- **R13.8 (C20)** Tool capacity is reserved per interval only when a phase declares a sourced tool requirement
  (`tools.reservation_policy = NONE_UNLESS_SOURCED`). An unknown tool is `TOOL_UNKNOWN`; a full checkout is `TOOL_UNAVAILABLE`.
- **R13.9 (C06)** A booking's pool must be each crew member's pool for that shift (`POOL_MISMATCH` otherwise). There is no
  cross-team or cross-shift borrowing anywhere in the ledger.

**Crew selection**

- **R13.10 (C14)** A phase demanding N people gets exactly N distinct people or no crew. `count ≤ 0` →
  `CREW_DEMAND_UNAVAILABLE` (never clamped to 1). Fewer qualified than N → `CREW_UNQUALIFIED`. Fewer free than N →
  `CREW_UNAVAILABLE`.
- **R13.11 (C05, C34)** Each member individually holds the full role bundle over the **whole** interval `[first segment start,
  last segment end)` (stage 08 semantics). Certificates are never unioned across people. Synthetic people are never members
  of an EXECUTABLE pool.
- **R13.12 (C06)** Candidates are only `ctx.pool_members(pool_id)` of the phase's team, shift start date and shift number.
- **R13.13 (C22, C21)** Preference among feasible people, in this exact order (lower key first):
  1. **opportunity cost** — fewer rare role bundles of *ready* work in this shift for which the person is one of at most
     `crew.rare_holders_max` (2) holders in the pool (`crew_reserve`); a specialist stays free for the rare role;
  2. **fewer usable applicable certificates** — only valid certs that appear in the team's demanded set count (expired,
     revoked or irrelevant extras never create scarcity);
  3. **aircraft affinity** — 0 if the person's last located duty in the shift before the start is on the same line, else 1;
  4. **less duty already booked** in the shift (regular + OT minutes);
  5. **stable person id**.
  Incumbent defense and economic benefit act *above* this order through the decoder (exact crew attempt 1; the economic
  dispatch order); when a generalist or a switch wins, the reason is recorded in the assignment's explanation.
- **R13.14 (C17)** When the pool's remaining activation room is smaller than N, already-active people are tried first
  (reuse adds no head), then the rest in preference order.
- **R13.15** Combinations are enumerated in preference order and bounded by `MAX_COMBINATIONS` (2,000). Exceeding the bound
  returns `CREW_SEARCH_BOUND` — an honest "no crew asserted", never a relaxed role or partial crew.
- **R13.16 (C24)** `exact_crew` (commitment attempt 1 and repair hints) books exactly that crew or reports why not
  (`CREW_SIZE_MISMATCH`, `NOT_POOL_MEMBER`, `NOT_QUALIFIED`, or the ledger's code). It never substitutes a person.

**Exactness of speed-ups (D-20)**

- **R13.17** Every shortcut must be **exact** — it may only skip work whose outcome is already decided — and must be pinned
  by a test against the full rule or a brute-force definition: `person_conflict` is exactly the first per-person checks of
  `plan`; `cap_problem` is exactly `plan`'s final pool check; transactions snapshot only containers mutated in place; the
  cross-shift check bisects a person's rows by end; qualification reuses a whole-shift-window answer because validity is
  interval-monotone; a start is skipped without a crew attempt only when fewer qualified people are bookable than the crew
  needs (and the last skipped attempt is re-run in full when the phase ends unplaced, to recover the exact reason).

## 6. Algorithms and data flow

### 6.1 Deriving a person's shift duty (`DutyLedger._derive`)

```text
located = sorted(non-TRAVEL items of (person, shift), key=(start, end, id))
out = []; prev = None
for item in located:
    if prev and not item.locked and item.line is not None:
        m = travel.minutes(prev.line, prev.location_known, item.line)
        if m is None: raise TRAVEL_ORIGIN_UNKNOWN
        if m > 0:
            slot = first (s, s+m) with s = max(prev.end, ws) for open window (ws, we) such that s + m <= min(we, item.start)
            if slot is None: raise TRAVEL_INFEASIBLE
            out.append(TRAVEL item T:<item.id> [slot) line=item.line origin_line=prev.line)
    out.append(item); prev = item
sort out by (start, end, id); any b.start < a.end for consecutive a, b → raise PERSON_OVERLAP
```

### 6.2 Budget accounting (`_budget`)

```text
regular = ot = 0
for item in items:
    in_ot = overlap(item, window.ot)
    if item.locked: regular += overlap(item, window.span) - in_ot       # physical history counts in full inside the span
    else:           regular += overlap(item, window.regular)
    ot += in_ot
regular > regular_cap → REGULAR_CAP;  ot > ot_cap → OT_CAP
```

### 6.3 Planning a full-crew booking (`DutyLedger.plan`)

```text
reject: assignment exists (ASSIGNMENT_EXISTS), empty crew (CREW_EMPTY), duplicate ids (CREW_DUPLICATE_PERSON),
        empty or non-positive segments (SEGMENTS_INVALID)
for each tool: ToolCalendar.check over [first start, last end) → TOOL_UNKNOWN / TOOL_UNAVAILABLE
for each person in crew:
    person_conflict: PERSON_NOT_AVAILABLE (no window in the shift) | POOL_MISMATCH | PERSON_OVERLAP (other shift) |
                     PERSON_OVERLAP (located duty in this shift)
    items = derive(window, current located duty ∪ new WORK items, one per segment)
    check windows (OUTSIDE_ADMITTED_WINDOW) and budget (REGULAR_CAP / OT_CAP)
cap_problem(pool, crew, kind): POOL_UNKNOWN | ACTIVATION_CAP (|active ∪ crew| > cap, counted kinds only)
return Booking(..., new_shift_items)            # nothing changed yet
```

`commit` replaces each member's shift items, increments activation counts (counted kinds), reserves tools and records the
booking. `remove` deletes a booking's items, re-derives both neighbours for every member, decrements counts, releases tools.
`swap` = `with transaction(): remove(a); remove(b); book(a'); book(b')` — any failure restores the exact prior state.

### 6.4 Choosing a crew (`choose_crew`)

```text
if count <= 0: return None, "CREW_DEMAND_UNAVAILABLE: no sourced positive crew demand (never clamped to 1)"
start, end = segments[0].start, segments[-1].end
members = ctx.pool_members(pool_id)
if exact_crew: validate size, membership, qualification; ledger.plan(...) or the ledger's code; return "EXACT_CREW"
qualified = [m for m in members if ctx.qualifies_within(m, bundle, window, start, end)]       # or qualifies() without window
if len(qualified) < count: return None, "CREW_UNQUALIFIED: <q> qualified of <count> demanded in <pool>"
feasible = []
for p in qualified:
    if ledger.person_conflict(p, shift, pool, segments): continue                       # exact pre-check
    try ledger.plan(probe id, [p], ...): feasible.append(p)
    except LedgerError e: if e.code == "ACTIVATION_CAP": feasible.append(p)              # decided at crew level
if len(feasible) < count: return None, "CREW_UNAVAILABLE: <f> of <count> free"
ordered = sort feasible by preference_key
room = pool_cap - |active(pool)|
if room < count: ordered = [active people in order] + [the rest in order]
# one role, `count` people with the same bundle (today every crewed phase: one slot per phase until DEC-39 decides
# multi-slot role definitions). A phase with more than one RoleDemand instead builds one RoleSlot per required person and
# calls focus.eligibility.match_crew(slots, ordered, qualifies, preference=preference_key, feasible=<ledger probe>,
# max_nodes=crew.match_max_nodes): most-constrained slot first, distinct people; SearchBound -> "CREW_SEARCH_BOUND"
# (unknown) — never a relaxed role or a partial crew (A245).
for crew in combinations(ordered, count):                                            # lexicographic in preference order
    tried += 1; if tried > MAX_COMBINATIONS: return None, "CREW_SEARCH_BOUND"
    if ledger.cap_problem(pool, crew, kind, active): continue                         # exact pool-level pre-check
    try booking = ledger.plan(assignment_id, crew, ...); return CrewChoice(...), "SELECTED"
    except LedgerError: continue
return None, last code or "NO_FEASIBLE_CREW"
```

### 6.5 `crew_reserve` (opportunity cost)

For the shift being decoded, list the *ready* phases (all predecessors placed or satisfied) and their role bundles. A
bundle is **rare** in a pool when at most `crew.rare_holders_max` members hold it validly over the shift window — ask
`Eligibility.rare_holders(members, bundle, window, ...)` (stage 08), never re-implement the holding test here. For each
member, `reserve[(person, shift)]` = number of rare bundles of ready work they hold. Recompute when the ready frontier or
qualification evidence changes (cache keyed by snapshot id, policy hash and frontier version).

### 6.6 Worked examples (assert exactly)

- **A35.** S1 regular windows hold 430 open minutes; authorized OT 60 after the wall end. A person works 420 minutes on two
  aircraft with two 15-minute transfers → total duty 450 = 430 regular + 20 OT → valid. Without the OT authorization
  (`ot_cap = 0`) → `REGULAR_CAP`. Each transfer counted once.
- **A36.** Duty 490 with `regular_cap` 430 and `ot_cap` 60 → valid only if all 490 minutes lie inside open regular +
  authorized OT windows; 491 → `OT_CAP`. A locked carry-in from the previous shift that overlaps the first minutes of this
  shift makes any new duty there `PERSON_OVERLAP` even though the labels differ.
- **A37.** Pools with N = 0, 1, 2, 10 distinct admitted people (plus duplicate and absent roster rows) → caps 0, 0, 1, 8.
  The cap-0 singleton pool is intentional, not a bug to patch with a minimum of one.
- **A39.** A crew works aircraft A 0–60, then aircraft B: B's earliest start is 75 (60 + 15 transfer for every member); a
  return to A after B ends costs a second 15-minute transfer.
- **Units.** Two people switching aircraft together consume 30 person-minutes of TRAVEL but delay the common start by 15
  elapsed minutes. Never conflate person-minutes with elapsed minutes.

## 7. SQL Server objects

The ledger and crew selector are in-memory engine components; they read only the immutable snapshot. Their results reach
SQL through stage 19's plan read model:

- `focus.PlanDuty` (one row per person duty: Kind WORK/TRAVEL/TOOL/WAIT/OTHER/CARRY_IN, RegularMinutes, OvertimeMinutes;
  `CK_PlanDuty_Interval` enforces `OvertimeMinutes BETWEEN 0 AND 60`; `CK_PlanDuty_Travel` requires FromLine ≠ ToLine).
- `focus.PlanCrewMember` (person, role, `IsSynthetic`, `QualificationSha`).
- Pools, availability and qualification inputs come from the stage 06–08 snapshot projections in
  `docs/sql/06_focus_snapshot_workforce.md`.

Nothing in SQL recomputes duty or eligibility; the validator reconstructs duty independently in Python.

## 8. Failure behavior and reason codes

| Code | Raised by | Meaning |
| --- | --- | --- |
| `ASSIGNMENT_EXISTS`, `ASSIGNMENT_UNKNOWN` | ledger | Duplicate booking id / removing an unknown booking |
| `CREW_EMPTY`, `CREW_DUPLICATE_PERSON`, `SEGMENTS_INVALID` | ledger | Malformed booking request |
| `PERSON_NOT_AVAILABLE` | ledger | No admitted window for the person in that shift |
| `POOL_MISMATCH`, `POOL_UNKNOWN` | ledger | Person not in the booking's pool / pool has no cap |
| `PERSON_OVERLAP` | ledger | Overlap with duty in this or any other shift |
| `TRAVEL_ORIGIN_UNKNOWN`, `TRAVEL_INFEASIBLE` | ledger | No bounded policy after an unknown location / no open slot for the transfer |
| `OUTSIDE_ADMITTED_WINDOW` | ledger | Duty outside open regular + authorized OT windows |
| `REGULAR_CAP`, `OT_CAP` | ledger | Budget exceeded |
| `ACTIVATION_CAP` | ledger | Distinct activated people would exceed floor(85·N/100) |
| `TOOL_UNKNOWN`, `TOOL_UNAVAILABLE` | ledger | Sourced tool capacity missing or full |
| `CREW_DEMAND_UNAVAILABLE` | crew | No positive sourced crew demand |
| `CREW_SIZE_MISMATCH`, `NOT_POOL_MEMBER`, `NOT_QUALIFIED` | crew (exact crew) | The proposed crew is invalid |
| `CREW_UNQUALIFIED`, `CREW_UNAVAILABLE`, `CREW_SEARCH_BOUND`, `NO_FEASIBLE_CREW` | crew | No full crew can be asserted |

Every code is a stable string prefix followed by `: <detail>`; details name ids, never people's names.

## 9. Tests to write

Unit tests in `tests/unit/test_ledger.py`, `test_travel.py`, `test_crew_selection.py`; integration in
`tests/integration/test_named_crew.py`. Each asserts independent, source-derived expectations.

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_a35_transfers_count_against_budget_once` | S1, work 420 on two lines, two 15-min transfers, OT 60 authorized → 430 regular + 20 OT; with `ot_cap=0` → `REGULAR_CAP` | A35 |
| `test_a36_490_allowed_491_rejected` | duty 490 inside regular+OT windows → booked; 491 → `OT_CAP`; 490 crossing outside the OT window → `OUTSIDE_ADMITTED_WINDOW` | A36 |
| `test_a36_carry_in_overlap_crosses_shift_labels` | locked carry-in 05:50–06:20 labeled S3; new S1 duty at 06:10 → `PERSON_OVERLAP` | A36 |
| `test_a37_activation_caps_0_0_1_8` | N = 0/1/2/10 with duplicate and absent roster rows → caps 0/0/1/8; no min-one | A37 |
| `test_a37_reuse_of_active_person_adds_no_head` | cap 1, person P active; second booking for P → allowed; for Q → `ACTIVATION_CAP` | A37 |
| `test_a38_ninth_distinct_person_rejected` | pool N=10 (cap 8) with 8 active; any mutation (book, swap, repair-style remove+book) adding a ninth → rejected and ledger unchanged | A38 |
| `test_a39_two_transfers_for_A_B_A` | crew on A 0–60 → B: earliest 75; back to A after B → second transfer reserved for every member | A39 |
| `test_a40_middle_insert_rederives_both_neighbours` | A (0–60) and C (120–180) on different lines; insert B on a third line between → transfers A→B and B→C replace A→C; remove B → A→C restored exactly | A40 |
| `test_a40_transfer_cannot_cross_protected_break` | the only gap for a transfer is the 20-min BREAK → `TRAVEL_INFEASIBLE` | A40 |
| `test_a40_busy_tool_blocks_atomically` | crew of 2, tool capacity 1 busy over the interval → `TOOL_UNAVAILABLE`, no member booked | A40 |
| `test_swap_failure_restores_everything` | swap whose second booking fails → items, active sets, tool reservations byte-identical to before | A40 |
| `test_a34_exact_three_or_wait` | demand 3, two qualified free → `CREW_UNAVAILABLE`; duplicate ids → `CREW_DUPLICATE_PERSON`; never a crew of 2 | A34 |
| `test_count_zero_never_clamped` | count 0 or negative → `CREW_DEMAND_UNAVAILABLE` | A34 |
| `test_no_cross_team_borrowing` | qualified person in team T2, phase team T1 → never considered; `NOT_POOL_MEMBER` for exact crew | A11 |
| `test_whole_interval_qualification` | cert expires at minute 50 of a 0–120 job → person excluded; same job 0–40 → included | A13 |
| `test_a41_prefers_fewer_usable_certs_and_rare_preservation` | A-only and A+B people can do A; a ready B-only job needs the rare B holder → A-only person chosen; equal certs → same-aircraft person | A41 |
| `test_preference_order_is_exact` | five candidates differing in one key each → order (reserve, usable, affinity, duty, id) | A41 |
| `test_active_heads_tried_first_when_room_short` | cap room 0, crew of 2 with both active candidates available → crew of the active pair selected | C17 |
| `test_crew_search_bound_reports_unknown` | 25 feasible people, every crew of 3 fails the cap → after 2,000 combinations → `CREW_SEARCH_BOUND` | C14 |
| `test_cutoff_equality_allowed_plus_one_rejected` | start at `cutoff_instant` → booked; `cutoff_instant + 1` proposed by a caller → validator V4 `NO_START_CUTOFF` (the decoder never proposes it) | A22 |
| `test_ot_does_not_move_cutoff` | OT authorized; start after cutoff → still invalid | A22 |
| `test_locked_overrun_is_recorded_not_rejected` | carry-in longer than the remaining budget → `problems` non-empty; next booking for that person fails | C18 |
| `test_person_conflict_equals_plan_first_checks` | random ledgers (seeded, 500 ops): `person_conflict` non-None ⇔ `plan` raises one of its first checks | R13.17 |
| `test_cap_problem_equals_plan_final_check` | same property for `cap_problem` | R13.17 |
| `test_qualifies_within_memo_is_exact` | random intervals inside a shift window: memo answer == direct `qualifies` | R13.17 |
| `test_native_parity` (only with a native core) | 4 seeds × 450 random ledger operations and the demo fleet → byte-identical items, bookings and choices | §4.5 |

## 10. Lessons from the first build

1. **Crew attempts dominated runtime.** A 5-aircraft production-shaped run made 2.38 million `choose_crew` calls for about
   34,000 phases (≈ 69 per phase); scheduling passes were 65% of plan time. Exact start skipping — skip a candidate start
   when fewer qualified people are bookable alone than the crew needs, and re-run the last skipped attempt when the phase
   ends unplaced so its reason is exact — brought this to about one attempt per phase. Build it in from the start.
2. **Exact pre-checks beat clever pruning.** `person_conflict` and `cap_problem` cut most work and are provably the same
   checks `plan` makes first/last. Never add a heuristic filter that could remove the only feasible rare-role crew.
3. **Qualification is interval-monotone.** Reusing a whole-shift-window answer is exact and removed millions of checks.
4. **The cross-shift overlap check** was rebuilt per call; bisecting a person's sorted rows by end is exact and fast.
5. **"Visited set" travel undercounts.** A→B→A is two transfers; the ledger re-derives transfers from the sequence.
6. **No minimum-one, no second derate.** A pool of 1 has cap 0 by the owner's rule; the first build's tests pin it as
   intentional. Do not "fix" it.
7. **Locked history is a fact, not a candidate.** A carry-in that breaks a budget is recorded and blocks further booking; it
   is never rejected or moved.
8. **One rule, four places.** With a compiled core, every rule change touched policy, the Python reference, the native code
   and tests; parity tests caught every divergence. Keep the Python reference authoritative.
9. **The 2,000-combination bound** must say "no crew asserted" (`CREW_SEARCH_BOUND`), never return a partial crew.

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_travel.py tests/unit/test_ledger.py tests/unit/test_crew_selection.py tests/integration/test_named_crew.py
python -m pytest -q -k "a34 or a35 or a36 or a37 or a38 or a39 or a40 or a41"
```

- All tests green; A22 (ledger part), A34–A41 observed with expected vs observed values in `evidence/13/REPORT.md`.
- Property tests (`R13.17`) run with fixed seeds and their seeds are recorded.
- `docs/execution/STATUS.json` stage 13 → `fixture_verified` with changed paths, commands and case results.

## 12. Do not

- Do not book duty anywhere except through `DutyLedger`.
- Do not store transfers as anchors or compute them from a set of visited aircraft.
- Do not clamp crew demand, invent a person, loan across teams/shifts, or union certificates across people.
- Do not add a minimum-one activation exception or derate anyone's minutes by 15%.
- Do not let OT headroom justify a start after the cutoff.
- Do not prune candidates with any check that is not provably identical to a check `plan` makes.
- Do not reject or move locked physical history.

## 13. Hand-off

Stage 14 (economics) needs nothing from this stage directly. Stage 15's decoder calls `choose_crew` for every placement and
`DutyLedger.transaction/remove/book` for every mutation path; stage 16 calls `choose_crew(exact_crew=…)` for attempt 1 and
`choose_crew()` for attempt 2; stage 17 calls `exact_crew` for repair hints; stage 18's validator reimplements §6.1–§6.2
independently in `focus/validation/duty.py` (it must not import this module). Record the final `preference_key` order and the
reason codes in `docs/execution/DECISIONS.md` so explanations (stage 29) can cite them.
