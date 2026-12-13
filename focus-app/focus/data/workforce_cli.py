"""Read only persisted workforce evidence. Never expose names, raw clocks or duty notes."""

from collections import Counter
from datetime import date

from focus.codec import strict_loads
from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import load_settings
from focus.data.capture_journal import read_inputs
from focus.data.fixture_access import fixture_store, in_scope
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.data.team_inference import InferenceRow, readback_sha
from focus.ids import require_id
from focus.policy import load_policy_set


def _missing():
    return {"status": "unavailable", "code": "WORKFORCE_UNAVAILABLE"}


def _inference(store, run_id, settings):
    from focus.data.pools import inference_is_stale

    repo = Sources(store)
    run = repo.read_run(run_id)
    if run.status != "COMPLETE" or run.scope != settings.scope_key:
        return _missing()
    capture = read_inputs(run, repo, {"team_inference"})["team_inference"]
    if not capture.captured:
        return {
            "status": "unavailable",
            "code": "INFERENCE_UNAVAILABLE",
            "capture_status": capture.status,
        }
    policy = load_policy_set(settings).planning
    if policy.policy_id != repo.read_evidence(run_id).policy_id:
        return {"status": "unavailable", "code": "POLICY_MISMATCH"}
    rows = tuple(InferenceRow.from_row(row) for row in capture.rows)
    observed = readback_sha(rows)
    if observed != capture.receipt.get("result_sha") or len(rows) != capture.receipt.get(
        "rows_written"
    ):
        return {"status": "invalid", "code": "DATASET_HASH_MISMATCH"}
    return {
        "status": "ok",
        "run_id": run_id,
        "rows": len(rows),
        "by_basis": dict(Counter(row.basis for row in rows)),
        "ties": sum(row.is_tie for row in rows),
        "stale": any(inference_is_stale(row, run.cutoff, policy) for row in rows),
        "result_sha": observed,
        "digest_verified": True,
    }


def _pools(snapshot_id, sections, day, team):
    pools = sections.get("pools")
    if pools is None:
        return {"status": "unavailable", "code": "POOLS_DEFERRED", "snapshot_id": snapshot_id}
    result = []
    for pool in pools["book"]["pool_rows"]:
        key = pool["key"]
        if (day and key["shift_date"] != day) or (team is not None and team != pool["team"]):
            continue
        result.append(
            {
                "date": key["shift_date"],
                "shift": key["shift_number"],
                "team": pool["team"],
                "basis": pool["basis"],
                "n": pool["cap_denominator_n"],
                "cap": pool["activation_cap"],
                "excluded": [
                    {"person": person, "reason": reason} for person, reason, _ in pool["excluded"]
                ],
                "unknown_availability": pool["unknown_availability"],
                "synthetic": pool["synthetic"],
            }
        )
    return {"status": "ok", "snapshot_id": snapshot_id, "pools": result}


def _person(snapshot_id, sections, native):
    facts = sections["workforce"]
    matches = [identifier for _, value, identifier in facts["by_native"] if value == native]
    result = sections.get("pools")
    if result:
        matches.extend(p["id"] for p in result["support"]["people"] if p["bems_id"] == native)
    if len(matches) != 1:
        return {"status": "invalid", "code": "PERSON_NOT_FOUND" if not matches else "PERSON_AMBIGUOUS"}
    person = matches[0]
    conflicts = result["conflicts"] if result else facts["base_conflicts"]
    fields = ("pool_id", "shift_id", "how", "basis", "executable", "forecast", "ot_cap", "regular_cap")
    memberships = (
        [{k: m[k] for k in fields} for m in result["book"]["member_rows"] if m["person"] == person]
        if result
        else None
    )
    return {
        "status": "ok",
        "snapshot_id": snapshot_id,
        "person": person,
        "pools_deferred": result is None,
        "memberships": memberships,
        "team_authority": result["authority"].get(person) if result else None,
        "conflicts": [
            {k: item[k] for k in ("code", "shift_date", "shift_number")}
            for item in conflicts.get(person, ())
        ],
    }


@_guard
def workforce(argv):
    if not argv or argv[0] not in {"pools", "person", "inference"}:
        raise InvalidArguments()
    command = argv[0]
    p = _Parser("workforce")
    p.add_argument("--json", action="store_true")
    if command == "inference":
        p.add_argument("--run", required=True)
    else:
        p.add_argument("--snapshot", required=True)
        if command == "person":
            p.add_argument("--person", required=True)
        else:
            p.add_argument("--date")
            p.add_argument("--team")
    args = p.parse_args(argv[1:])
    snapshot = command != "inference"
    try:
        identity = require_id(args.snapshot, "SNP") if snapshot else require_id(args.run, "RUN")
        if command == "pools" and args.date and date.fromisoformat(args.date).isoformat() != args.date:
            raise InvalidArguments()
    except ValueError:
        raise InvalidArguments() from None
    cfg = load_settings()
    if cfg.role != "source" or cfg.mode != "fixture":
        return {"status": "unavailable", "code": "FIXTURE_SOURCE_ROLE_REQUIRED"}
    store = fixture_store(cfg)
    if store is None:
        return _missing()
    try:
        if not in_scope(store, cfg.scope_key, identity, snapshot=snapshot):
            return _missing()
        if not snapshot:
            return _inference(store, identity, cfg)
        value = Snapshots(store).get(identity)
        if not value or value.scope != cfg.scope_key:
            return _missing()
        sections = strict_loads(value.payload.raw)["sections"]
        if "workforce" not in sections:
            return _missing()
        if command == "person":
            return _person(identity, sections, args.person)
        return _pools(identity, sections, args.date, args.team)
    except SqlError as exc:
        status = "invalid" if exc.code == "DATASET_HASH_MISMATCH" else "unavailable"
        return {"status": status, "code": exc.code}
