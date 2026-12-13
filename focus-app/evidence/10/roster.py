"""Generate a synthetic pre-shift roster and calendar audit with no test crew overrides."""

from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.calendar import CalendarService, site_timezone
from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit, readback
from focus.data.fixture_store import FixtureStore
from focus.data.holdings import synthetic_holdings
from focus.data.qualifications import census_code
from focus.data.snapshot_builder import AdmissionContext, admit, build_snapshot
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sourcetime import TimezonePolicy
from focus.eligibility import Eligibility, HoldingIndex
from focus.policy import load_policy_set
from focus.timebase import from_minute


def cut(root, lead):
    cfg = load_settings({})
    store = FixtureStore(root)
    repo = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, load_policy_set(cfg), repo, Snapshots(store))
    request = AcquireRequest(
        "fixture", cfg.scope_key, FIXTURE_CLOCK.now() - timedelta(minutes=lead), f"roster-10-{lead}"
    )
    result = acquire_admit(request, deps)
    assert result.outcome == "PROMOTED"
    run = repo.read_run(result.run_id)
    zones = {d.name: d.source_timezone for d in run.datasets if d.source_timezone}
    tz = TimezonePolicy.from_settings(zones, site_timezone(deps.policy))
    ctx = AdmissionContext(
        run, readback(run, repo), deps.policy, deps.policy_set, cfg, tz, run.cutoff, run.mode
    )
    snapshot = build_snapshot(admit(ctx))
    assert snapshot.id == result.snapshot_id
    return snapshot


def summary(snapshot):
    pools = snapshot.sections["pools"].book
    workforce = snapshot.sections["workforce"]
    selected = []
    for p in pools.pool_rows:
        if p.key.shift_date != date(2026, 10, 26) or p.synthetic:
            continue
        selected.append(
            {
                "shift": p.key.shift_number,
                "team": p.team,
                "basis": p.basis,
                "excluded": [r for _, r, _ in p.excluded],
                "available": p.cap_denominator_n["EXECUTABLE"],
                "cap": p.activation_cap["EXECUTABLE"],
                "confirmed": sum(pools.member(p.id, person).admitted_presence for person in p.members),
            }
        )
    return {"cutoff": snapshot.cutoff, "attendance": len(workforce.attendance), "pools": selected}


def report(before, observed):
    snapshot = before
    cal = snapshot.sections["calendars"]
    service = CalendarService(cal.calendars, cal.shift_policy, snapshot.site)
    station = snapshot.sections["cs_facts"]
    facts = snapshot.sections["qualifications"]
    workforce = snapshot.sections["workforce"]
    pools = snapshot.sections["pools"]
    shifts = [s for s in cal.shifts if date(2026, 10, 26) <= s.start_date <= date(2026, 10, 28)]
    all_people = (*workforce.people.values(), *pools.support.people)
    names = {p.id: p.bems_id for p in all_people}
    holdings = facts.holdings + synthetic_holdings(
        pools.support, snapshot.source_run_id, facts.date_timezone
    )
    check = Eligibility(
        snapshot.id, snapshot.policy_id[4:], HoldingIndex(holdings), facts.requirements, {}
    )
    jobs = {}
    rows = []
    for key, job in snapshot.census.jobs.items():
        ident = job.job_id
        req = facts.requirements[ident]
        label = f"{key.line}/{key.native_id}"
        estimate = snapshot.sections["durations"].estimates.get(ident)
        disposition = snapshot.dispositions[ident]
        jobs[label] = {
            "team": job.team,
            "state": census_code(req.state),
            "text": req.text,
            "crew": getattr(estimate, "crew_size", None),
            "elapsed": getattr(estimate, "elapsed_minutes", None),
            "labor": getattr(estimate, "standard_person_minutes", None),
            "basis": getattr(estimate, "basis", None),
            "disposition": disposition,
            "reasons": snapshot.dispositions.reasons(ident),
            "executable_only": snapshot.dispositions.reasons(ident, "executable_only"),
        }
        for shift in shifts:
            decision = service.eligible(key.line, shift)
            entry = {
                "job": label,
                "day": shift.start_date,
                "shift": shift.number,
                "calendar": decision.code,
                "executable": [],
                "forecast": [],
            }
            rows.append(entry)
            if decision.status != "allowed" or disposition != "ADMITTED" or req.bundle is None:
                continue
            pool = pools.book.pool_for(job.team, shift)
            if not pool:
                continue
            for person in pool.members:
                if not check.bundle_intervals(person, req.bundle, (shift.start, shift.end)):
                    continue
                if person in pool.purpose_members["EXECUTABLE"] and not jobs[label]["executable_only"]:
                    entry["executable"].append(names[person])
                if person in pool.purpose_members["FORECAST"]:
                    entry["forecast"].append(names[person])
            for purpose in ("executable", "forecast"):
                entry[purpose].sort()
    assert len(rows) == 171 and len(jobs) == 19
    assert sum(job["crew"] is not None for job in jobs.values()) == 17
    return {
        "scope": "Synthetic eligibility checks from the pre-shift cut. No assignments or official plan.",
        "before": summary(before),
        "observation_test_only": summary(observed),
        "requirements": jobs,
        "rows": rows,
        "holdings": sorted(
            [
                {
                    "person": names[h.person],
                    "cert": h.cert,
                    "status": h.status,
                    "validity": h.validity,
                    "valid_from": h.valid_from,
                    "valid_to": h.valid_to,
                    "revoked_at": h.revoked_at,
                    "revoked_windows": h.revoked_windows,
                }
                for h in facts.holdings
            ],
            key=lambda h: (h["person"], h["cert"]),
        ),
        "dates": [
            {
                "line": n,
                "load": station.cs_facts[n, "744"].earliest_at,
                "unload": station.cs_facts[n, "744"].gate_date,
                "proxy": station.cs_facts[n, "744"].due_proxy,
                "due": station.due[n][0],
                "last_eligible": from_minute(cal.last_eligible[n]),
                "coverage": cal.coverage[n],
            }
            for n in sorted(cal.calendars)
        ],
    }


if __name__ == "__main__":
    with TemporaryDirectory() as root:
        before = cut(Path(root) / "before", 20)
        observed = cut(Path(root) / "observed", 0)
        print(canonical_bytes(report(before, observed)).decode())
