"""Export synthetic worker keys for the stage 08 comparison. Test roles only."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.codec import canonical_bytes, strict_loads
from focus.data.fixture_store import FixtureStore
from focus.data.qualifications import census_code
from tests.support.eligibility import build_projection, eligible_people


def report(store):
    case = build_projection(store)
    snapshot = case.snapshot
    facts = snapshot.sections["qualifications"]
    people = snapshot.sections["workforce"].people
    roles = {phase.job: phase.role_demands[0] for phase in snapshot.sections["phases"]}
    requirements = {}
    for key, job in snapshot.census.jobs.items():
        req = facts.requirements[job.job_id]
        role = roles.get(job.job_id)
        name = f"{key.line}/{key.native_id}"
        requirements[name] = {
            "team": job.team,
            "state": census_code(req.state),
            "text": req.text,
            "crew": role.count if role else None,
            "stub": name in case.stub_crews,
            "disposition": next(
                r["Disposition"] for r in case.rows["focus.SnapshotJob"] if r["JobId"] == job.job_id
            ),
        }
    holdings = []
    for h in facts.holdings:
        holdings.append(
            {
                "person": people[h.person].bems_id,
                "cert": h.cert,
                "status": h.status,
                "validity": h.validity,
                "valid_from": h.valid_from,
                "valid_to": h.valid_to,
                "revoked_at": h.revoked_at,
                "revoked_windows": h.revoked_windows,
            }
        )
    rows = eligible_people(case)
    assert len(rows) == 171 and len(requirements) == 19
    assert len(holdings) == 55 and sum(1 for h in holdings if h["revoked_at"]) == 1
    assert sum(r["stub"] for r in requirements.values()) == 7
    assert next(
        r for r in rows if r["day"] == "2026-10-26" and r["shift"] == 1 and r["job"].endswith("ROOT5")
    )["executable"] == ["DEMO-A1-05", "DEMO-A1-06", "DEMO-A1-07"]
    return {
        "scope": "Synthetic calendar and test roles, no assignments or official plan.",
        "requirements": requirements,
        "rows": rows,
        "holdings": sorted(holdings, key=lambda h: (h["person"], h["cert"])),
        "projection_counts": {table.table: table.rows for table in case.manifest.tables},
    }


if __name__ == "__main__":
    with TemporaryDirectory() as root:
        sample = report(FixtureStore(Path(root) / "demo"))
        print(json.dumps(strict_loads(canonical_bytes(sample)), indent=2, ensure_ascii=False))
