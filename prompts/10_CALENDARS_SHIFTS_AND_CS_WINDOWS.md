# Prompt 10 — Calendars, shifts, control-station windows and due dates

> Stage 10 of 31 · Needs: 06 (admitted source runs and snapshots), 09 (durations, for coverage checks of open work) ·
> Produces: `focus/calendar.py` (the one calendar/clock authority: `ShiftPolicy`, `Shift`, `build_shift`,
> `admit_line_calendars`, `CalendarService`, `coverage_gaps`), `focus/data/cs_windows.py` (`build_cs_facts`,
> `due_instant`), the snapshot's calendar/shift/CS sections and the projection rows `focus.SnapshotCalendarDay`,
> `focus.SnapshotShift`, `focus.SnapshotControlStationFact` and the calendar/due columns of `focus.SnapshotAircraft` ·
> Requirement IDs: C12, C13, C15, C16, C19, C41, C58 · Acceptance cases: A19, A20, A21, A22, A23, A24, A74, A88 (plus
> A225–A228 proposed in §9)

## 1. Why this stage matters

Final assembly works three shifts on calendars that differ per aircraft line: a working Saturday on one line, a holiday on
another, a line whose calendar ends before its due date. Every placement must fall inside an eligible shift of **its own
line's** admitted calendar, inside open regular windows (not during breaks), start no later than the no-start cutoff, fit
its finish, and use overtime only when authorized. Get one of these wrong and either the plan is unworkable on the floor or
it is "feasible" only because a rule was quietly relaxed.

This stage is also where three different dates meet and must never be confused:

| Date | Source | Meaning | Used for |
| --- | --- | --- | --- |
| **Earliest authorized start** | `CS_OP_LOAD` of the job's station (same source run) | No work before it | Feasibility (V4 `BEFORE_CS_EARLIEST`) |
| **Station gate** | `CS_OP_UNLOAD` of the job's station | Recognition pressure, NOT a deadline (`cs.hard_latest = NONE`) | Behind-station recognition (stage 23) |
| **Delivery due** | `CS_OP_UNLOAD` of station **744** + **2 days**, to the **end of that local day** | When lateness — and late-delivery cost — begins (OD-06, D-31) | The economic objective (stage 14) |

Finally, the calendar decides whether lateness can be costed at all: a line whose admitted calendar ends at or before its
due instant can be planned on time or not at all — never late — so its late-delivery cost silently disappears. FOCUS never
adds a calendar day; it reports `CALENDAR_ENDS_BEFORE_DUE` (D-30, DEC-28).

## 2. Read first

| Read | Why |
| --- | --- |
| `docs/reference/06_SCHEDULING_CONSTRAINTS.md` groups **G10, G11, G12, G23** | The constraint groups this stage owns and their validator checks (V3, V4, E_CS) |
| `docs/reference/05_ECONOMIC_OBJECTIVE.md` §3 (due instant), §9 (coverage gaps) | The due rule and why coverage matters to the objective |
| `docs/reference/09_DATA_SOURCES.md` — `cday_op_plan`, `cs_windows` | Every input column and its codes |
| `docs/sql/01_source_web_app.md` — `WEB_APP.FOCUS_CDAY_OP_PLAN`, `WEB_APP.FOCUS_CS_WINDOWS` | Verified source types (no primary keys; duplicates possible) |
| `docs/sql/05_focus_snapshot_work.md` — `SnapshotAircraft`, `SnapshotCalendarDay`, `SnapshotShift`, `SnapshotControlStationFact` | The projection rows you write |
| `docs/reference/03_POLICY_REGISTRY.md` — `shift.*`, `calendar.*`, `cs.*`, `due.*` | Values and authority labels |
| `docs/reference/04_DECISIONS_AND_LESSONS.md` — OD-04, OD-05, OD-06, D-30, DEC-28, D-31 | Decided and open semantics |
| `docs/reference/13_ACCEPTANCE_CATALOG.md` — A19–A24, A74, A88 | Exact acceptance wording |

## 3. Inputs you can rely on

- From stage 06: the captured rows of `cday_op_plan` (`WHERE IS_ACTIVE = 1`) and `cs_windows` (`WHERE IS_ACTIVE = 1`) **of
  the same source run as every other dataset**, the receipt's `active_load_ids` per line for `cs_windows`, the dataset
  timezone policy, the census lines and jobs (line, station text, status class), the cutoff and the active policy.
- From stage 09: which jobs are open (coverage is checked per line with open work).
- Settings: `FOCUS_SITE` (the site label in shift ids), the policy revision.

## 4. Deliverables

### 4.1 `focus/calendar.py` — the one calendar/clock authority

All engine instants are **integer UTC minutes since the Unix epoch** (stage 02). Every shift boundary is built
**independently from its local wall-clock time** in `shift.timezone` and then converted to UTC, so a DST change alters
real elapsed time; there is never a packed 1,440/1,470-minute day and never `local_day × 1440` arithmetic.

```python
@dataclass(frozen=True)
class ShiftPolicy:
    timezone: str                                  # shift.timezone = "America/New_York" (user_requirement)
    start_local: Mapping[int, time]                # shift.start_local {1: 06:00, 2: 14:30, 3: 23:00} (user_requirement)
    wall_minutes: Mapping[int, int]                # shift.wall_minutes {1: 510, 2: 510, 3: 420} (manual_specified)
    regular_minutes: Mapping[int, int]             # shift.regular_minutes {1: 430, 2: 430, 3: 340} (user_requirement)
    protected: Mapping[int, tuple[tuple[str, int, int], ...]]   # shift.protected_windows: (kind, local offset min, minutes)
    no_start_buffer: int                           # shift.no_start_buffer_minutes = 30 (user_requirement)
    maximum_ot_minutes: int                        # shift.maximum_ot_minutes = 60 (user_requirement)
    ot_window: tuple[str, int]                     # shift.ot_window = ("WALL_END", 60) (fixture_default)
    dst_regular_cap: str                           # shift.dst_regular_cap = "MIN_NOMINAL_AND_OPEN_PHYSICAL" (fixture_default)
    nonexistent_local_time: str                    # "SHIFT_FORWARD"; ambiguous_local_time: "FIRST_OCCURRENCE"
    @classmethod
    def from_policy(cls, policy: Policy) -> "ShiftPolicy": ...

@dataclass(frozen=True, eq=False)
class Shift:
    id: str                         # "<site>:<local start date>:S<n>", e.g. "DEMO:2026-10-26:S1"
    site: str
    start_date: date                # LOCAL start date label (S3 belongs to the date it starts, 23:00)
    number: int                     # 1, 2, 3
    start: int; end: int            # UTC minutes, built independently from local start and local start + wall minutes
    regular_windows: tuple[tuple[int, int], ...]          # open regular windows (protected windows removed), time order
    protected_windows: tuple[tuple[int, int, str], ...]   # (start, end, kind) PRE/BREAK/LUNCH/POST, clipped to the shift
    ot_windows: tuple[tuple[int, int], ...]               # physical OT windows (fixture: one, [end, end + 60))
    nominal_regular: int            # 430 / 430 / 340
    open_minutes: int               # physical minutes in regular_windows
    regular_cap: int                # min(nominal_regular, open_minutes) — never an extra hour after a DST change
    cutoff_coord: int               # max(0, regular_cap − no_start_buffer)
    cutoff_instant: int             # earliest instant whose coordinate equals cutoff_coord (see §6.3)
    maximum_ot_minutes: int         # 60
    dst_adjusted: bool              # wall or cap differs from nominal because of DST

    def coord(self, t: int) -> int: ...                    # open regular minutes in [start, t)
    def in_regular_window(self, t: int) -> bool: ...
    def next_open(self, t: int) -> int | None: ...          # earliest instant >= t inside an open regular window
    def valid_start(self, t: int) -> bool: ...              # in_regular_window(t) and coord(t) <= cutoff_coord
    def latest_start(self) -> int: ...                      # == cutoff_instant
    def advance(self, start: int, minutes: int, ot_allowed: int = 0
                ) -> tuple[int, tuple[tuple[int, int, bool], ...]] | None: ...   # (end, segments[(s, e, is_ot)]) or None
    def contiguous_free(self, t: int, minutes: int, include_ot: bool) -> int | None: ...

def build_shift(day: date, number: int, policy: ShiftPolicy, site: str) -> Shift: ...      # memoized, pure
def shifts_between(first: date, last: date, policy: ShiftPolicy, site: str) -> list[Shift]: ...
def parse_shift_id(shift_id: str) -> tuple[str, date, int]: ...
def local_date_of(minute: int, policy: ShiftPolicy) -> date: ...
def shift_containing(minute: int, policy: ShiftPolicy, site: str) -> Shift | None: ...
def shift_local_minute(day: date, number: int, wall: str, policy: ShiftPolicy, site: str) -> int: ...

@dataclass(frozen=True)
class CalendarDay:
    day: date; status: str          # WORKING | WEEKEND | NONWORKING | UNKNOWN
    position: str | None; load_id: int; last_modified: date | None; raw_status: str | None

@dataclass(frozen=True)
class LineCalendar:
    line: int
    status: str                     # ADMITTED | MISSING | CONFLICT
    load_id: int | None; min_date: date | None; max_date: date | None
    days: tuple[CalendarDay, ...]; holes: tuple[date, ...]; conflict_days: tuple[date, ...]
    reasons: tuple[str, ...]; revision: str        # first 16 hex of SHA-256 over (day, status, load_id)

def admit_line_calendars(rows, policy: Policy, lines: Iterable[int]) -> dict[int, LineCalendar]: ...

class CalendarService:              # shared by engine, repair, solver, validator (via the snapshot), serializer, UI
    def __init__(self, calendars: Mapping[int, LineCalendar], shift_policy: ShiftPolicy, site: str): ...
    def day_status(self, line: int, day: date) -> str | None: ...       # None = hole, outside bounds, UNKNOWN or no calendar
    def eligible(self, line: int, shift: Shift) -> RuleDecision: ...     # WORKDAY / S3_EXCEPTION / NONWORKING_DAY / …
    def bounds(self, line: int) -> tuple[date, date] | None: ...
    def line_shifts(self, line: int, start_minute: int, end_minute: int | None = None) -> list[Shift]: ...  # eligible only

def coverage_gaps(calendars, due_at: Mapping[int, datetime | None], open_lines, cutoff_minute: int,
                  shift_policy: ShiftPolicy, site: str) -> list[ReadinessGapRow]: ...
def horizon_dates(calendars) -> tuple[date, date] | None: ...
```

### 4.2 `focus/data/cs_windows.py` — same-run control-station facts and the due instant

```python
@dataclass(frozen=True)
class CSFact:
    line: int; station_text: str; station: int | None; is_due_station: bool
    status: str                      # ADMITTED | GAP | CONFLICT | POLICY_MISSING
    reason: str | None               # CS_WINDOW_GAP, CS_LOAD_CONFLICT, CS_ROW_CONFLICT, CS_EARLIEST_MISSING, …
    load_id: int | None; active_load_ids: tuple[int, ...]; mbu: str | None
    load_ref_pos: str | None; load_offset: int | None; cs_op_load: date | None
    unload_ref_pos: str | None; unload_offset: int | None; cs_op_unload: date | None
    date_mode: str; date_semantics: str   # CONFIRMED | UNCONFIRMED (OD-05)
    earliest_at: datetime | None; gate_date: date | None; hard_latest_at: datetime | None
    due_proxy: date | None; due_at: datetime | None
    source_dataset_id: str; source_row_ordinals: tuple[int, ...]

def needed_pairs(census) -> set[tuple[int, str]]: ...   # (line, station text) of every non-complete job + (line, "744") per census line
def build_cs_facts(rows, needed: set[tuple[int, str]], receipt_active_loads: Mapping[str, int], policy: Policy,
                   site_tz: str, calendars: Mapping[int, LineCalendar], source_dataset_id: str) -> dict[tuple[int, str], CSFact]: ...
def due_instant(fact: CSFact | None, policy: Policy) -> tuple[datetime | None, str | None]: ...   # (due, unknown reason)
```

`due_instant` is the **only** implementation of the delivery-due rule. The economics repository (stage 14) calls it; it
never recomputes the due.

### 4.3 Snapshot sections and projection rows

- Snapshot payload (fields of `PlanningSnapshot`, stage 02): `calendars` (one `LineCalendar` per census line), `shifts`
  (every `Shift` in `horizon_dates`), `raw_cs_rows` (the captured active rows, for E_CS) and `cs_facts` (raw fields +
  resolved values + lineage; the due of each line rides on its station-744 fact as `due_proxy`/`due_at`, or the unknown
  cause); coverage and calendar gaps are `readiness_gaps` entries.
- Projection rows (your mappers in `focus/data/work_projection.py`, the one S05 writer completed in prompt 12 §4.4 and
  called by stage 06's projection step): `focus.SnapshotCalendarDay` (one row per line and date inside
  the admitted bounds; holes as `HOLE` rows; S1/S2 and S3 decisions), `focus.SnapshotShift` (every shift instance of the
  horizon), `focus.SnapshotControlStationFact` (every needed pair), and on `focus.SnapshotAircraft` the columns
  `CalendarStatus`, `CalendarLoadId`, `CalendarMinDate`, `CalendarMaxDate`, `CalendarHoles`, `CalendarConflictDays`,
  `CalendarRevision`, `Cs744LoadDate`, `Cs744UnloadDate`, `DueProxyDate`, `DueUtc`, `DueState`, `DueUnknownReason`,
  `CoverageGap`, `LastEligibleShiftEndUtc`.
- Column map. `SnapshotCalendarDay`: `CalendarDate`, `DayStatus` (or `HOLE`), `RawDayStatus`, `Position`, `LoadId`,
  `LastModifiedDate` ← `CalendarDay`; `S12Decision`, `S3Decision` ← `CalendarService.eligible` for S1/S2 and S3 of that
  date. `SnapshotShift`: `ShiftId`, `Site`, `ShiftDate`, `ShiftNumber` ← `Shift.id/site/start_date/number`; `TimeZone`
  ← `shift.timezone`; `StartLocal` ← local start wall time; `StartUtc`, `EndUtc`, `NoStartCutoffUtc` ← `start`, `end`,
  `cutoff_instant`; `WallMinutes` ← `end − start`; `NominalRegularMinutes`, `OpenRegularMinutes`, `RegularCapMinutes`,
  `NoStartCutoffCoord` ← `nominal_regular`, `open_minutes`, `regular_cap`, `cutoff_coord`; `RegularWindowsJson`,
  `ProtectedWindowsJson` ← the windows as ISO pairs (protected with kind); `OtWindowStartUtc`, `OtWindowEndUtc`,
  `OtMaxMinutes` ← the OT window and `maximum_ot_minutes`; `DstAdjusted`. `SnapshotControlStationFact`: one row per
  needed pair, every `CSFact` field under its column name (`StationText`, `ControlStation`, `IsDueStation`, `Mbu`,
  `LoadId`, `ActiveLoadIdsJson`, `LoadRefPos`, `LoadOffset`, `CsOpLoadDate`, `UnloadRefPos`, `UnloadOffset`,
  `CsOpUnloadDate`, `DateMode`, `DateSemanticsStatus`, `FactStatus`, `ReasonCode`, `EarliestUtc`, `GateDate`,
  `HardLatestUtc`, `DueProxyDate`, `DueUtc`, `SourceDatasetId`, `SourceRowOrdinalsJson`); `SourceTimezone` ← the site
  zone used for the dates (R10.20).
- Readiness gaps (`focus.ReadinessGap`): every code of §8 with its scope and effect.

## 5. Rules

**Line calendars**

- **R10.1 (C13)** Each census line uses only its own active `FOCUS_CDAY_OP_PLAN` rows. Exactly one active generation
  (`LOAD_ID`) per line is admitted (`calendar.generation_selector = SINGLE_ACTIVE_LOAD`, `fixture_default`); more than one →
  line `CONFLICT` with `CALENDAR_GENERATION_CONFLICT` (effect `BLOCKS_ALL_PLANS` for the line; every job on it BLOCKED). The
  alternative selector `MAX_LOAD_ID` is allowed only by policy and then records `GENERATION_SELECTED_BY_POLICY` (INFO).
  No active rows → line `MISSING` with `CALENDAR_MISSING` (BLOCKS_ALL_PLANS).
- **R10.2 (C13)** Status, never weekday: `calendar.working_statuses = [WORKING]` is eligible;
  `calendar.nonworking_statuses = [WEEKEND, NONWORKING]` is not. Any other or null status → `UNKNOWN` (the date is
  unusable). A working Saturday is allowed; a weekday holiday is denied.
- **R10.3 (C13)** The admitted bounds are the first and last dates of the generation; they are **hard**. A date missing
  inside the bounds is a **hole** (unusable; gap `CALENDAR_HOLES` INFO with the count); a date with two statuses becomes
  `UNKNOWN` (gap `CALENDAR_DAY_CONFLICT` INFO). Dates outside the bounds are unknown. **No weekday fallback, no automatic
  extension** (`calendar.extend_horizon = false`; `optimizer.horizon = CALENDAR_BOUNDS`).
- **R10.4 (C13)** `IS_ACTIVE` and every bit are read as real booleans; a text loader must never turn `"0"` into true.

**Shifts**

- **R10.5 (C15)** Three shifts: S1 06:00 (wall 510 min), S2 14:30 (wall 510), S3 23:00 (wall 420) local in
  `America/New_York`. A shift is labeled by its **local start date** (`shift.date_label = start_date`): S3 that starts at
  23:00 on 2026-10-26 is `…:2026-10-26:S3` even though most of it runs on 2026-10-27.
- **R10.6 (C15)** Build `start = local_to_utc(date + start_local)` and `end = local_to_utc(date + start_local + wall)`
  **independently**. Nonexistent local times (spring forward) shift forward to the first valid minute
  (`SHIFT_FORWARD`); ambiguous local times (fall back) take the first occurrence (`FIRST_OCCURRENCE`). Both are
  `fixture_default`; live labor policy must confirm them (OD-04).
- **R10.7 (C15)** Protected windows (`shift.protected_windows`, `fixture_default`; real breaks are OD-04) are placed at
  local offsets from the local start, converted independently, clipped to the shift and removed from the open windows.
  Fixture: S1 and S2 — PRE +0 for 15, BREAK +180 for 20, LUNCH +300 for 30, POST +495 for 15; S3 — PRE +0 for 15, BREAK +180
  for 20, LUNCH +240 for 30, POST +405 for 15. Open minutes on a normal day: 430 / 430 / 340.
- **R10.8 (C15)** Regular cap = `min(nominal regular minutes, open physical minutes)` (`shift.dst_regular_cap =
  MIN_NOMINAL_AND_OPEN_PHYSICAL`): a DST night never manufactures an extra hour of regular work, and a short night caps the
  budget at what physically exists.
- **R10.9 (C15)** Overtime: one physical OT window per shift (fixture `[end, end + 60)`, anchor `WALL_END`). At most
  `shift.maximum_ot_minutes = 60` per person per shift, counted once, and **only with a person's authorization**
  (`focus_stage.OvertimeAuthorization`, stage 07). Live without authority → OT 0 (OD-04). This stage exposes the window; the
  duty ledger (stage 13) enforces the per-person budget.
- **R10.10 (C19)** No new start after the cutoff: `cutoff_coord = max(0, regular_cap − shift.no_start_buffer_minutes)`
  (30), mapped through the open windows to `cutoff_instant`. A start `t` is valid when it lies in an open regular window
  **and** `coord(t) ≤ cutoff_coord`: **equality is allowed, cutoff + 1 minute is rejected**. Overtime never moves the
  cutoff. The finish fit (`advance`) is a separate check. The same rule applies to production, QA and support phases.
- **R10.11 (C15)** Work, travel, tool, wait and other duty all consume capacity; travel never occurs during a protected
  window. (Enforced by stage 13 using the windows defined here.)

**Shift eligibility on a line (C16)**

- **R10.12 (C16)** S1 and S2 need the line's date `d` to be `WORKING` (else `NONWORKING_DAY`; unknown date →
  `CALENDAR_DATE_UNKNOWN`).
- **R10.13 (C16)** S3 is allowed on a `WORKING` date `d` (`WORKDAY`) — **even when `d + 1` is nonworking**. S3 on a
  nonworking date `d` is allowed **only** when the same line's `d + 1` is evidenced `WORKING` (`S3_EXCEPTION`); `d + 1`
  nonworking → `S3_NONWORKING`; `d + 1` unknown/hole/outside bounds → `S3_NEXT_DAY_UNKNOWN` (unknown, not allowed). Both
  dates must come from the same line and generation. Physical crew availability across midnight is still required
  (stage 07/13).

**Control-station facts (C12)**

- **R10.14 (C12)** CS facts come **only** from `FOCUS_CS_WINDOWS` rows captured **in the same source run** as the snapshot.
  The optimizer never queries CS windows again, and no other head is attached to the snapshot. A row whose `LOAD_ID`
  differs from the receipt's `active_load_ids[line]` rejects the run (`CS_GENERATION_MISMATCH`, stage 06).
- **R10.15 (C12)** Needed pairs = `(line, station text)` of every non-complete job + `(line, "744")` for every census line.
  For each pair, in order: policy problem first (`cs.date_mode` not RESOLVED/OFFSET_FROM_REFERENCE or `cs.date_instant` ≠
  LOCAL_MIDNIGHT → `CS_CONVERSION_POLICY_MISSING`; no valid site zone `shift.timezone` → `CS_SOURCE_TIMEZONE_MISSING`;
  status POLICY_MISSING); station
  text not all digits → `CS_STATION_UNPARSEABLE`; no active row → `CS_WINDOW_GAP` (GAP); more than one active load →
  `CS_LOAD_CONFLICT` (CONFLICT — **never** MAX(load)); duplicate active rows differing on (CS_OP_LOAD, CS_OP_UNLOAD,
  LOAD_OFFSET, UNLOAD_OFFSET, LOAD_REF_POS, UNLOAD_REF_POS, MBU) → `CS_ROW_CONFLICT`; offset mode without
  `cs.offset_day_basis` → `CS_CONVERSION_POLICY_MISSING`; earliest unresolved → `CS_ANCHOR_UNRESOLVED` or
  `CS_EARLIEST_MISSING` (GAP); otherwise ADMITTED.
- **R10.16 (C12)** Raw fields are preserved exactly (reference positions, **signed** offsets, resolved dates, MBU, load id,
  modified date) with the dataset id and row ordinals, so the validator (E_CS) can compare them with the original rows. A
  gap is never filled from another station, another line or the line calendar.
- **R10.17 (C12)** Earliest authorized start = local midnight of the earliest date (RESOLVED mode: `CS_OP_LOAD`). It is a
  feasibility floor (V4 `BEFORE_CS_EARLIEST`). The gate date (`CS_OP_UNLOAD`) is recognition pressure, never a deadline; a
  hard latest exists only when `cs.hard_latest ≠ NONE`. Past and day-zero gates are retained, never dropped. A missed gate
  never prohibits remaining work.
- **R10.18 (C12)** While `cs.date_mode` carries authority `open_decision` (OD-05), every live job is **executable-only**
  `CS_DATE_SEMANTICS_UNCONFIRMED` (kept in FORECAST). Fixture mode admits the fixture semantics (`RESOLVED`, dates already
  resolved, offsets 0).
- **R10.19 (C12)** A non-admitted CS fact blocks its jobs when `cs.required_for_scheduling = true`.
- **R10.20 (C12)** **Date columns denote local site days.** `CALENDAR_DATE`, `CS_OP_LOAD` and `CS_OP_UNLOAD` are calendar
  days of the site and are turned into instants in the **site zone** (`shift.timezone`), never in the dataset's timestamp
  zone (`docs/reference/09_DATA_SOURCES.md` §2.4, resolution DC-03). (The first build converted CS dates in the dataset zone;
  with the live map `{"*": "UTC"}` the earliest floor fell at UTC midnight — 20:00 the previous evening on the floor —
  while the due used New York midnight. Record the rule under OD-05 for the owner's confirmation; until confirmed, R10.18
  keeps live jobs out of executable plans anyway.)

**Delivery due (C41) and coverage (C58)**

- **R10.21 (C41)** The delivery due of a line = **`CS_OP_UNLOAD` of its station-744 fact + `due.grace_days` (2) calendar
  days**, as a **whole local day**: the due instant is the next local midnight after that date in `shift.timezone`
  (`due.instant = END_OF_LOCAL_DATE`), converted to UTC. Lateness begins the next minute. There is no other grace period
  and no cap (owner decisions OD-06 2026-11-02, D-31 2026-11-11, label `owner_decision`). The due grace key is separate from
  the recognition grace `gate.proxy_grace_days` (the first build reused one key for both).
- **R10.22 (C41)** The due depends **only on an unambiguous, resolved unload date** of the line's (line, 744) fact. It is
  **unknown** (`DUE_UNKNOWN`, with the first cause in `SnapshotAircraft.DueUnknownReason`) when there is no 744 row
  (`CS_WINDOW_GAP`), two active loads (`CS_LOAD_CONFLICT`), disagreeing duplicates (`CS_ROW_CONFLICT`), a missing
  conversion policy or site zone (`CS_CONVERSION_POLICY_MISSING`, `CS_SOURCE_TIMEZONE_MISSING`), an unresolvable unload
  anchor in offset mode (`CS_ANCHOR_UNRESOLVED`) or a null `CS_OP_UNLOAD` (`CS_UNLOAD_MISSING`); the aircraft's late cost
  is then unknown. A 744 row whose **`CS_OP_LOAD` is null** is a station gap (`CS_EARLIEST_MISSING`: the station-744 jobs
  are blocked) but **does not erase the due** (`09_DATA_SOURCES.md` §10, resolution DC-10). No customer
  delivery date exists in any source; nothing else may stand in for it.
- **R10.23 (C58)** Coverage, per line with open work and an admitted calendar: no eligible shift ends after the cutoff →
  `CALENDAR_NO_DAYS_LEFT` (effect BLOCKS_ALL_PLANS for the line); the latest end of any eligible shift after the cut,
  **counting its OT window end**, is at or before the due instant → `CALENDAR_ENDS_BEFORE_DUE` (INFO; a late finish can never
  be planned, so the line's lateness is never costed). FOCUS never adds a day; the calendar producer must cover past each
  line's due, including days after roll-out for aircraft that are already late (DEC-28).

## 6. Algorithms and data flow

### 6.1 Building a shift

```python
def _build(day, n, pol, site):
    sl = datetime.combine(day, pol.start_local[n]); el = sl + timedelta(minutes=pol.wall_minutes[n])
    start, end = to_minute(local_to_utc(sl, pol.tz)), to_minute(local_to_utc(el, pol.tz))
    prot = sorted((max(start, to_minute(local_to_utc(sl + timedelta(minutes=off), pol.tz))),
                   min(end, to_minute(local_to_utc(sl + timedelta(minutes=off + m), pol.tz))), kind)
                  for kind, off, m in pol.protected[n])
    prot = [p for p in prot if p[1] > p[0]]                 # a window collapsed by spring-forward disappears
    windows, cursor = [], start
    for ps, pe, _ in prot:
        if ps > cursor: windows.append((cursor, ps))
        cursor = max(cursor, pe)
    if cursor < end: windows.append((cursor, end))
    open_minutes = sum(we - ws for ws, we in windows)
    cap = min(pol.regular_minutes[n], open_minutes)
    cc = max(0, cap - pol.no_start_buffer)
    cutoff = _instant_of_coord(windows, cc)                 # §6.3
    ot = ((end, end + pol.ot_window[1]),) if pol.ot_window[1] > 0 else ()
    return Shift(f"{site}:{day.isoformat()}:S{n}", site, day, n, start, end, tuple(windows), tuple(prot), ot,
                 pol.regular_minutes[n], open_minutes, cap, cc, cutoff, pol.maximum_ot_minutes,
                 (end - start) != pol.wall_minutes[n] or cap != pol.regular_minutes[n])
```

### 6.2 Coordinates, starts and placement

```python
def coord(self, t):                         # open regular minutes in [start, t)
    total = 0
    for ws, we in self.regular_windows:
        if t <= ws: break
        total += min(t, we) - ws
    return total

def valid_start(self, t):  return self.in_regular_window(t) and self.coord(t) <= self.cutoff_coord

def advance(self, start, minutes, ot_allowed=0):
    """Place `minutes` of active duty from `start` through open regular windows, then the OT window
    (at most ot_allowed). Returns (end, segments) or None if the shift cannot hold the work."""
    # walk regular windows from start; then, if minutes remain, require ot_allowed >= remaining and the OT window to fit
    # merge touching segments of the same kind; protected windows are never used
```

### 6.3 The cutoff instant

```python
def _instant_of_coord(windows, cc):
    acc = 0
    for i, (ws, we) in enumerate(windows):
        length = we - ws
        if acc + length >= cc:
            t = ws + (cc - acc)
            if t == we:                     # coordinate reached exactly at a window end: next valid start is the next window
                t = windows[i + 1][0] if i + 1 < len(windows) else we
            return t
        acc += length
    return windows[0][0] if windows else 0
```

### 6.4 Worked shift vectors (America/New_York, fixture protected windows) — every one is a test

| Shift | Start → end (local / UTC) | Wall | Open | Cap | Cutoff coord | Cutoff instant |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| 2026-10-26 S1 | 06:00 EDT → 14:30 EDT (10:00Z → 18:30Z) | 510 | 430 | 430 | 400 | **13:45 EDT** (17:45Z) |
| 2026-10-26 S2 | 14:30 EDT → 23:00 EDT (18:30Z → 03:00Z) | 510 | 430 | 430 | 400 | **22:15 EDT** (02:15Z) |
| 2026-10-26 S3 | 23:00 EDT → 06:00 EDT (03:00Z → 10:00Z) | 420 | 340 | 340 | 310 | **05:15 EDT** (09:15Z) |
| 2026-10-31 S3 (fall back) | 23:00 EDT → 06:00 **EST** (03:00Z → 11:00Z) | **480** | 400 | **340** | 310 | **04:15 EST** (09:15Z) |
| 2026-11-01 S1 | 06:00 EST → 14:30 EST (11:00Z → 19:30Z) | 510 | 430 | 430 | 400 | 13:45 EST (18:45Z) |
| 2026-03-07 S3 (spring forward) | 23:00 EST → 06:00 **EDT** (04:00Z → 10:00Z) | **360** | **300** | **300** | 270 | **05:15 EDT** (09:15Z) |

Fall back: the repeated hour adds 60 real minutes, but the regular cap stays 340 (no manufactured hour). Spring forward:
the S3 BREAK at local 02:00–02:20 does not exist and disappears; open minutes drop to 300, so the cap is 300. S1 protected
windows on 2026-10-26 (UTC): PRE 10:00–10:15, BREAK 13:00–13:20, LUNCH 15:00–15:30, POST 18:15–18:30; OT window 18:30–19:30.

No-start boundary (A22) on 2026-10-26 S1: a start at 13:44 and at **13:45** EDT is valid (coord 399, 400); **13:46** is
rejected (coord 401). Adding OT 60 does not move the cutoff.

### 6.5 Line calendar admission and S3 eligibility

```python
def admit_line_calendars(rows, policy, lines):
    by_line = group active rows by int(LINE_NUMBER)            # IS_ACTIVE read as a real bit
    for line in sorted(lines):
        if not by_line[line]: MISSING (CALENDAR_MISSING); continue
        gens = sorted({LOAD_ID})
        if len(gens) > 1: CONFLICT unless selector MAX_LOAD_ID (then GENERATION_SELECTED_BY_POLICY)
        days = {}; conflicts = set()
        for r in rows of the chosen generation:
            status = DAY_STATUS if in working ∪ nonworking else "UNKNOWN"
            if date in days and days[date].status != status: conflicts.add(date)
            days[date] = CalendarDay(...)
        for d in conflicts: days[d] = UNKNOWN; reason CALENDAR_DAY_CONFLICT
        holes = dates in [min(days), max(days)] not in days; reason CALENDAR_HOLES
        revision = sha256_hex(canonical [(day, status, load_id) sorted])[:16]
        ADMITTED

def eligible(line, shift):
    status = day_status(line, shift.start_date)                # None for hole / outside bounds / UNKNOWN
    if no admitted calendar: unknown CALENDAR_MISSING / CALENDAR_CONFLICT
    if status is None: unknown CALENDAR_DATE_UNKNOWN
    if shift.number in (1, 2): allow WORKDAY if WORKING else deny NONWORKING_DAY
    if status == WORKING: allow WORKDAY                        # S3 on a working date, whatever d+1 is
    nxt = day_status(line, shift.start_date + 1 day)
    if nxt is None: unknown S3_NEXT_DAY_UNKNOWN
    return allow S3_EXCEPTION if nxt == WORKING else deny S3_NONWORKING
```

Fixture calendar (A19/A20; `docs/reference/14_SYNTHETIC_FIXTURES.md`): lines 1301–1306, dates 2026-10-24 … 2026-11-15,
`LOAD_ID` 7001; Saturday 2026-10-24 WORKING; Sunday 2026-10-25 NONWORKING; Monday 2026-10-26 WORKING; holiday variant
Monday 2026-11-02 NONWORKING before WORKING Tuesday 2026-11-03; one removed date for the hole case.

| Case | Expected |
| --- | --- |
| S1 on Saturday 2026-10-24 (WORKING) | allowed `WORKDAY` |
| S3 on Saturday 2026-10-24 (WORKING), Sunday nonworking | allowed `WORKDAY` (working-d S3 is never rejected for d+1) |
| S3 on Sunday 2026-10-25 (NONWORKING), Monday WORKING | allowed `S3_EXCEPTION` |
| S1 on Sunday 2026-10-25 | denied `NONWORKING_DAY` |
| S3 on holiday Monday 2026-11-02, Tuesday WORKING | allowed `S3_EXCEPTION` |
| S3 on a nonworking date whose next date is a hole | unknown `S3_NEXT_DAY_UNKNOWN` |
| Any shift on a hole date / outside 2026-10-24…2026-11-15 | unknown `CALENDAR_DATE_UNKNOWN` |

### 6.6 CS facts and the due

```python
def build_cs_facts(rows, needed, receipt_loads, policy, site_tz, calendars, ds_id):
    policy_problem = (cs.date_mode not in {RESOLVED, OFFSET_FROM_REFERENCE} or cs.date_instant != LOCAL_MIDNIGHT) \
                     and "CS_CONVERSION_POLICY_MISSING" or (site_tz is None and "CS_SOURCE_TIMEZONE_MISSING")
    idx = active rows keyed by (int(LINE_NUMBER), int(CONTROL_STATION))
    for (line, text) in sorted(needed):
        if policy_problem: POLICY_MISSING(policy_problem); continue
        if not text.isdigit(): GAP(CS_STATION_UNPARSEABLE); continue
        rs = idx.get((line, int(text)), [])
        if not rs: GAP(CS_WINDOW_GAP); continue
        loads = sorted({r.LOAD_ID for r in rs})
        if len(loads) > 1: CONFLICT(CS_LOAD_CONFLICT, active_load_ids=loads); continue
        sigs = {(r.CS_OP_LOAD, r.CS_OP_UNLOAD, r.LOAD_OFFSET, r.UNLOAD_OFFSET, r.LOAD_REF_POS, r.UNLOAD_REF_POS, r.MBU) for r in rs}
        if len(sigs) > 1: CONFLICT(CS_ROW_CONFLICT); continue
        # the two dates resolve independently: a missing earliest never erases the gate or the due (DC-10)
        earliest_date = r.CS_OP_LOAD if mode == RESOLVED else anchor_plus_offset(calendars[line], r.LOAD_REF_POS, r.LOAD_OFFSET)
        gate = r.CS_OP_UNLOAD if mode == RESOLVED else anchor_plus_offset(calendars[line], r.UNLOAD_REF_POS, r.UNLOAD_OFFSET)
        due_proxy = gate + timedelta(days=due.grace_days) if text == due.proxy_station and gate is not None else None
        hard_latest = None if cs.hard_latest == "NONE" or gate is None else local_midnight(gate + 1 day, site_tz)
        if earliest_date is None:
            GAP(CS_ANCHOR_UNRESOLVED if mode != RESOLVED else CS_EARLIEST_MISSING, gate_date=gate, due_proxy=due_proxy); continue
        earliest = local_midnight(earliest_date, site_tz)                    # R10.20: site zone, never the dataset zone
        ADMITTED(earliest_at=earliest, gate_date=gate, hard_latest_at=hard_latest, due_proxy=due_proxy, ...)

def due_instant(fact, policy):
    if fact is None:                return None, "CS_WINDOW_GAP"                      # no needed-pair fact at all
    if fact.status in ("CONFLICT", "POLICY_MISSING") or fact.reason in ("CS_WINDOW_GAP", "CS_STATION_UNPARSEABLE"):
        return None, fact.reason
    if fact.due_proxy is None:
        return None, "CS_ANCHOR_UNRESOLVED" if fact.date_mode != "RESOLVED" and fact.cs_op_unload is None else "CS_UNLOAD_MISSING"
    return local_midnight(fact.due_proxy + timedelta(days=1), policy.str("shift.timezone")), None   # END_OF_LOCAL_DATE
```

Due vectors (A74): unload 2026-10-28 → proxy 2026-10-30 → due **2026-10-31T04:00Z**; unload 2026-03-08 → proxy 2026-03-10 →
due **2026-03-11T04:00Z** (after spring-forward, EDT); unload 2026-10-30 → proxy 2026-11-01 → due **2026-11-02T05:00Z**
(after fall-back, EST). A finish at the due instant is on time; one minute later costs rate ÷ 1,440.

### 6.7 Coverage

```python
def coverage_gaps(calendars, due_at, open_lines, cutoff, pol, site):
    svc = CalendarService(calendars, pol, site)
    for line in sorted(open_lines):
        if calendars[line].status != "ADMITTED": continue             # already reported by admission
        left = svc.line_shifts(line, cutoff)
        if not left: yield (CALENDAR_NO_DAYS_LEFT, line, BLOCKS_ALL_PLANS); continue
        last = max(max(s.end, max((e for _, e in s.ot_windows), default=s.end)) for s in left)
        due = due_at.get(line)
        if due is not None and last <= to_minute(due): yield (CALENDAR_ENDS_BEFORE_DUE, line, INFO)
```

## 7. SQL Server objects

| Object | Use | Dictionary |
| --- | --- | --- |
| `WEB_APP.FOCUS_CDAY_OP_PLAN` | read, `WHERE IS_ACTIVE = 1`, projection `LINE_NUMBER, LINE, CALENDAR_DATE, POSITION, DAY_STATUS, LAST_MODIFIED_DT, LOAD_ID, LOAD_TS, IS_ACTIVE` | `docs/sql/01_source_web_app.md` |
| `WEB_APP.FOCUS_CS_WINDOWS` | read, `WHERE IS_ACTIVE = 1`, projection `MBU, CONTROL_STATION, LINE_NUMBER, LOAD_REF_POS, LOAD_OFFSET, CS_OP_LOAD, UNLOAD_REF_POS, UNLOAD_OFFSET, CS_OP_UNLOAD, LAST_MODIFIED_DT, LOAD_ID, LOAD_TS, IS_ACTIVE` | same |
| `focus.SnapshotCalendarDay`, `focus.SnapshotShift`, `focus.SnapshotControlStationFact`, `focus.SnapshotAircraft` (calendar/due columns) | write (projection step) | `docs/sql/05_focus_snapshot_work.md` |
| `focus.ReadinessGap` | write calendar, CS and coverage gaps | `docs/sql/04_focus_source_runs.md` |

Read-only readiness queries to ship (they read source tables only, never write): `queries/calendars/calendar_generations.sql`
(per line and load: min/max date, distinct dates, holes inside bounds, working/nonworking/unknown rows, conflicting dates,
active generations per line) and `queries/calendars/cs_window_grain.sql` (per line and station: active loads, active rows,
distinct signatures, min/max offsets, null load/unload dates, latest load time). Both bounded, parameterized, allowlisted.

## 8. Failure behavior and reason codes

| Code | Scope / effect | Trigger |
| --- | --- | --- |
| `CALENDAR_MISSING` | line gap BLOCKS_ALL_PLANS; jobs BLOCKED | no active calendar rows for a census line |
| `CALENDAR_GENERATION_CONFLICT` | line gap BLOCKS_ALL_PLANS; jobs BLOCKED | more than one active load, no approved selector |
| `CALENDAR_HOLES` / `CALENDAR_DAY_CONFLICT` | line gap INFO | missing dates inside bounds / a date with two statuses |
| `GENERATION_SELECTED_BY_POLICY` | line gap INFO | `MAX_LOAD_ID` selector chose a load |
| `CALENDAR_NO_DAYS_LEFT` | line gap BLOCKS_ALL_PLANS | no eligible shift ends after the cut |
| `CALENDAR_ENDS_BEFORE_DUE` | line gap INFO | last eligible shift (OT included) ends at or before the due |
| `HORIZON_UNKNOWN` | RUN gap BLOCKS_ALL_PLANS | no admitted calendar on any line |
| `SOURCE_TIMEZONE_POLICY_MISSING` | dataset gap BLOCKS_ALL_PLANS | no zone for `cday_op_plan` or `cs_windows` |
| `CS_WINDOW_GAP`, `CS_STATION_UNPARSEABLE`, `CS_LOAD_CONFLICT`, `CS_ROW_CONFLICT`, `CS_EARLIEST_MISSING`, `CS_ANCHOR_UNRESOLVED`, `CS_CONVERSION_POLICY_MISSING`, `CS_SOURCE_TIMEZONE_MISSING` | job BLOCKED (when `cs.required_for_scheduling`) | §5 R10.15 |
| `CS_DATE_SEMANTICS_UNCONFIRMED` | job executable-only (live) | OD-05 open |
| `CS_GENERATION_MISMATCH` | run REJECTED (stage 06) | row load ≠ receipt `active_load_ids` |
| `DUE_UNKNOWN` (+ first cause: `CS_WINDOW_GAP`, `CS_LOAD_CONFLICT`, `CS_ROW_CONFLICT`, `CS_CONVERSION_POLICY_MISSING`, `CS_SOURCE_TIMEZONE_MISSING`, `CS_ANCHOR_UNRESOLVED`, `CS_UNLOAD_MISSING`) | aircraft cost unknown (stage 14) | no unambiguous resolved CS744 unload date (R10.22) |
| Engine decisions | `WORKDAY`, `S3_EXCEPTION` (allow); `NONWORKING_DAY`, `S3_NONWORKING` (deny); `CALENDAR_DATE_UNKNOWN`, `S3_NEXT_DAY_UNKNOWN`, `CALENDAR_MISSING`, `CALENDAR_CONFLICT` (unknown) | `CalendarService.eligible` |
| Validator | V3 `CALENDAR_NOT_ADMITTED`, `OUTSIDE_CALENDAR_BOUNDS`, `S3_NONWORKING`; V4 `BEFORE_JOB_EARLIEST`, `BEFORE_CS_EARLIEST`, `AFTER_CS_HARD_LATEST`, `NO_START_CUTOFF`, `PROTECTED_WINDOW`, `OT_NOT_AUTHORIZED`; E_CS `CS_FACT_MISSING`, `CS_FACT_NOT_ADMITTED`, `CS_FACT_FOREIGN_RUN`, `CS_RAW_ROW_MISSING`, `CS_RAW_FIELD_MISMATCH` | stage 18 re-derives from the snapshot |
| Dispatch | `CALENDAR_CHANGED`, `CS_NOT_ADMITTED`, `SHIFT_UNKNOWN` | stage 19 |

## 9. Tests to write

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_line_calendar_wins_over_weekday` | Saturday WORKING allowed; Monday holiday denied | A19 |
| `test_hole_and_out_of_bounds_block_never_fallback` | removed date and a date after the last bound → `CALENDAR_DATE_UNKNOWN`; no weekday fallback; bounds unchanged | A19 |
| `test_generation_conflict_and_selector` | two active loads → CONFLICT + jobs blocked; selector MAX_LOAD_ID → admitted + `GENERATION_SELECTED_BY_POLICY` | A19 |
| `test_s3_exception_matrix` | the six cases of §6.5 | A20 |
| `test_working_day_s3_allowed_when_next_day_nonworking` | S3 on WORKING Saturday, Sunday NONWORKING → allowed | A21 |
| `test_shift_vectors_normal_day` | 2026-10-26 S1/S2/S3 → walls, open, caps, cutoffs of §6.4 | A21 |
| `test_dst_fall_back_and_spring_forward` | 2026-10-31 S3 wall 480 cap 340 cutoff 04:15 EST; 2026-03-07 S3 wall 360 open 300 cap 300, BREAK gone | A21 |
| `test_cutoff_equality_allowed_plus_one_rejected` | S1 starts at 13:44, 13:45 valid; 13:46 invalid; OT 60 does not move the cutoff; a start inside BREAK invalid | A22 |
| `test_advance_respects_breaks_and_ot` | 120 minutes from 08:20 EDT on S1 → crosses BREAK, ends 10:40; 40 minutes from 14:00 with ot_allowed 0 → None; with 30 → OT segment | A22, A35 (shared) |
| `test_cs_three_dates_distinct` | job at a station with past gate (day 0) and 744 due later → earliest from CS_OP_LOAD, gate kept, due from 744 only | A23 |
| `test_cs_conflicts_and_signed_offsets` | two active loads → `CS_LOAD_CONFLICT` (no MAX); disagreeing duplicates → `CS_ROW_CONFLICT`; negative offsets preserved byte-for-byte in the fact and projection | A24 |
| `test_cs_missing_policy_blocks` | `cs.date_mode` unknown → `CS_CONVERSION_POLICY_MISSING` on every needed pair | A24 |
| `test_cs_live_open_decision_executable_only` | live mode, `cs.date_mode` authority open_decision → every job executable-only `CS_DATE_SEMANTICS_UNCONFIRMED`; forecast unaffected | A24 |
| `test_due_instant_vectors` | the three due vectors of §6.6, incl. both DST transitions | A74 |
| `test_due_unknown_paths` | no 744 row; 744 two loads; disagreeing 744 duplicates; null unload → `DUE_UNKNOWN` with the first cause; **744 null CS_OP_LOAD → station-744 jobs blocked `CS_EARLIEST_MISSING` but the due stays KNOWN** | A74 |
| `test_calendar_coverage_gaps` | calendar ends the day before the due → `CALENDAR_ENDS_BEFORE_DUE`; calendar ends before the cut → `CALENDAR_NO_DAYS_LEFT`; no day added | A88 |
| `test_cs_dates_use_site_zone` | dataset zone map `{"*":"UTC"}` → earliest 2026-10-26T04:00Z (site midnight), not 00:00Z | A225 |
| `test_snapshot_projection_matches_payload` | projection rows (calendar days incl. HOLE rows, shifts, CS facts) re-derived from the payload produce the manifest hash | A226 |
| `test_shift_id_and_label` | S3 starting 2026-10-26 23:00 → id `DEMO:2026-10-26:S3`; `shift_containing(02:00 local 10-27)` returns it | A227 |
| `test_one_calendar_authority` | static check: no module outside `focus/calendar.py` builds shift windows, cutoffs or eligibility (grep for `timedelta(minutes=` patterns in engine/validation fails the test) | A228 |

Proposed new acceptance cases:
- **A225 · 10** — DATE-typed source columns (calendar dates, CS load/unload dates) become instants in the site zone; a UTC
  dataset zone map never moves a station floor to the previous evening.
- **A226 · 10** — Calendar, shift and CS projection rows rebuild exactly from the snapshot payload and hash to the manifest.
- **A227 · 10** — Shift ids and labels use the local start date; S3 instants after midnight belong to the previous date's S3.
- **A228 · 10** — Exactly one module builds shift geometry and calendar eligibility; every other module consumes it.

## 10. Lessons from the first build

1. **Date-only CS and ECD values were converted in the dataset's timestamp zone**, so with the live `{"*": "UTC"}` map a
   station's earliest start fell at 20:00 the previous evening while the due used New York midnight (DC-03). R10.20
   fixes it: local site days stay local site days.
2. **The due depended on more than `CS_OP_UNLOAD`.** The first build computed the due only on a fully ADMITTED 744
   fact, so a 744 row with a null `CS_OP_LOAD` erased the due (and every late cost of that aircraft) although the docs
   said only a null unload did (DC-10). R10.22 resolves it: the due needs only an unambiguous, resolved unload date;
   ambiguity (two loads, disagreeing duplicates) still makes it unknown. The tests pin every path.
3. **The due grace and the recognition grace shared one policy key.** Separate keys now (`due.grace_days`,
   `gate.proxy_grace_days`).
4. **A calendar that ends at the due date hides lateness** (D-30). The coverage gaps exist because a plan published with
   every late aircraft "unknown" looked normal.
5. **A leading zero in a station (`0744`) found the window but failed validation on every plan** (validator looked raw rows
   up by the integer printed as text). Keep `StationText` as the join key everywhere and compare raw rows by the same key.
6. **The live calendar had 5,079 WORKING / 2,409 WEEKEND / 1,305 NONWORKING active rows and needed generation selection per
   line**; never collapse loads with MAX.
7. **DST must change real elapsed time, never manufacture an extra hour.** The cap rule `min(nominal, open)` is what makes
   both transitions safe.

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_calendar.py tests/unit/test_shifts.py tests/unit/test_cs_windows.py tests/integration/test_calendar_coverage.py
python -m pytest -q -m sqlserver tests/integration/test_work_projections.py     # projection rows on SQL Server 2022
python -m focus.cli acquire --mode fixture --scenario manufacturing_demo        # gaps listed; due 2026-10-31T04:00Z per fixture line
```

Expected: all green; the fixture snapshot shows six ADMITTED calendars (LOAD_ID 7001), CS744 facts ADMITTED with earliest
2026-10-26T04:00Z, gate 2026-10-28, due proxy 2026-10-30 and due 2026-10-31T04:00Z; the holiday/hole variants produce the
§6.5 decisions; `evidence/10/REPORT.md` records commands, the shift-vector table, the due vectors, case results A19–A24,
A74, A88, A225–A228 (expected vs observed) and the live gaps (OD-04 breaks/OT authority, OD-05 CS date semantics). Update
`STATUS.json` stage 10 to `fixture_verified` only when all of that holds.

## 12. Do not

- Do not compute shift windows, cutoffs, OT windows or eligibility anywhere but `focus/calendar.py`.
- Do not fall back to weekdays, extend a calendar, or fill a hole.
- Do not take MAX(LOAD_ID) or widen a CS window across stations or loads; do not fill a CS gap from the line calendar.
- Do not treat the station gate as a deadline, or the CS744 unload itself as the due (the due is unload + 2 days, end of
  local day).
- Do not let overtime move the no-start cutoff, or schedule travel or work inside a protected window.
- Do not build UTC instants by adding minutes to a local midnight across a DST boundary; convert each local endpoint.
- Do not convert DATE-typed site days in a UTC timestamp zone.

## 13. Hand-off to the next stage

Stages 11–13 and 15 consume: `CalendarService` (`eligible`, `line_shifts`, `bounds`), `Shift` objects with
`regular_windows`, `protected_windows`, `ot_windows`, `cutoff_instant`, `next_open`, `valid_start`, `advance`; per job the
floor `max(cutoff, FIRST_AVAILABLE, CS earliest)` and the CS hard latest when policy declares one; per line the due instant
(or `DUE_UNKNOWN` reason) for stage 14; and the coverage gaps for the objective status (stage 20). The validator (stage 18)
re-derives calendars, shifts and CS facts from the same snapshot using these functions as pure rule authorities and checks
every placement independently.
