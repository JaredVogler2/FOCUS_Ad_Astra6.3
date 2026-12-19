"""Synthetic benchmark evidence, independent receipt checks and nightly comparisons."""

from __future__ import annotations

import re
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.engine.benchmark import _hardware, _peak_rss_kib, _revision
from focus.engine.max.optimizer import neighborhoods, repair
from focus.engine.max.optimizer.orchestrator import _budget
from focus.validation.plan import REQUIRED_CHECKS

PURPOSES = ("EXECUTABLE", "FORECAST")
STAGES = (
    "load",
    "first_pass",
    "delay_repair",
    "neighborhoods",
    "solver",
    "final_validation",
    "stage_readback",
    "sign_accept_finalize",
)
ROLES = ("scheduler", "stager", "signer", "web")
_STOPS = {"MOVE_LIMIT", "DEADLINE", "NO_IMPROVING_MOVE", "REPAIR", "SOLVER_STATUS"}
_HASH = re.compile(r"[0-9a-f]{64}")
_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?")


def provenance() -> dict:
    hardware = _hardware()
    memory = hardware["ram_bytes"]
    hardware["ram_gb"] = (memory + 2**30 - 1) // 2**30 if memory else None
    return {**_revision(), "hardware": hardware}


def peak_rss_mb() -> int:
    return (_peak_rss_kib() + 1023) // 1024


def fleet_counts(snapshot) -> dict:
    sections = snapshot.sections
    return {
        "aircraft": len(snapshot.census.lines),
        "open_jobs": sum(d != "VERIFIED_COMPLETE" for d in snapshot.dispositions.values()),
        "all_jobs": len(snapshot.census.jobs),
        "phases": len(sections["phases"]),
        "edges": len(sections["graph"].edges),
        "people": len(sections["workforce"].people),
        "virtual_people": len(sections["pools"].support.people),
    }


def experiment(policy, config):
    """Fingerprint a synthetic policy variant without changing the admitted source policy."""
    defaults = {
        "max_moves": neighborhoods.max_moves(policy),
        "max_repairs": repair.max_repairs(policy),
        "budget_seconds": {p: int(_budget(policy, p)) for p in PURPOSES},
    }
    overrides = {name: config[name] for name, value in defaults.items() if config[name] != value}
    return {
        "mode": "RESEARCH_OVERRIDE" if overrides else "POLICY_DEFAULTS",
        "revision_sha": content_sha256((policy.semantic_sha, overrides)),
        "base_policy_id": policy.policy_id,
        "overrides": overrides,
    }


def _require(ok):
    if not ok:
        raise ValueError("BENCHMARK_INVALID")


def _integer(value, minimum=0):
    return type(value) is int and value >= minimum


def _text(value):
    return type(value) is str and bool(value.strip())


def _digest(value):
    return type(value) is str and _HASH.fullmatch(value) is not None


def _validity(data):
    _require(
        data["valid"] is True
        and data["coverage_nonzero"] is True
        and data["inventory_complete"] is True
    )
    for key in ("violations", "required_skips"):
        _require(type(data[key]) is int and data[key] == 0)


def _search(data):
    for key in ("first_pass_ms", "search_ms", "moves", "accepted_moves"):
        _require(_integer(data[key]))
    _require(data["stop_reason"] in _STOPS and type(data["repeatable"]) is bool)
    _require(type(data["flags"]) is list and all(_text(x) for x in data["flags"]))
    share = data["search_share"]
    _require(_text(share) and _NUMBER.fullmatch(share) and 0 <= Decimal(share) <= 1)
    if data["repeatable"]:
        _require(data["stop_reason"] in {"MOVE_LIMIT", "NO_IMPROVING_MOVE", "REPAIR"})


def _engine(engine, config):
    _require(
        engine["requested"] == config["engine_requested"]
        and engine["requested"] in ("python", "native")
    )
    _require(_integer(engine["protocol"], 1) and type(engine["available"]) is bool)
    if engine["available"]:
        _require(engine["used"] == engine["requested"] and engine["reason"] is None)
    else:
        _require(
            engine["requested"] == "native"
            and engine["used"] == "python"
            and engine["reason"] in {"NATIVE_PROTOCOL_MISMATCH", "NATIVE_UNAVAILABLE"}
        )


def frame_counts_valid(frames):
    basic = {"encode", "restore", "python_encode", "python_restore"}
    initial = {"json", "python_json"}
    shared = {"window", "python_window"}
    fragments = {"fragment_groups", "fragment_entries", "fragment_bytes"}
    if type(frames) is not dict or not all(_integer(n) and n < 2**63 for n in frames.values()):
        return False
    keys = frames.keys() - fragments
    if keys not in (basic, basic | initial, basic | shared, basic | initial | shared):
        return False
    if not frames.keys() & fragments:
        return True
    if not fragments <= frames.keys():
        return False
    groups, entries = frames["fragment_groups"], frames["fragment_entries"]
    return (
        frames["restore"] + frames["python_restore"] > 0
        and 0 < groups <= entries <= 256 * groups
        and 2 * entries - groups <= frames["fragment_bytes"] <= (1 << 20) * groups
    )


def _dispatch_signature(trial):
    """Match real native paths across cold, recovery and repeat measurements."""
    frames, sweeps = (trial[k] for k in ("frames", "sweeps"))
    _require(frame_counts_valid(frames) and sweeps.keys() == set(PURPOSES))
    keys = {
        "cached_empty",
        "cap_gate",
        "crew_gate",
        "unsupported_role",
        "unsupported_input",
        "unavailable",
        "invalid_result",
        "kernel_error",
        "non_fixture",
        "rust",
    }
    for counts in sweeps.values():
        _require(
            type(counts) is dict and counts.keys() <= keys and all(_integer(n) for n in counts.values())
        )
    return (
        tuple(bool(frames.get(k)) for k in ("encode", "restore", "json", "window", "fragment_entries")),
        tuple(bool(sweeps[k].get("rust")) for k in PURPOSES),
    )


def _acceleration(doc):
    """Require observed work before crediting a Rust scheduling component."""
    engine = doc["engine"]
    if "acceleration" not in doc:
        # Older reference-only receipts omit component counters.
        _require(engine["used"] == "python")
        if doc["suite"] == "pipeline":
            _require(all("acceleration" not in sample for sample in doc["samples"]))
        return
    _require(engine["requested"] == "native")
    signature = _dispatch_signature(doc["acceleration"])
    if doc["suite"] == "pipeline":
        _require(doc["samples"][0]["acceleration"] == doc["acceleration"])
        _require(all(_dispatch_signature(s["acceleration"]) == signature for s in doc["samples"]))
        _require((engine["used"] == "native") == any(signature[1]))
        if engine["reason"] == "NATIVE_PROTOCOL_MISMATCH":
            _require(not any(signature[0]))
        return
    sweeps = doc["acceleration"]["sweeps"]
    used = False
    for purpose, counts in sweeps.items():
        _require(type(counts) is dict and all(_integer(n) for n in counts.values()))
        observed = counts.get("rust", 0) > 0
        actual = doc["purposes"][purpose]["engine"]
        _engine(actual, doc["config"])
        _require((actual["used"] == "native") == observed and actual["protocol"] == engine["protocol"])
        _require(
            (engine["reason"] == "NATIVE_PROTOCOL_MISMATCH")
            == (actual["reason"] == "NATIVE_PROTOCOL_MISMATCH")
        )
        used |= observed
    _require((engine["used"] == "native") == used)
    if engine["reason"] == "NATIVE_PROTOCOL_MISMATCH":
        _require(not any(signature[0]))


def _run_details(doc):
    """Reconcile the two independent purpose receipts to the headline data."""
    plans = doc["purposes"]
    _require(plans.keys() == set(PURPOSES))
    _require(doc["passed"] is True and _text(doc["algorithm_version"]))
    counts = doc["fleet_counts"]
    _require(doc["headline_purpose"] == "EXECUTABLE" and doc["jobs"] == counts["all_jobs"])
    _require(all(doc[k] == v for k, v in counts.items()))
    _require(doc["policy_id"] in doc["policy_ids"].values())
    variant = doc["experiment"]
    overrides = variant["overrides"]
    _require(variant["base_policy_id"] == doc["policy_id"])
    _require(variant["mode"] == ("RESEARCH_OVERRIDE" if overrides else "POLICY_DEFAULTS"))
    _require(all(doc["config"][name] == value for name, value in overrides.items()))
    key = next(k for k, v in doc["policy_ids"].items() if v == doc["policy_id"])
    _require(variant["revision_sha"] == content_sha256((doc["policy"][key], overrides)))
    _require(_integer(doc["elapsed_ms"], 1) and _integer(doc["acquire_ms"], 1))
    _require(re.fullmatch(r"RUN-[0-9a-f]{64}", doc["source_run_id"]))
    _require(re.fullmatch(r"SNP-[0-9a-f]{64}", doc["snapshot_id"]))
    for key, p in plans.items():
        _validity(p)
        _require(re.fullmatch(r"CND-[0-9a-f]{64}", p["candidate_id"]))
        _require(
            re.fullmatch(r"VAL-[0-9a-f]{64}", p["validation_id"]) and _text(p["validator_version"])
        )
        _require(not p["violation_codes"] and _integer(p["elapsed_ms"], 1))
        _require(_integer(p["assignments"], 1) and _integer(p["named_crew"], 1))
        _require(key != "EXECUTABLE" or p["virtual_crew"] == 0)
        _require(
            len(p["deliveries"]) == len({a["line"] for a in p["deliveries"]}) == counts["aircraft"]
        )
        _require(p["objective"]["plan"] == key and p["objective"]["aircraft"] == counts["aircraft"])
        if doc["suite"] == "template":
            reasons = p["objective"]["unplanned_open_jobs_by_reason"]
            _require(reasons["STANDARD_MISSING"] == reasons["STATUS_ON_HOLD"] == 14)
        _require(all(_integer(n) for n in p["disposition_counts"].values()))
        budget = doc["config"]["budget_seconds"]
        _require(p["budget_seconds"] == (budget[key] if isinstance(budget, dict) else budget))
        _require(p["version"] == doc["algorithm_version"] and p["moves"] <= doc["config"]["max_moves"])
        _require(set(REQUIRED_CHECKS) == p["coverage"].keys() == p["checks"].keys())
        for check, evidence in p["coverage"].items():
            n = p["checks"][check]
            _require(_integer(n) and evidence["items"] == n)
            if n == 0:
                _require(
                    check == "E_COMMITMENT"
                    and evidence["status"] == "VACUOUS"
                    and _text(evidence["reason"])
                )
            else:
                _require(evidence["status"] == "CHECKED")
        _require(all(_integer(p["stages_ms"][name]) for name in STAGES[:-2]))
        _require(all(p["stages_ms"][name] is None for name in STAGES[-2:]))
        _require(
            all(_integer(p["stages_ms"][name]) for name in ["acquire_admit", "schedule", "search"])
        )
        _require(p["stages_ms"]["search"] == p["search_ms"])
        _require(p["stages_ms"]["first_pass"] == p["first_pass_ms"])
        _require(p["stages_ms"]["final_validation"] == p["final_validation_ms"])
        _search(p["search"])
        _require(p["global_optimality_proven"] is False and _digest(p["decision_digest"]))
        _require(
            p["dispositions"]
            == doc["fleet_counts"]["all_jobs"]
            == sum(p["disposition_counts"].values())
        )
        _require(all(_integer(p["checks"][f"V{i}"], 1) for i in range(1, 10)))
        _require(
            all(
                v["required"] is True and v["status"] in ("CHECKED", "VACUOUS")
                for v in p["coverage"].values()
            )
        )
        for field in (
            "first_pass_ms",
            "search_ms",
            "search_share",
            "moves",
            "accepted_moves",
            "repeatable",
            "stop_reason",
        ):
            _require(p[field] == p["search"][field])
        _require(p["search"]["flags"] == p["warnings"])
        ratio = Decimal(p["search_ms"]) / max(1, p["first_pass_ms"] + p["search_ms"])
        _require(p["search_share"] == format(ratio, ".6f"))
        over = p["first_pass_ms"] > Decimal(p["first_pass_budget_share"]) * 1000 * Decimal(
            p["budget_seconds"]
        )
        _require(("FIRST_PASS_OVER_BUDGET" in p["search"]["flags"]) == over)
        if "acceleration" not in doc:
            _require(p["engine"] == doc["engine"])
    primary = plans["EXECUTABLE"]
    _require(doc["search"] == primary["search"] and doc["stages_ms"] == primary["stages_ms"])
    _require(doc["decision_digest"] == primary["decision_digest"])


def validate_receipt(receipt: dict) -> None:
    """Reject incomplete, invalid or ambiguous evidence before writing or comparing."""
    try:
        _require(
            type(receipt) is dict
            and type(receipt["schema_version"]) is int
            and receipt["schema_version"] == 1
        )
        _require(receipt["synthetic"] is True and receipt["global_optimality_proven"] is False)
        _require(
            receipt["suite"] in {"template", "production", "staggered", "dated", "released", "pipeline"}
            and _text(receipt["fleet"])
        )
        _require(_integer(receipt["seed"]) and type(receipt["dirty"]) is bool)
        _require(re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", receipt["commit"]))
        policies = receipt["policy"]
        _require(policies and all(_text(k) and _digest(v) for k, v in policies.items()))
        c, h = receipt["config"], receipt["hardware"]
        _require(tuple(c["purposes"]) == PURPOSES and c["planning"] in {"full", "repair"})
        _require(
            _integer(c["max_moves"]) and _integer(c["max_repairs"]) and c["solver"] in {"off", "on"}
        )
        budget = c["budget_seconds"]
        if isinstance(budget, dict):
            _require(budget.keys() == set(PURPOSES) and all(_integer(x, 1) for x in budget.values()))
        else:
            _require(_integer(budget, 1))
        _require(all(_text(h[k]) for k in ("cpu_model", "os", "python")) and _digest(h["packages_sha"]))
        _require(_integer(h["vcpu"], 1) and _integer(h["ram_gb"], 1))
        _require(
            h["packages"]
            and all(_text(k) and (v is None or _text(v)) for k, v in h["packages"].items())
        )
        _require(receipt["policy_ids"].keys() == policies.keys())
        _require(all(re.fullmatch(r"POL-[0-9a-f]{64}", x) for x in receipt["policy_ids"].values()))
        _engine(receipt["engine"], c)
        _acceleration(receipt)
        counts = receipt["fleet_counts"]
        _require(all(_integer(counts[k], 1) for k in ("aircraft", "all_jobs", "phases", "people")))
        _require(
            _integer(counts["edges"])
            and _integer(counts["open_jobs"])
            and counts["open_jobs"] <= counts["all_jobs"]
        )
        from focus.simulation.released_fleet import SQL_WORKLOADS

        staggered = receipt["suite"] in {"staggered", "dated", "released"} or (
            receipt["suite"] == "pipeline"
            and receipt["fleet"]
            in {
                f"staggered_{counts['aircraft']}",
                f"dated_{counts['aircraft']}",
                "dated-demo_50",
                "dated-722_50",
                "dated-722-demo_50",
                *(f"{name}_50" for name in SQL_WORKLOADS),
            }
        )
        if receipt["suite"] == "pipeline" and not staggered:
            _require(receipt["fleet"] == f"production_{counts['aircraft']}")
        _require(("release_window" in receipt) == staggered)
        if staggered:
            from focus.simulation.release_window import validate_window

            validate_window(receipt)
        elif receipt["suite"] == "template":
            _require(counts["all_jobs"] == counts["open_jobs"] == 14 * counts["aircraft"])
        else:
            # A diagnostic cut with fewer jobs or a smaller open backlog is
            # useful for development, but must never count as a fleet trial.
            from focus.data.fullscale_fixture import FleetSpec

            spec = FleetSpec(aircraft=counts["aircraft"], seed=receipt["seed"])
            _require(counts["all_jobs"] == spec.jobs_per_line * spec.aircraft)
            _require(counts["open_jobs"] == spec.open_per_line * spec.aircraft)
        stages, peaks = receipt["stages_ms"], receipt["peak_rss_mb"]
        _require(set(STAGES) <= stages.keys() and set(ROLES) <= peaks.keys())
        _require(all(v is None or _integer(v) for v in stages.values()))
        _require(all(v is None or _integer(v, 1) for v in peaks.values()))
        _require(_integer(peaks["scheduler"], 1))
        _require(all(_integer(stages[k]) for k in STAGES[:-2]))
        _search(receipt["search"])
        _require(receipt["search"]["first_pass_ms"] == stages["first_pass"])
        _validity(receipt["validity"])
        _require(_digest(receipt["decision_digest"]))
        if receipt["suite"] == "pipeline":
            _require(
                all(_integer(stages[k]) for k in STAGES) and all(_integer(peaks[k], 1) for k in ROLES)
            )
            _require(_text(receipt["window"]["plan_and_dashboard_ready_utc"]))
            _require(
                type(receipt["samples"]) is list
                and len(receipt["samples"]) == 3
                and receipt["table_inserts"]
            )
            from focus.simulation.benchmark_pipeline import validate_pipeline

            validate_pipeline(receipt)
        else:
            _require(
                all(stages[k] is None for k in STAGES[-2:]) and all(peaks[k] is None for k in ROLES[1:])
            )
            _run_details(receipt)
    except (TypeError, ValueError, ArithmeticError, KeyError, AttributeError, IndexError):
        raise ValueError("BENCHMARK_INVALID") from None


def _metrics(before, after, prefix, diffs):
    for section, factor in (("stages_ms", 125), ("peak_rss_mb", 120)):
        for name, base in before.get(section, {}).items():
            if base is None:
                continue
            current = after.get(section, {}).get(name)
            if current is None or 100 * current > factor * base:
                diffs.append(
                    {
                        "metric": prefix + section + "." + name,
                        "baseline": base,
                        "run": current,
                        "threshold_pct": factor,
                    }
                )


def _engine_signature(doc):
    engines = [doc["engine"]] + [
        doc["purposes"][k]["engine"]
        for k in PURPOSES
        if "purposes" in doc and doc["suite"] != "pipeline"
    ]
    if doc["suite"] == "pipeline" and "acceleration" in doc:
        return ([(x["used"], x["protocol"]) for x in engines], _dispatch_signature(doc["acceleration"]))
    frames = doc.get("acceleration", {}).get("frames", {})
    return (
        [(x.get("used"), x.get("protocol")) for x in engines],
        tuple(bool(frames.get(k)) for k in ("encode", "restore", "json", "window", "fragment_entries")),
    )


def released_repeatable(doc: dict) -> bool:
    """Keep deadline diagnostics readable, but never use them as released-fleet controls."""
    if doc["suite"] == "released":
        plans = doc["purposes"].values()
    elif doc["suite"] == "pipeline" and doc["fleet"].startswith("released-"):
        plans = (
            sample["receipts"]["schedule_" + purpose.lower()]
            for sample in doc["samples"]
            for purpose in PURPOSES
        )
    else:
        return True  # Preserve the historical rules for unrelated workloads.
    return all(
        p["search"]["repeatable"] is True
        and p["search"]["stop_reason"] in {"MOVE_LIMIT", "NO_IMPROVING_MOVE"}
        for p in plans
    )


def compare(baseline: dict, run: dict) -> dict:
    """Do not silently approve a timing run on a different class of host."""
    validate_receipt(baseline)
    validate_receipt(run)
    result = {"status": "ok", "synthetic": True, "differences": []}
    if any(baseline[k] != run[k] for k in ("suite", "fleet", "seed", "config", "fleet_counts")):
        return {**result, "status": "invalid", "code": "CONFIG_MISMATCH"}
    if not released_repeatable(baseline) or not released_repeatable(run):
        return {**result, "status": "invalid", "code": "NONREPEATABLE_SEARCH"}
    if baseline["suite"] == "pipeline" and any(
        (key in baseline["samples"][0]) != (key in run["samples"][0])
        for key in ("executable_board", "binary_source", "app_reuse")
    ):
        return {**result, "status": "invalid", "code": "CONFIG_MISMATCH"}
    if _engine_signature(baseline) != _engine_signature(run):
        return {**result, "status": "invalid", "code": "ENGINE_MISMATCH"}
    same_host = all(
        baseline["hardware"][k] == run["hardware"][k] for k in ("cpu_model", "vcpu", "ram_gb")
    )
    same_rules = baseline["policy"] == run["policy"] and baseline.get("algorithm_version") == run.get(
        "algorithm_version"
    )
    differences = result["differences"]
    for purpose in (None, "EXECUTABLE", "FORECAST"):
        if purpose is None:
            old, new, prefix = baseline, run, ""
        elif purpose == "FORECAST" and "purposes" in baseline and "purposes" in run:
            old, new, prefix = baseline["purposes"][purpose], run["purposes"][purpose], purpose + "."
        else:
            continue  # Headline metrics already describe EXECUTABLE.
        if same_host:
            _metrics(old, new, prefix, differences)
        if (
            same_rules
            and old["search"]["repeatable"]
            and old["decision_digest"] != new["decision_digest"]
        ):
            differences.append(
                {
                    "metric": prefix + "decision_digest",
                    "baseline": old["decision_digest"],
                    "run": new["decision_digest"],
                }
            )
    if differences:
        return {**result, "status": "error", "code": "REGRESSION"}
    if not same_host:
        return {**result, "status": "invalid", "code": "HARDWARE_MISMATCH"}
    return result


def read_receipt(path: Path) -> dict:
    doc = strict_loads(path.read_bytes())
    validate_receipt(doc)
    return doc


def baseline(source: Path, target: Path, reason: str) -> dict:
    """Initialize once. Replacement requires a deliberate, reviewed repository change."""
    if source.is_dir():
        candidates = [p for p in (source / "native.json", source / "python.json") if p.is_file()]
        if not candidates:
            raise ValueError("BENCHMARK_INVALID")
        source = candidates[0]
    doc = read_receipt(source)
    if not released_repeatable(doc):
        return {"status": "invalid", "code": "NONREPEATABLE_SEARCH", "synthetic": True}
    _require(_text(reason) and len(reason) <= 500)
    doc["baseline_reason"] = reason
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = canonical_bytes(doc)
    try:
        with target.open("xb") as stream:
            stream.write(payload)
    except FileExistsError:
        return {"status": "invalid", "code": "BASELINE_EXISTS", "synthetic": True}
    return {
        "status": "ok",
        "file": str(target),
        "sha256": sha256(payload).hexdigest(),
        "synthetic": True,
    }


def _report(doc):
    h = doc["hardware"]
    cfg = doc["config"]
    engine = doc["engine"]
    lines = [
        f"# Synthetic {doc['suite']} benchmark for {doc['fleet']}",
        "",
        "Synthetic data only. The decision digest describes the executable plan.",
        f"Commit `{doc['commit']}`, dirty tree {doc['dirty']}.",
        f"Runner {h['cpu_model']}, {h['vcpu']} vCPU, {h['ram_gb']} GiB, {h['os']}, Python {h['python']}.",
        f"Requested {engine['requested']}, ran {engine['used']}. {engine['reason'] or ''}".rstrip(),
        f"Package lock `{h['packages_sha']}`.",
        f"Peak scheduler RSS {doc['peak_rss_mb']['scheduler']} MiB.",
        "",
        "## Configuration",
        "",
        "```json",
        canonical_bytes(cfg).decode(),
        "```",
        "",
        "## Fleet",
        "",
        "| Measure | Count |",
        "| --- | ---: |",
        *(f"| {k} | {v} |" for k, v in doc["fleet_counts"].items()),
        "",
        "## Stages",
        "",
        "| Elapsed milliseconds | Executable | Forecast |",
        "| --- | ---: | ---: |",
    ]
    if not released_repeatable(doc):
        lines.insert(2, "**Diagnostic only. Search stopped without a repeatable result.**\n")
    second = doc.get("purposes", {}).get("FORECAST", {}).get("stages_ms", {})
    for name, value in doc["stages_ms"].items():
        values = [str(v) if v is not None else "Unmeasured" for v in (value, second.get(name))]
        lines.append(f"| {name} | {' | '.join(values)} |")
    if "release_window" in doc:
        w = doc["release_window"]
        lines.extend(
            [
                "",
                "## Released work",
                "",
                (
                    f"{w['visible_jobs']:,} jobs were known at the cut. Of these, "
                    f"{w['station_loaded']:,} had reached their station load date and "
                    f"{w['awaiting_station_load']:,} awaited load. Other constraints still apply."
                ),
                "Costs and completion times cover released work only. Future work can change delivery.",
            ]
        )
        if w.get("cs722_position") == 2:
            lines.append(
                "CS722 is position 2. The experiment assumes 80% of potential repairs at positions 2 and 3."
            )
        if w.get("volume") == "REDUCED_DEMO":
            lines.append(
                "Reduced-density SQL demonstration with 64 baseline and 40 possible rework jobs "
                "per aircraft. This timing does not establish the full-density fleet deadline."
            )
    if "acceleration" in doc:
        trial = doc["acceleration"]
        lines.extend(["", "## Optional Rust operations", ""])
        for purpose, counts in trial["sweeps"].items():
            lines.append(f"- {purpose} used {counts.get('rust', 0)} Rust start-time sweeps.")
        frames = trial["frames"]
        if "json" in frames:
            lines.append(
                f"- Initial snapshot batches and scalar projection rows used "
                f"{frames['json']} Rust encodings and {frames['python_json']} Python fallbacks."
                + (" Independent JSON checks used Python." if "fragment_groups" not in frames else "")
            )
        if "fragment_groups" in frames:
            lines.append(
                f"- A separate Rust verifier checked {frames['fragment_entries']:,} discarded "
                f"entries in {frames['fragment_groups']:,} complete groups. Python handled "
                "retained facts, unsupported fragments, framing and all document hashes."
            )
        if "window" in frames:
            lines.append(
                f"- Shared V3 dictionary reads used {frames['window']} Rust and "
                f"{frames['python_window']} Python calls. The writer used Python for sharing."
            )
        lines.append(
            f"- Rust packed {frames['encode']} dictionaries and restored {frames['restore']}. "
            "Python handled crew selection, booking and independent validation."
        )
    lines.extend(["", "## Verification", ""])
    for purpose, p in doc.get("purposes", {"EXECUTABLE": doc}).items():
        status = p.get("validity", p)
        lines.extend(
            [
                f"- {purpose} had {status['violations']} violations and {status['required_skips']} required skips. Decision digest `{p['decision_digest']}`.",
                f"- Search ended with {p['search']['stop_reason']}. Flags {', '.join(p['search']['flags']) or 'none'}.",
            ]
        )
    variant = doc["experiment"]
    lines.append(f"Scheduling settings {variant['mode']} with revision `{variant['revision_sha']}`.")
    if doc["suite"] == "pipeline":
        from focus.simulation.benchmark_pipeline import pipeline_report

        lines.extend(pipeline_report(doc))
    else:
        lines.extend(
            [
                "",
                "This scheduler-only measurement excludes SQL publication, signing, readback and dashboard delivery.",
            ]
        )
    return "\n".join(lines) + "\n"


def write_receipt(doc: dict, target: Path) -> dict:
    validate_receipt(doc)
    raw = canonical_bytes(doc)
    markdown = _report(doc).encode()
    target.parent.mkdir(parents=True, exist_ok=True)
    for path, data in ((target.with_suffix(".md"), markdown), (target, raw)):
        with NamedTemporaryFile(dir=target.parent, delete_on_close=False) as temp:
            temp.write(data)
            temp.close()
            Path(temp.name).replace(path)
    return {
        "aircraft": doc["fleet_counts"]["aircraft"],
        "file": str(target),
        "sha256": sha256(raw).hexdigest(),
        "passed": True,
    }
