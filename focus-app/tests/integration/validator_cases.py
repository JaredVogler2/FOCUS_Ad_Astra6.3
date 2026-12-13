"""Reproducible demo cut and independently re-sealed invalid scheduling decisions."""

from dataclasses import dataclass, fields, replace
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from focus import plan_wire
from focus.calendar import build_shift
from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import load_settings
from focus.contracts.planning import CandidatePlan
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.registry import REGISTRY
from focus.data.runtime_store import RuntimeRepositories
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.eligibility import qualification_sha
from focus.ids import digest_id
from focus.policy import load_policy_set
from focus.runtime import build_services
from focus.timebase import from_minute, next_local_midnight, to_minute
from focus.validation.input import ValidationInput


@dataclass(frozen=True, slots=True)
class Mutation:
    name: str
    plan: CandidatePlan
    expected: tuple[tuple[str, str], ...]


def change(plan, **fields_changed):
    payload = {
        f.name: getattr(plan, f.name) for f in fields(plan) if f.name not in plan.__hash_exclude__
    }
    payload.update(fields_changed)
    sha = (
        plan_wire.payload_hash(payload)
        if plan_wire.is_dense(payload["receipt"])
        else content_sha256(payload)
    )
    return CandidatePlan(id="CND-" + sha, sha=sha, **payload)


def _input_variant(dataset, rows):
    if dataset in ("person_team_map", "shift_roster", "mechanic_certs"):
        key = "PERSON_KEY" if dataset == "shift_roster" else "BEMS_ID"
        seed = next(r for r in rows if r[key] == "DEMO-A1-01")
        for i in (9, 10):
            row = {**seed, key: f"DEMO-A1-{i:02d}"}
            if dataset == "shift_roster":
                row["EVIDENCE_REF"] = row[key]
            rows.append(row)
    elif dataset == "carry_in":
        rows.append(
            {
                "PERSON_KEY": "DEMO-A1-10",
                "KIND": "OTHER",
                "LINE_NUMBER": 1301,
                "SOI": None,
                "START_UTC": "2026-10-26T09:35:00Z",
                "END_UTC": "2026-10-26T10:25:00Z",
                "EVIDENCE_REF": "DEMO-CARRY",
                "CARRY_IN_KEY": "DEMO-CARRY",
            }
        )
    elif dataset == "ot_authorizations":
        rows.append(
            {
                "TEAM": "PROD-A",
                "SHIFT_NUMBER": 1,
                "DATE_FROM": "2026-10-26",
                "DATE_TO": "2026-10-26",
                "MINUTES": 60,
                "AUTHORITY": "DEMO",
                "EVIDENCE_REF": "OT-60",
            }
        )
    elif dataset == "buyoff_plan":
        # B2 must await both post-production branches on B1.
        job = next(r for r in rows if r["SHOP_ORDER_IDENTIFIER"] == "DEMO-1302-B1")
        job.update(FINAL_QUALITY_INSP=1, ODAUNITMEMBER_INSP=1)


def prepare(root: Path, *, key="validator", fresh=False):
    """Adapt the source before acquisition so CLI replay observes the same immutable cut."""
    cfg = load_settings({"FOCUS_RUNTIME_DIR": str(root.resolve()), "FOCUS_ROLE": "app"})
    store = FixtureStore(root / cfg.scenario_id)
    sources = Sources(store, clock=FIXTURE_CLOCK)
    policies = load_policy_set(cfg)
    req = AcquireRequest("fixture", cfg.scope_key, FIXTURE_CLOCK.now() - timedelta(minutes=20), key)
    with TemporaryDirectory() as tmp:
        relative = Path("fixtures/inputs") / req.scenario
        target = Path(tmp) / relative
        target.mkdir(parents=True)
        for file in sorted((cfg.app_root / relative).glob("*.json")):
            doc = strict_loads(file.read_bytes())
            _input_variant(file.stem, doc["rows"])
            if fresh and REGISTRY[file.stem].feed_kind in ("EVENT", "SNAPSHOT"):
                # For the dedicated CLI trial the synthetic producers certify coverage.
                # The default case deliberately lacks some source watermarks.
                doc["receipt"]["covered_through_utc"] = req.cutoff_utc.isoformat().replace(
                    "+00:00", "Z"
                )
            if doc["rows"]:
                doc["receipt"]["certified_empty"] = False
            (target / file.name).write_bytes(canonical_bytes(doc))
        deps = Dependencies(replace(cfg, app_root=Path(tmp)), policies, sources, Snapshots(store))
        result = acquire_admit(req, deps)
    assert result.outcome == "PROMOTED", result
    snap = rebuild_from_run(
        result.run_id, sources, deps.policy, req.code_ref, settings=cfg, policy_set=policies
    )
    assert snap.id == result.snapshot_id and snap.payload.raw == deps.snapshots.get(snap.id).payload.raw
    return build_services(cfg, repositories=RuntimeRepositories(store), clock=FIXTURE_CLOCK), snap


def _segments(plan, name, kind="WORK"):
    rows = tuple(
        sorted(
            (a for a in plan.assignments if a.phase.job.native_id == name and a.phase.kind == kind),
            key=lambda a: a.start,
        )
    )
    assert rows, (name, kind)
    return rows


def _edit(plan, row, **edits):
    return change(
        plan, assignments=tuple(replace(a, **edits) if a == row else a for a in plan.assignments)
    )


def _crew(plan, row, **edits):
    return _edit(plan, row, crew=(replace(row.crew[0], **edits), *row.crew[1:]))


def _move(plan, row, start, **edits):
    return _edit(plan, row, start=start, end=start + (row.end - row.start), **edits)


def _one(name, plan, *codes):
    return Mutation(name, plan, tuple((name.split("-")[0], code) for code in codes))


def _work_and_order(inp, plan):
    (first,) = _segments(plan, "DEMO-1301-A1")
    (prior,) = _segments(plan, "DEMO-1304-PRE4")
    (remaining,) = _segments(plan, "DEMO-1304-ROOT4")
    yield _one(
        "V1-work", _edit(plan, first, end=first.end - timedelta(minutes=1)), "WORK_NOT_CONSERVED"
    )

    facts = inp.snapshot.sections["durations"]
    progress = facts.progress[1304, "DEMO-1304-ROOT4"]
    full = progress.performed_elapsed_minutes + progress.remaining_elapsed_minutes
    assert full == facts.flow[1304, "DEMO-1304-ROOT4"].critical_flow_minutes
    restarted = _edit(plan, remaining, end=remaining.start + timedelta(minutes=full))
    yield _one("V1-restart-fiction", restarted, "WORK_NOT_CONSERVED")

    phantom = replace(first.phase, ordinal=999)
    ident = digest_id("ASG", (inp.snapshot.id, phantom.id, first.segment))
    yield _one("V1-unknown-phase", _edit(plan, first, id=ident, phase=phantom), "UNKNOWN_PHASE")
    wrong_line = replace(first.phase, job=replace(first.phase.job, line=1302))
    yield _one("V1-identity", _edit(plan, first, phase=wrong_line), "IDENTITY_MISMATCH")

    (rework,) = _segments(plan, "DEMO-1303-NC3")
    estimate = facts.estimates[rework.phase.job.id]
    flow = facts.flow[1303, "DEMO-1303-NC3"]
    bogus = flow.total_labor_minutes // flow.total_mechanics
    assert estimate.statistic == "P75" and estimate.elapsed_minutes != bogus
    forged = _edit(plan, rework, end=rework.start + timedelta(minutes=bogus), duration_estimate_id=None)
    yield _one("V1-estimate", forged, "ESTIMATE_MISMATCH", "WORK_NOT_CONSERVED")

    early = _move(plan, remaining, prior.end - timedelta(minutes=1))
    yield _one("V2-in-progress-before-predecessor", early, "PRECEDENCE_VIOLATION")
    omitted = change(plan, assignments=tuple(a for a in plan.assignments if a != prior))
    yield _one("V2-omitted-predecessor", omitted, "PREDECESSOR_UNRESOLVED")

    # One branch has completed, the parallel one still has a minute left.
    ends = sorted(
        _segments(plan, "DEMO-1302-B1", kind)[-1].end for kind in ("FINAL_QA", "OTHER_BUYOFF")
    )
    successor = _segments(plan, "DEMO-1302-B2")[0]
    early_start = ends[1] - timedelta(minutes=1)
    assert ends[0] <= early_start < ends[1] <= successor.start
    yield _one("V2-and-release", _move(plan, successor, early_start), "PRECEDENCE_VIOLATION")


def _calendar_cases(inp, plan):
    (first,) = _segments(plan, "DEMO-1301-A1")
    policy = inp.snapshot.sections["calendars"].shift_policy
    last = inp.snapshot.sections["calendars"].calendars[1301].max_date
    for key, day, number, code in (
        ("V3-weekend", date(2026, 10, 31), 1, "NONWORKING_DAY"),
        ("V3-s3-rule", date(2026, 10, 31), 3, "S3_NONWORKING"),
        ("V3-bounds", last + timedelta(days=1), 1, "OUTSIDE_CALENDAR_BOUNDS"),
    ):
        shift = build_shift(day, number, policy, inp.snapshot.site)
        bad = _move(plan, first, from_minute(shift.regular_windows[0][0]), shift_id=shift.id)
        yield _one(key, bad, code)

    shift = inp.shifts[first.shift_id]
    crosses = _move(plan, first, from_minute(shift.regular_windows[0][1] - 1))
    yield _one("V4-break", crosses, "SEGMENT_OUTSIDE_SHIFT_WINDOWS")
    late = _move(plan, first, from_minute(shift.cutoff_instant + 1))
    yield _one("V4-no-start", late, "NO_START_CUTOFF")
    early = _move(plan, first, from_minute(inp.cutoff - 1))
    yield _one("V4-backdate", early, "BEFORE_CUTOFF")
    work = next(d for d in plan.duties if d.assignment_id == first.id)
    false = replace(work, regular_minutes=work.regular_minutes - 1, ot_minutes=work.ot_minutes + 1)
    misreported = change(plan, duties=tuple(false if d == work else d for d in plan.duties))
    yield _one("V4-ot-misreported", misreported, "OT_MISREPORTED")


def _crew_cases(inp, plan, forecast):
    (first,) = _segments(plan, "DEMO-1301-A1")
    assert len(first.crew) == 2
    yield _one("V5-short", _edit(plan, first, crew=first.crew[:1]), "CREW_SIZE_MISMATCH")
    # Duplicate people are also forbidden at the wire boundary. Exercise the
    # validator independently, without weakening Assignment construction.
    duplicate = replace(first)
    object.__setattr__(duplicate, "crew", (first.crew[0], first.crew[0]))
    bad = change(plan, assignments=tuple(duplicate if a == first else a for a in plan.assignments))
    yield _one("V5-duplicate", bad, "CREW_DUPLICATE_PERSON")
    yield _one("V5-role", _crew(plan, first, role="INSPECTOR"), "ROLE_MISMATCH")

    (dual,) = _segments(plan, "DEMO-1301-A2")
    person = next(
        p
        for p in sorted(inp.members[dual.pool.id])
        if inp.holdings.get((p, "A")) and not inp.holdings.get((p, "B"))
    )
    forged = _crew(
        plan,
        dual,
        person=inp.snapshot.sections["workforce"].people[person].key,
        availability_id=inp.windows[person, dual.shift_id].availability_id,
        qualification_sha="0" * 64,
    )
    yield _one("V5-unqualified-forged-evidence", forged, "NOT_QUALIFIED", "CERT_EVIDENCE_FORGED")
    other = _segments(plan, "DEMO-1303-NC3")[0]
    assert first.shift_id == other.shift_id and first.pool.team != other.pool.team
    yield _one("V5-loan", _crew(plan, first, person=other.crew[0].person), "NOT_POOL_MEMBER")
    yield _one("V5-pool-key", _edit(plan, first, pool=other.pool), "POOL_KEY_MISMATCH")
    phantom = replace(first.crew[0].person, native_id="DEMO-NOT-ROSTERED")
    yield _one("V5-roster", _crew(plan, first, person=phantom), "CANDIDATE_ONLY_ROSTER")
    (virtual,) = _segments(forecast, "DEMO-1306-TST6A")
    synthetic = _crew(plan, first, person=virtual.crew[0].person)
    spoof = change(synthetic, receipt={**synthetic.receipt, "mock_data": False})
    yield _one("V5-synthetic", spoof, "SYNTHETIC_IN_EXECUTABLE")
    qa = _segments(plan, "DEMO-1302-B1", "FINAL_QA")[0]
    yield _one("V5-qa-pool", _edit(plan, qa, crew=first.crew[:1]), "NOT_POOL_MEMBER", "ROLE_MISMATCH")


def _activate_ninth(inp, plan, row):
    """Make an otherwise feasible one-seat swap, keeping duties and evidence consistent."""
    pool = row.pool.id
    used = {seat.person.id for a in plan.assignments if a.pool.id == pool for seat in a.crew}
    members = inp.members[pool]
    assert len(used) == len(members) * 85 // 100 == 8 and len(members) == 10
    old = row.crew[0]
    assert any(
        a.id != row.id and a.pool.id == pool and any(s.person == old.person for s in a.crew)
        for a in plan.assignments
    )
    req = inp.snapshot.sections["qualifications"].requirements[row.phase.job.id]
    assert req.bundle.groups == (("A",), ("B",))
    person = next(p for p in sorted(members - used) if inp.holdings.get((p, "B")))
    key = inp.snapshot.sections["workforce"].people[person].key
    held = [inp.holdings[person, code][0].id for code in ("A", "B")]
    sha = qualification_sha(
        person, req.bundle_id, to_minute(row.start), to_minute(row.end), held, "CERT_BUNDLE_HELD"
    )
    swapped = _crew(
        plan,
        row,
        person=key,
        availability_id=inp.windows[person, row.shift_id].availability_id,
        qualification_sha=sha,
    )
    duties = tuple(
        replace(duty, person=key)
        if duty.assignment_id == row.id and duty.person == old.person
        else duty
        for duty in plan.duties
        # The previous crew member stays on 1302. The replacement begins
        # their first work of this shift on 1301, without that transfer.
        if not (
            duty.person == old.person
            and duty.kind == "TRAVEL"
            and duty.shift_id == row.shift_id
            and duty.end == row.start
        )
    )
    return change(swapped, duties=duties, receipt={**plan.receipt, "cap": 10})


def _duty_cases(inp, plan):
    (first,) = _segments(plan, "DEMO-1301-A1")
    (peer,) = _segments(plan, "DEMO-1302-B1")
    assert peer.start < first.end and first.start < peer.end
    overlap = _crew(plan, peer, person=first.crew[0].person)
    yield _one("V6-overlap", overlap, "PERSON_OVERLAP")
    (carry,) = inp.snapshot.sections["workforce"].locked_duty
    assert carry.start < inp.snapshot.cutoff < first.start < carry.end
    key = inp.snapshot.sections["workforce"].people[carry.person].key
    assert any(d.kind == "CARRY_IN" and d.shift_id != first.shift_id for d in plan.duties)
    conflict = _crew(plan, first, person=key)
    yield _one("V6-carry-in", conflict, "PERSON_OVERLAP")

    (last,) = _segments(plan, "DEMO-1301-A2")
    prior = _segments(plan, "DEMO-1302-B2")[-1]
    assert last.shift_id == prior.shift_id and {s.person for s in last.crew} == {
        s.person for s in prior.crew
    }
    assert last.start - prior.end == timedelta(minutes=inp.rules.changed)
    yield _one("V7-transfer", _move(plan, last, prior.end), "TRANSFER_MISSING")

    # A protected break consumes no active minutes. Preserve each gap and step
    # exactly one minute beyond the 430 regular + 60 authorized OT minutes.
    (single,) = _segments(plan, "DEMO-1301-FGI")
    member = inp.windows[single.crew[0].person.id, single.shift_id]
    assert (member.regular_cap, member.ot_cap) == (430, 60)
    windows = (*member.regular_windows, (member.ot_window[0], member.ot_window[1] + 1))
    assert sum(end - start for start, end in windows) == 491
    extra = tuple(
        replace(
            single,
            segment=i,
            id=digest_id("ASG", (inp.snapshot.id, single.phase.id, i)),
            start=from_minute(start),
            end=from_minute(end),
        )
        for i, (start, end) in enumerate(windows, 1)
    )
    assignments = tuple(a for a in plan.assignments if a.id != single.id)
    yield _one("V7-cap", change(plan, assignments=assignments + extra), "OUTSIDE_ADMITTED_WINDOW")
    yield _one("V8-cap", _activate_ninth(inp, plan, last), "ACTIVATION_CAP")


def _parts_and_inventory(inp, plan, forecast):
    conditional = _segments(forecast, "DEMO-1305-CHILD5")
    assert all("DATE_ONLY_ECD_FLOOR" in a.conditional_reasons for a in conditional)
    unsupported = tuple(replace(a, purpose="EXECUTABLE", conditional_reasons=()) for a in conditional)
    claimed = change(plan, assignments=plan.assignments + unsupported)
    yield _one("V9-part-executable", claimed, "PART_NOT_RECEIVED")
    # The entire date-only ECD remains unavailable until next local midnight.
    floor = next(
        r
        for r in inp.snapshot.sections["parts"].shortages
        if r.used_on_job == conditional[0].phase.job.id
    )
    assert floor.ecd == date(2026, 10, 27) and not floor.eta_at and not floor.received_at
    midnight = next_local_midnight(floor.ecd, inp.snapshot.sections["calendars"].timezone)
    slot = midnight - timedelta(minutes=1)
    assert slot < conditional[0].start
    elapsed = sum((a.end - a.start for a in conditional), timedelta(0))
    early = replace(conditional[0], start=slot, end=slot + elapsed, conditional_reasons=())
    unlabeled = change(
        forecast, assignments=tuple(a for a in forecast.assignments if a not in conditional) + (early,)
    )
    yield _one("V9-forecast-floor", unlabeled, "BEFORE_PART_FLOOR", "PART_CONDITIONAL_UNLABELLED")

    blocked = next(
        row
        for row in plan.dispositions
        if row["disposition"] == "BLOCKED" and inp.snapshot.dispositions[row["job"]] == "BLOCKED"
    )
    missing = change(plan, dispositions=tuple(r for r in plan.dispositions if r != blocked))
    yield Mutation("E-inventory-missing", missing, (("E_INVENTORY", "INVENTORY_MISSING"),))
    scheduled = change(
        plan,
        dispositions=tuple(
            {**row, "disposition": "SCHEDULED"} if row == blocked else row for row in plan.dispositions
        ),
    )
    yield Mutation("E-inventory-blocked", scheduled, (("E_INVENTORY", "SCHEDULED_NOT_ADMITTED"),))


def cases(snapshot, executable, forecast):
    """One deliberate planning fault per freshly sealed candidate, shared by all entry points."""
    assert executable.purpose == "EXECUTABLE" and forecast.purpose == "FORECAST"
    assert executable.snapshot_id == forecast.snapshot_id == snapshot.id
    inp = ValidationInput.build(snapshot, snapshot.policy, executable.purpose)
    yield from _work_and_order(inp, executable)
    yield from _calendar_cases(inp, executable)
    yield from _crew_cases(inp, executable, forecast)
    yield from _duty_cases(inp, executable)
    yield from _parts_and_inventory(inp, executable, forecast)
