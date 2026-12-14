"""Offline verification of the reduced SQL handover archives.

The browser workers checked the actual scoped assignments and names. Archived
counts and digests do not allow a new sign-in or independent signature check.
"""

from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from focus.codec import content_sha256, strict_loads
from focus.ids import digest_id
from focus.orchestration import PLAN_STEPS
from focus.simulation.benchmark_receipts import PURPOSES, read_receipt
from focus.timebase import from_minute

from ..dated import sql_audit
from ..dated.audit import _require

HERE = Path(__file__).resolve().parent
_NATIVE = HERE.parent / "dated/pipeline-native/50/native.json"
_HORIZON = HERE.parent / "horizon/cs722.json"
_HORIZON_SHA = "dc69f5320fe2886374195f72b3bcbc8d5c70e8cf22e5a1cae589b5d97f5e900e"
_ARCHIVES = {
    "resident": (
        "dated-722-demo_50",
        "76742ab9417b88ffd719f763f62f114aeb155b05b9a23dc93b45ea6e7d1c6b53",
    ),
    "control": ("dated-demo_50", "27772b0a8b5dab5b396e951ad5697a9c7bf8693a68b35384800a9db584d19321"),
    "cs722": ("dated-722-demo_50", "1151676cc7bc3ef33d73d39d2b593b833928f0fb7de56a988e7fde15284f1bbe"),
}


def _timeline(sample):
    """Reconstruct every worker boundary including the failed signer and replay."""
    times, recovered = sample["timings"], sample["recovered"]
    names = [step.name for step in PLAN_STEPS]
    order = []
    for name in names:
        if recovered and name == "sign_accept_executable":
            order.append("interrupted_signer")
        order.append(name)
        if name == "project_executable":
            order.extend(("board_dispatch", "board_display"))
    order.extend(("audit", "display"))
    if recovered:
        order.extend("replay_" + name for name in [*names, "audit"])
    _require(times.keys() == set(order), "missing or extra worker interval")
    prior = 0
    for name in order:
        clock = times[name]
        finish, wall = clock["cumulative_ms"], clock["wall_ms"]
        # Paired schedule/validation boundaries round to whole milliseconds.
        _require(0 < wall <= finish and prior <= finish - wall + 1, "overlapping worker intervals")
        prior = finish
    _require(prior <= sample["total_ms"] <= 900_000, "incomplete or late cycle")
    cut = datetime.fromisoformat(sample["window"]["data_cut_utc"])
    for purpose in PURPOSES:
        name = "sign_accept_" + purpose.lower()
        signed = sample["receipts"][name]
        first = "interrupted_signer" if recovered and purpose == "EXECUTABLE" else name
        # Recovery reuses the durable acceptance created by the interrupted signer.
        for step, field in ((first, "accepted_at_utc"), (name, "finalized_at_utc")):
            stamp = (datetime.fromisoformat(signed[field]) - cut) // timedelta(milliseconds=1)
            end = times[step]["cumulative_ms"]
            _require(end - times[step]["wall_ms"] - 1 <= stamp <= end, "signer clock mismatch")
    lead, manager = sample["executable_board"], sample["engineering"]
    forecast = sample["receipts"]["sign_accept_forecast"]
    _require(
        lead["engineering"]["within_target"] is True
        and lead["engineering"]["display_by_shift_start"] is True
        and lead["engineering"]["earlier_pull_or_cut_utc"] == manager["earlier_pull_or_cut_utc"]
        and datetime.fromisoformat(lead["observed_utc"])
        < datetime.fromisoformat(forecast["accepted_at_utc"])
        <= datetime.fromisoformat(forecast["finalized_at_utc"])
        < datetime.fromisoformat(manager["authorized_display_utc"]),
        "incorrect handover sequence",
    )


def _inventory(sample):
    source = sample["receipts"]["acquire_admit"]
    datasets = source["datasets"]
    rows = Counter()
    for batch in sample["table_inserts"]["acquire_admit"]:
        rows[batch["table"]] += batch["rows"]
    _require(
        source["source_run_id"]
        == digest_id("RUN", (sample["report"]["scope"], sample["report"]["key"]))
        and source["census"]["dispositions"] == {"ADMITTED": sample["fleet_counts"]["all_jobs"]}
        and datasets["person_team_map"]["rows"]
        == datasets["shift_roster"]["rows"]
        == rows["focus.SnapshotRosterSpan"]
        == rows["focus.SnapshotPersonAssignment"]
        == sample["fleet_counts"]["people"]
        == 912
        and rows["focus.SnapshotPerson"] == 912 + sample["fleet_counts"]["virtual_people"]
        and rows["focus.SnapshotPersonHolding"] == datasets["mechanic_certs"]["rows"] == 1992
        and rows["focus.SnapshotPartShortage"] == datasets["etracs_active"]["rows"],
        "wrong source, roster or dated parts inventory",
    )
    board = sample["executable_board"]
    # A single blocked dispatch can have several findings. Count each reason
    # against the blocked population without adding overlapping findings.
    _require(
        board["checked"] == board["goal_units"]
        and board["counts"]["dispatchable"] > 0
        and board["counts"]["blocked"] > 0
        and max(board["reasons"].values()) <= board["counts"]["blocked"]
        and board["shift_id"] == "DEMO:2026-10-26:S1",
        "inconsistent team counts",
    )


def _proofs(sample, seen):
    """Verify all eight per-sample proof inventories, including each artifact's extra check."""
    for purpose in PURPOSES:
        suffix = purpose.lower()
        solved = sample["receipts"]["schedule_" + suffix]
        staged = sample["receipts"]["stage_readback_" + suffix]
        proofs = sample["validation"][purpose]
        candidate = proofs["candidate"]["checks"]
        _require(
            candidate["V2"] == sample["fleet_counts"]["edges"]
            and candidate["V6"] == solved["duties"]
            and all(candidate[k] == solved["assignments"] for k in ("V1", "V4", "V5", "E_CAPABILITY"))
            and staged["stage_id"]
            == digest_id("STG", (sample["report"]["scope"], sample["pipeline_id"] + ":" + purpose)),
            "wrong plan inventory or publication scope",
        )
        for name, proof in proofs.items():
            expected = candidate
            if name != "candidate":
                expected = dict(candidate, E_ARTIFACT=1)
                kind = "FINAL" if name == "serialized" else name.upper()
                key = (solved["candidate_id"], kind, staged["content_sha"], "focus-validator-2.0")
                if name == "readback":
                    key += (staged["stage_id"],)
                _require(proof["id"] == digest_id("VAL", key), "wrong artifact proof identity")
            _require(
                proof["checks"] == expected and proof["id"] not in seen,
                "changed or repeated validation proof",
            )
            seen.add(proof["id"])


def _cs722(doc):
    """Compare forecast decisions across scopes. The horizon study has no executable run."""
    study = strict_loads(_HORIZON.read_bytes())
    _require(content_sha256(study) == _HORIZON_SHA, "changed horizon study")
    control = study["scenarios"][0]
    facts = control["facts"]
    _require(
        control["case"] == "control"
        and not control["input_changes"]
        and doc["fleet_counts"] == control["fleet"]
        and doc["release_window"]["visible_rework"] == control["repairs"]
        and doc["policy_id"] == control["policy"]
        and doc["seed"] == study["spec"]["seed"],
        "wrong CS722 source profile",
    )
    deliveries = [
        {
            "line": line,
            "due": from_minute(due).isoformat(),
            "finish": from_minute(finish).isoformat(),
            "daily_rate_cents": rate,
        }
        for line, due, finish, rate, _ in control["outcomes"]
    ]
    for sample in doc["samples"]:
        forecast = sample["receipts"]["schedule_forecast"]
        source = sample["receipts"]["acquire_admit"]
        _require(
            datetime.fromisoformat(source["cutoff"]) == datetime.fromisoformat(control["cut"])
            and source["datasets"]["etracs_active"]["rows"] == control["shortages"]
            and forecast["decision_digest"] == facts["decision_digest"]
            and forecast["assignments"] == facts["assignments"]
            and forecast["duties"] == facts["duties"]
            and forecast["jobs"] == facts["dispositions"]
            and sample["validation"]["FORECAST"]["candidate"]["checks"] == facts["checks"],
            "CS722 forecast differs from horizon control",
        )
        sql_audit._forecast_exposure(forecast["criticality"], {"deliveries": deliveries})


def audit(profile: str, path: Path | None = None) -> dict:
    """Return the verified archived receipt, optionally read from a staged copy."""
    _require(profile in _ARCHIVES, "unknown handover profile")
    fleet, digest = _ARCHIVES[profile]
    path = Path(path) if path is not None else HERE / profile / "native.json"
    doc = read_receipt(path)
    _require(
        doc["suite"] == "pipeline"
        and doc["fleet"] == fleet
        and doc["engine"]["requested"] == doc["engine"]["used"] == "native"
        and doc["dirty"] is False
        and doc["all_displays_on_time"] is True
        and doc["runtime_limit_seconds_per_sample"] == 900
        and doc["config"]["solver"] == "off"
        and doc["config"]["max_moves"] == 0
        and all("executable_board" in s for s in doc["samples"]),
        "expected reduced native SQL handover",
    )
    seen = set()
    for sample in doc["samples"]:
        _timeline(sample)
        _inventory(sample)
        _proofs(sample, seen)
    _require(len(seen) == 24, "expected 24 distinct validation receipts")
    if profile == "control":
        sql_audit.audit(_NATIVE, path)
    else:
        _cs722(doc)
    _require(content_sha256(doc) == digest, "altered handover archive")
    return doc
