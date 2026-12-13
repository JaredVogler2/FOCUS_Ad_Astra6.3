"""Inspect a sealed fixture without recalculating from current feed or policy files."""

import re
from datetime import date, datetime

from focus.codec import canonical_bytes, decode_canonical, strict_loads
from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import load_settings
from focus.contracts.runs import RequirementBundle
from focus.data.dense_snapshot import document as snapshot_document
from focus.data.fixture_access import fixture_store, in_scope
from focus.data.projections import ProjectionManifest
from focus.data.qualifications import (
    Holding,
    JobRequirement,
    bundle_id,
    inspector_groups,
    synthetic_holdings,
)
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.eligibility import Eligibility, HoldingIndex, qualification_sha
from focus.ids import require_id
from focus.simulation.pools import VirtualSupport
from focus.timebase import ceil_minute, to_minute


def _minute(raw: str, *, end=False) -> int:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})", raw):
        raise InvalidArguments()
    try:
        instant = datetime.fromisoformat(raw)
        return ceil_minute(instant) if end else to_minute(instant)
    except (OverflowError, ValueError):
        raise InvalidArguments() from None


def _parse(argv):
    if not argv or argv[0] not in {"person", "job", "explain"}:
        raise InvalidArguments()
    command = argv[0]
    parser = _Parser("eligibility")
    parser.add_argument("--snapshot", required=True)
    parser.add_argument("--json", action="store_true")
    if command != "job":
        parser.add_argument("--person", required=True)
    if command != "person":
        parser.add_argument("--job", required=True)
    if command == "explain":
        parser.add_argument("--start", required=True)
        parser.add_argument("--end", required=True)
        parser.add_argument("--phase")
    if command == "job":
        parser.add_argument("--date")
        parser.add_argument("--shift", type=int, choices=(1, 2, 3))
        parser.add_argument("--purpose", choices=("EXECUTABLE", "FORECAST"), default="EXECUTABLE")
        parser.add_argument("--compare-sql", action="store_true")
    args = parser.parse_args(argv[1:])
    try:
        require_id(args.snapshot, "SNP")
        if command == "job" and args.date:
            day = date.fromisoformat(args.date)
            if day.isoformat() != args.date:
                raise InvalidArguments()
            args.date = day
        if command != "person":
            line, _, native = args.job.partition("/")
            if not re.fullmatch(r"[1-9][0-9]{0,9}", line) or not native:
                raise InvalidArguments()
            args.job = (int(line), native)
        if command == "explain":
            start, end = _minute(args.start), _minute(args.end, end=True)
            if datetime.fromisoformat(args.start) >= datetime.fromisoformat(args.end):
                raise InvalidArguments()
            args.start, args.end = start, end
            if args.phase is not None and not re.fullmatch(
                r"(WORK|IP_QA|FINAL_QA|OTHER_BUYOFF|RELEASE):(0|[1-9][0-9]*)", args.phase
            ):
                raise InvalidArguments()
    except (ValueError, OverflowError):
        raise InvalidArguments() from None
    return command, args


def _projection_ready(store, snapshot):
    manifest = strict_loads(Sources(store).read_evidence(snapshot.source_run_id).manifest)
    if "projection_manifest" not in manifest:
        return False
    recorded = decode_canonical(canonical_bytes(manifest["projection_manifest"]), ProjectionManifest)
    if recorded.sha256 != snapshot.projection_manifest_sha:
        raise SqlError("PROJECTION_READBACK_MISMATCH")
    available = {item.table for item in recorded.tables}
    ready = {"focus.SnapshotQualification", "focus.SnapshotRoleDemand"} <= available
    if ready:
        Snapshots(store).verify(snapshot.id, recorded)
    return ready


def _explain(args, snapshot, person, job, holdings, sections):
    facts = sections["qualifications"]
    req = decode_canonical(canonical_bytes(facts["requirements"][job]), JobRequirement)
    bundle, identity = req.bundle, req.bundle_id
    if args.phase:
        matches = [
            p
            for p in sections.get("quality", sections).get("phases", ())
            if p["job"] == job and f"{p['kind']}:{p['ordinal']}" == args.phase
        ]
        if len(matches) != 1:
            return {"status": "invalid", "code": "PHASE_NOT_FOUND"}
        roles = matches[0]["role_demands"]
        if len(roles) != 1:
            return {"status": "invalid", "code": "PHASE_ROLE_UNRESOLVED"}
        role = roles[0]
        if req.bundle is not None:
            bundle = decode_canonical(canonical_bytes(role["bundle"]), RequirementBundle | None)
            if bundle is None:
                identity = None
            elif role["role"] == "INSPECTOR":
                identity = bundle_id("QA_POLICY", inspector_groups(bundle))
            elif bundle.groups != req.bundle.groups:
                return {"status": "invalid", "code": "PHASE_BUNDLE_MISMATCH"}

    authority = Eligibility(snapshot.id, snapshot.policy_id[4:], HoldingIndex(holdings), {job: req}, {})
    start, end = args.start, args.end
    decision = authority.check_bundle(person, bundle, start, end)
    groups = authority.explain(person, bundle, start, end)
    covering = tuple(g.holding for g in groups if g.holding is not None)
    proof = (
        qualification_sha(person, identity, start, end, covering, decision.code) if identity else None
    )
    return {
        "status": "ok" if decision.status == "allowed" else "blocked",
        "snapshot_id": snapshot.id,
        "person": person,
        "job_id": job,
        "decision": decision.status,
        "code": decision.code,
        "reason": decision.reason,
        "start": start,
        "end": end,
        "bundle_id": identity,
        "groups": groups,
        "holding_ids": covering,
        "qualification_sha": proof,
    }


def _inspect(command, args, store, snapshot):
    sections = snapshot_document(
        snapshot.payload.raw,
        keep={
            ("sections", "workforce"),
            ("sections", "qualifications"),
            ("sections", "pools", "support"),
        },
    )["sections"]
    if "qualifications" not in sections or "workforce" not in sections:
        return {"status": "unavailable", "code": "QUALIFICATIONS_DEFERRED"}
    facts = sections["qualifications"]
    if command != "person":
        jobs = [job for job, r in facts["requirements"].items() if (r["line"], r["soi"]) == args.job]
        if len(jobs) != 1:
            return {"status": "invalid", "code": "JOB_NOT_FOUND"}
        job = jobs[0]
    if command == "job":
        if not _projection_ready(store, snapshot):
            return {"status": "unavailable", "code": "ELIGIBILITY_DEFERRED"}
        from focus.data.eligibility_query import job_shifts

        result = job_shifts(
            store, snapshot.id, job, args.date, args.shift, args.purpose, args.compare_sql
        )
        return {**result, "snapshot_id": snapshot.id, "job_id": job, "purpose": args.purpose}
    people = [pid for _, native, pid in sections["workforce"]["by_native"] if native == args.person]
    support = None
    if "pools" in sections:
        virtual = sections["pools"]["support"]
        synthetic = [p["id"] for p in virtual["people"] if p["bems_id"] == args.person]
        if synthetic:
            support = decode_canonical(canonical_bytes(virtual), VirtualSupport)
            people.extend(synthetic)
    if len(people) != 1:
        return {"status": "invalid", "code": "PERSON_NOT_FOUND" if not people else "PERSON_AMBIGUOUS"}
    person = people[0]
    observed = [row for row in facts["holdings"] if row["person"] == person]
    if support:
        simulated = synthetic_holdings(support, snapshot.source_run_id, facts["date_timezone"])
        observed = strict_loads(canonical_bytes([h for h in simulated if h.person == person]))
    if command == "explain":
        holdings = decode_canonical(canonical_bytes(observed), tuple[Holding, ...])
        detail = _explain(args, snapshot, person, job, holdings, sections)
        return {**detail, "forecast_only": bool(support), "check": "CERTIFICATES_ONLY"}
    slots = None
    if _projection_ready(store, snapshot):
        from focus.data.eligibility_query import person_slots

        slots = person_slots(store, snapshot.id, person)
    keys = (
        "id",
        "cert",
        "status",
        "validity",
        "valid_from",
        "valid_to",
        "revoked_at",
        "revoked_windows",
        "start_problem",
        "expiry_problem",
    )
    return {
        "status": "ok",
        "person": person,
        "snapshot_id": snapshot.id,
        "holdings": [{k: row[k] for k in keys} for row in observed],
        "forecast_only": bool(support),
        "slots": slots,
        "slots_deferred": slots is None,
    }


@_guard
def eligibility(argv):
    command, args = _parse(argv)
    cfg = load_settings()
    missing = {"status": "unavailable", "code": "ELIGIBILITY_UNAVAILABLE"}
    if cfg.role not in {"source", "evaluator"}:
        return missing
    try:
        store = fixture_store(cfg)
        if store is None or not in_scope(store, cfg.scope_key, args.snapshot, snapshot=True):
            return missing
        snapshot = Snapshots(store).get(args.snapshot)
        if snapshot is None or snapshot.scope != cfg.scope_key:
            return missing
        return _inspect(command, args, store, snapshot)
    except SqlError as exc:
        return {
            "status": "invalid" if exc.code == "PROJECTION_READBACK_MISMATCH" else "unavailable",
            "code": exc.code,
        }
