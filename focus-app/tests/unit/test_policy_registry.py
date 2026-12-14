"""Stage 01. Exercise the shipped documents independently of the loader's registry."""

import ast
import json
from collections import Counter, defaultdict
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from shutil import copytree
from types import MappingProxyType

import pytest

from focus.config import load_settings
from focus.policy import (
    REQUIRED_KEYS,
    TOGGLEABLE_KEYS,
    PolicyError,
    load_policy,
    load_policy_set,
    policy_hashes,
)

ROOT = Path(__file__).resolve().parents[2]
POLICIES = Path("fixtures/policies")
PLAN, SHIFT, GRADE, LEAGUE = "rebuild-v1", "shift-fixture-v1", "grading-demo-v1", "gridiron-v1"
BUNDLES = (PLAN, GRADE, LEAGUE)


@pytest.fixture
def sandbox(tmp_path):
    copytree(ROOT / POLICIES, tmp_path / POLICIES)
    return tmp_path


def read(name):
    return json.loads((ROOT / POLICIES / f"{name}.json").read_text(encoding="utf-8"))


def save(root, name, doc):
    (root / POLICIES / f"{name}.json").write_text(json.dumps(doc), encoding="utf-8")


@contextmanager
def refused(code="POLICY_INVALID", key=None):
    with pytest.raises(PolicyError) as exc:
        yield
    assert exc.value.code == code
    if key:
        assert key in str(exc.value)


def registry_rows():
    """Use only the four full tables in §§3–4a. The historical crosswalk is abbreviated."""
    page = (ROOT / "docs/reference/03_POLICY_REGISTRY.md").read_text(encoding="utf-8")
    tables = page.split("| Key | Value | Unit | Authority | Ref | Meaning | Consumed by |")[1:]
    for name, table in zip((PLAN, SHIFT, GRADE, LEAGUE), tables, strict=True):
        for line in table.split("\n\n", 1)[0].splitlines()[2:]:
            key, value, unit, authority, ref, _, consumer = line.strip("| ").split(" | ")
            yield (
                name,
                key.strip("`"),
                {
                    "value": json.loads(value.strip("`")),
                    "unit": unit,
                    "authority": authority.strip("`"),
                    "ref": ref,
                },
                consumer.split("`")[1],
            )


def test_registry_page_matches_bundles():
    rows = defaultdict(dict)
    for name, key, value, _ in registry_rows():
        assert key not in rows[name]
        rows[name][key] = value
    assert {name: len(values) for name, values in rows.items()} == {
        PLAN: 161,
        SHIFT: 16,
        GRADE: 51,
        LEAGUE: 60,
    }
    for name, values in rows.items():
        file = read(name)["values"]
        assert file.keys() == values.keys()
        for key, expected in values.items():
            # A plain dict comparison would equate True with 1, and 2 with 2.0.
            assert json.dumps(file[key], sort_keys=True) == json.dumps(expected, sort_keys=True), key
    assert REQUIRED_KEYS == {
        PLAN: rows[PLAN].keys() | rows[SHIFT].keys(),
        GRADE: rows[GRADE].keys(),
        "grading-demo-v2": rows[GRADE].keys() | {"score.oos_denominator", "disruption.relief_mode"},
        LEAGUE: rows[LEAGUE].keys(),
    }


def test_every_key_has_one_consumer_module_that_reads_it(record_property):
    """P01-20 and X-POL-V01. Track pending modules until the release gate."""
    getters = {"int", "str", "decimal", "bool", "map", "seq", "raw", "get"}
    reads = defaultdict(set)
    accessors = defaultdict(set)
    for folder in (ROOT / "focus", ROOT / "tools"):
        for path in folder.rglob("*.py"):
            module = path.relative_to(ROOT).as_posix()
            if module in {"focus/policy.py", "focus/_policy_schema.py"}:
                continue  # Registry declarations and validation are not rule consumers.
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Subscript):
                    arg = node.slice
                elif isinstance(node, ast.Call) and node.args and isinstance(node.func, ast.Attribute):
                    if node.func.attr not in getters:
                        continue
                    arg = node.args[0]
                elif isinstance(node, ast.Attribute) and (
                    module.startswith("focus/gridiron/") or module == "focus/retention.py"
                ):
                    accessors[node.attr].add(module)
                    continue
                else:
                    continue
                if isinstance(arg, ast.Constant):
                    reads[arg.value].add(module)

    pending = []
    for name, key, _, consumer in registry_rows():
        # R02-04 excludes unapproved purges. v1 reports its obsolete SQL
        # minimum alongside the other excluded windows on the Python receipt.
        if key == "retention.minimum_keep_days":
            consumer = "focus/retention.py"
        # The stored procedure gets these settings from the Python worker that invokes it.
        if key in {"workforce.inference_tie_break", "workforce.inference_window_days"}:
            consumer = "focus/data/team_inference.py"
        # R03-01 puts both rules under the single exact comparator.
        if key in {"objective.order", "economics.monetary_tolerance_cents"}:
            consumer = "focus/engine/max/optimizer/comparator.py"
        # WB-06 assigns both due settings to the only due instant calculator.
        if key in {"due.proxy_station", "due.instant"}:
            consumer = "focus/data/cs_windows.py"
        if consumer == "focus/data/graph.py" and key.startswith("edges."):
            consumer = "focus/data/graph_template.py"
        if consumer == "focus/data/graph.py" and key.startswith("rework."):
            consumer = "focus/data/graph_rework.py"
        # The commitment facade separates temporal matching, pure date changes
        # and recording finalized forecasts. Each key still has exactly one reader.
        if key == "commitment.horizon_calendar_days":
            consumer = "focus/engine/defense.py"
        if key.startswith("forecast."):
            consumer = (
                "focus/engine/delivery.py"
                if key == "forecast.delivery_commitment_purpose"
                else "focus/engine/hysteresis.py"
            )
        # Shift bounds are shared with staging. Loading a snapshot must not load the engine.
        if key == "shift.maximum_ot_minutes":
            consumer = "focus/calendar.py"
        # The pre-shift pipeline delegates request construction and status reporting.
        if key in {
            "pipeline.pre_shift_budget_minutes",
            "pipeline.cut_lead_before_shift_minutes",
            "pipeline.evaluate_after_credit_deadline_minutes",
        }:
            consumer = "focus/pipeline_source.py"
        if key in {"pipeline.window_start", "pipeline.window_end", "pipeline.step_budget_seconds"}:
            consumer = "focus/pipeline_status.py"
        reader = "focus/gridiron/policy.py" if name == LEAGUE else consumer
        # An independent reconstruction may read the immutable rule inputs,
        # and must never depend on engine calculations or their imports.
        if key.startswith(("activation.", "travel.")) or key in {
            "goals.obligation_days",
            "dispatch.max_source_age_hours",
            "commitment.enabled",
            "commitment.horizon_calendar_days",
            "duration.max_segment_minutes",
            "duration.standard_effort_basis",
            "qa.standard_includes_inspection_minutes",
            "qa.total_ip_minutes",
            "qa.final_minutes",
            "qa.inspector_team",
            "qa.crew_during_ip",
            "shift.maximum_ot_minutes",
        }:
            reads[key].discard("focus/validation/input.py")
        if key == "planning.cutoff_lead_minutes":
            reads[key].discard("focus/validation/bindings.py")
        if key == "objective.order":
            reads[key].discard("focus/validation/economics.py")
        assert reads[key] <= {reader}, (key, reader, reads[key])
        # A calendar zone and operation declarations are needed before the full
        # calendar (10) and pagination/cache consumers (26). Track by feature.
        later = {
            "focus/calendar.py": "10",
            "focus/engine/ledger.py": "13",
            "focus/web/operations.py": "26",
            "focus/web/security.py": "21",
        }
        if name == LEAGUE:
            # X-POL-V01. All 60 typed reads must exist, even before a
            # consumer is built. X-POL-05 also applies the enable flag to
            # the §3.4 player-card gate, always through the shared accessor.
            assert reads[key] == {reader}, key
            accessor = key.removeprefix("gridiron.").replace(".", "_")
            owners = accessors[accessor] - {reader}
            if key == "gridiron.enabled":
                owners.discard("focus/gridiron/cards.py")
            assert owners <= {consumer}, (key, consumer, owners)
            if not owners and key in {
                "gridiron.awards.mvp_points_weights",
                "gridiron.individual_leaderboard.enabled",
            }:
                # The Stage 24 league module adds awards only at Stage 25.
                register = json.loads((ROOT / "docs/execution/STATUS.json").read_text(encoding="utf-8"))
                assert not register["stages"]["25"]["fixture_verified"], key
                pending.append(key)
                continue
        if consumer in later and not reads[key]:
            register = json.loads((ROOT / "docs/execution/STATUS.json").read_text(encoding="utf-8"))
            assert not register["stages"][later[consumer]]["fixture_verified"], key
            pending.append(key)
            continue
        if not consumer.endswith(".py") or not (ROOT / consumer).is_file():
            # The SQL procedures and UI tests need integration checks when those stages land.
            pending.append(key)
            continue
        assert reads[key] == {reader}, key
        if name == LEAGUE:
            assert owners == {consumer}, key
    record_property("pending_policy_consumers", pending)
    print(f"{len(pending)} policy consumers pending")
    status = json.loads((ROOT / "docs/execution/STATUS.json").read_text(encoding="utf-8"))
    if status["stages"]["31"]["status"] != "not_started":
        assert not pending


@pytest.mark.parametrize("name", (*BUNDLES, SHIFT))
def test_every_required_key_present(name, sandbox):
    doc = read(name)
    for key in sorted(doc["values"]):
        entry = doc["values"].pop(key)
        save(sandbox, name, doc)
        with refused("POLICY_INCOMPLETE", key):
            load_policy(sandbox, doc["policy_key"])
        doc["values"][key] = entry


def test_golden_hash_vectors():
    # Prompt 01 §6.6 as corrected by A-04. Revision occurs in the content only.
    doc = {
        "schema_version": 2,
        "type": "PolicyFile",
        "policy_key": "example-v1",
        "revision": 1,
        "scope": "DEMO",
        "mode": "fixture",
        "purpose": "ALL",
        "includes": [],
        "parts": [],
        "note": "Golden vector.",
        "open_decisions": [],
        "decided_decisions": [],
        "values": {
            "due.grace_days": {
                "value": 2,
                "unit": "days",
                "authority": "owner_decision",
                "ref": "OD-06; D-31",
            },
            "score.attainment_weight": {
                "value": "0.80",
                "unit": "ratio",
                "authority": "owner_decision",
                "ref": "D-27",
            },
        },
    }
    semantic = "3796a3c091a114b3997e85ef5224999bedbaf6c892d73c3c243ce547237e9161"
    assert policy_hashes(doc) == (
        semantic,
        "fddb7074b22c92e71947a20774a5766a92b55d5966d75c4b547e6d7f480c4746",
    )
    due = doc["values"]["due.grace_days"]
    due["ref"] += " (corrected)"
    assert policy_hashes(doc) == (
        semantic,
        "483a523e1d3aa076dc52469fc6b058ad308c681197ab4ab4a3564dcd624b0ae3",
    )
    due["ref"] = "OD-06; D-31"
    doc["values"]["score.attainment_weight"]["value"] = "0.75"
    assert policy_hashes(doc) == (
        "b76d82cd0e00e90b531761de5b4feff85ebd1564678f9fa45c79ac24a4efcc3c",
        "3047a55a4a809e7a1a36428aa9ced7eaeb4443d785b67f935987e57aaf25c4ae",
    )


@pytest.mark.parametrize(
    ("name", "semantic", "content"),
    [
        (
            PLAN,
            "632cbba60565bea856d166b912e199bcb1ca6de807977a1fbded61ddfe60c7da",
            "437ee4aab6459a985d31c929e8c87943efee90a2827ad8931b4e8e8d26ee79cb",
        ),
        (
            GRADE,
            "1b2ce888928370c11f77ff38d0bd8b8dec687a4612db2be098ab265707b85789",
            "0b93e7fa23f05a12534e5b3842e8d21719620c9652b2857dad4fbefb5a556aa1",
        ),
        (
            LEAGUE,
            "5054d8561e557e188e58f3cf02ed59baabb5c3173b4b453f9bd39d2766118f92",
            "756b36467b6268ed93259c3313646fa43dbb27c8b0699a748a3c8574fdeebc78",
        ),
    ],
)
def test_shipped_bundle_hashes(name, semantic, content):
    policy = load_policy(ROOT, name)
    assert policy.semantic_sha == semantic
    assert policy.content_sha == content
    assert policy.policy_id == "POL-" + content
    assert policy.values.keys() == REQUIRED_KEYS[name]


@pytest.mark.parametrize("name", [GRADE, "grading-demo-v2", LEAGUE])
def test_grading_change_keeps_planning_hash(sandbox, name):
    bundle = GRADE if name == GRADE else "grading-demo-v2"
    settings = load_settings({"FOCUS_APP_ROOT": str(sandbox), "FOCUS_GRADING_POLICY_ID": bundle})
    before = load_policy_set(settings)
    doc = read(name)
    if name != LEAGUE:
        doc["values"]["score.bands"]["value"][0][1] += 1
    else:
        doc["values"]["gridiron.week.evidence_lag_hours"]["value"] += 1
    save(sandbox, name, doc)
    after = load_policy_set(settings)
    assert after.planning == before.planning
    for old, new in [(before.grading, after.grading), (before.gridiron, after.gridiron)]:
        changed = old.policy_key == name
        assert (old.semantic_sha != new.semantic_sha) == changed
        assert (old.policy_id != new.policy_id) == changed


def test_ref_edit_changes_content_hash_not_semantic_hash(sandbox):
    original = load_policy(ROOT, PLAN)
    doc = read(PLAN)
    doc["values"]["due.grace_days"]["ref"] += " (corrected)"
    save(sandbox, PLAN, doc)
    corrected = load_policy(sandbox, PLAN)
    doc["revision"] += 1
    save(sandbox, PLAN, doc)
    revised = load_policy(sandbox, PLAN)
    assert original.semantic_sha == corrected.semantic_sha == revised.semantic_sha
    assert len({p.policy_id for p in (original, corrected, revised)}) == 3
    assert len({p.content_sha for p in (original, corrected, revised)}) == 3


def test_decision_text_and_authority_have_distinct_hash_effects(sandbox):
    original = load_policy(ROOT, PLAN)
    doc = read(PLAN)
    doc["open_decisions"][0]["live_effect"] += " Clarification."
    save(sandbox, PLAN, doc)
    edited = load_policy(sandbox, PLAN)
    assert edited.policy_id != original.policy_id
    assert edited.semantic_sha == original.semantic_sha
    doc["values"]["optimizer.budget_seconds"]["authority"] = "owner_decision"
    save(sandbox, PLAN, doc)
    assert load_policy(sandbox, PLAN).semantic_sha != original.semantic_sha


def test_merged_document_includes_part_headers(sandbox):
    original = load_policy(ROOT, PLAN)
    part = read(SHIFT)
    part["note"] += " (clarified)"
    save(sandbox, SHIFT, part)
    clarified = load_policy(sandbox, PLAN)
    assert clarified.content_sha != original.content_sha
    assert clarified.semantic_sha == original.semantic_sha
    part["values"]["shift.no_start_buffer_minutes"]["value"] += 1
    save(sandbox, SHIFT, part)
    assert load_policy(sandbox, PLAN).semantic_sha != original.semantic_sha


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("value", 0.8),
        ("value", "8e-1"),
        ("value", " .80"),
        ("value", "0.8\n"),
        ("authority", "unapproved"),
        ("unit", "minutes"),
        ("ref", None),
        ("extra", True),
    ],
)
def test_no_float_ratios_and_no_unknown_authorities(sandbox, field, value):
    doc = read(GRADE)
    doc["values"]["score.attainment_weight"][field] = value
    save(sandbox, GRADE, doc)
    with refused():
        load_policy(sandbox, GRADE)


@pytest.mark.parametrize(
    "replacement",
    [
        '"value": 20, "value": 20',
        '"value": NaN',
        '"value": Infinity',
        '"value": -Infinity',
        '"value": true',
        '"value": 20.0',
        '"value": "20"',
    ],
)
def test_strict_json_and_integer_types(sandbox, replacement):
    path = sandbox / POLICIES / f"{PLAN}.json"
    original = path.read_text(encoding="utf-8")
    assert '"value": 20,' in original
    path.write_text(original.replace('"value": 20,', replacement + ",", 1), encoding="utf-8")
    with refused():
        load_policy(sandbox, PLAN)


@pytest.mark.parametrize(
    ("name", "changes"),
    [
        (PLAN, {"type": "Policy"}),
        (PLAN, {"schema_version": 1}),
        (PLAN, {"revision": True}),
        (PLAN, {"revision": 0}),
        (PLAN, {"unexpected": None}),
        (PLAN, {"authority_legend": {"bad": ""}}),
        (PLAN, {"includes": ["../shift-fixture-v1.json"]}),
        (SHIFT, {"policy_key": LEAGUE}),
        (SHIFT, {"includes": ["rebuild-v1.json"]}),
        (SHIFT, {"part": "spoof"}),
    ],
)
def test_invalid_headers(sandbox, name, changes):
    save(sandbox, name, read(name) | changes)
    with refused():
        load_policy(sandbox, PLAN)


def test_duplicate_between_parts(sandbox):
    part = read(SHIFT)
    part["values"]["scope.all_wip"] = read(PLAN)["values"]["scope.all_wip"]
    save(sandbox, SHIFT, part)
    with refused():
        load_policy(sandbox, PLAN)


def test_unknown_key_refused(sandbox):
    doc = read(PLAN)
    doc["values"]["not.in.registry"] = doc["values"]["due.grace_days"]
    save(sandbox, PLAN, doc)
    with refused("POLICY_UNKNOWN_KEY"):
        load_policy(sandbox, PLAN)


@pytest.mark.parametrize(
    ("key", "value", "code"),
    [
        ("scope.fixed_line_cap", 50, "SCOPE_LINE_CAP_FORBIDDEN"),
        ("objective.order", ["FEASIBILITY"], "OBJECTIVE_ORDER_INVALID"),
        ("economics.cod_decay_table", "OTHER", "POLICY_VALUE_FORBIDDEN"),
        ("activation.minimum_one_exception", True, "POLICY_VALUE_FORBIDDEN"),
        ("qa.inspector_cert_groups", [], "QA_BUNDLE_EMPTY"),
        ("qa.ip_allocation", "OTHER", "POLICY_VALUE_FORBIDDEN"),
        ("qualifications.full_bundle_every_member", False, "POLICY_VALUE_FORBIDDEN"),
    ],
)
def test_forbidden_policy_values(sandbox, key, value, code):
    doc = read(PLAN)
    doc["values"][key]["value"] = value
    save(sandbox, PLAN, doc)
    with refused(code):
        load_policy(sandbox, PLAN)


def test_only_duration_statistic_toggles():
    plan = load_policy(ROOT, PLAN)
    key = "duration.default_statistic"
    assert TOGGLEABLE_KEYS == {key}
    for statistic in ("P50", "P55", "MEAN", "P90"):
        revised = plan.with_overrides({key: statistic})
        assert revised.revision == plan.revision + 1
        assert revised.str(key) == statistic
        assert revised.policy_id == "POL-" + revised.content_sha
        assert revised.policy_id != plan.policy_id
        assert revised.semantic_sha != plan.semantic_sha
    assert plan.str(key) == "P75"
    with refused("POLICY_NOT_TOGGLEABLE"):
        plan.with_overrides({"qa.final_minutes": 15})
    with refused("POLICY_VALUE_FORBIDDEN"):
        plan.with_overrides({key: "P99"})


def test_map_and_decimal_getters():
    plan = load_policy(ROOT, PLAN)
    budget = plan.map("optimizer.budget_seconds_by_purpose")
    assert isinstance(budget, MappingProxyType)
    assert budget["EXECUTABLE"] == 30
    assert plan.decimal("optimizer.first_pass_budget_share") == Decimal("0.5")
    assert plan.bool("scope.all_wip") is True
    assert plan.int("due.grace_days") == 2
    assert plan.seq("shift.numbers") == (1, 2, 3)
    assert plan.raw("scope.fixed_line_cap").value is None
    with pytest.raises(TypeError):
        budget["EXECUTABLE"] = 0
    with pytest.raises(TypeError):
        plan.map("shift.protected_windows")["1"][0]["minutes"] = 0
    with pytest.raises(TypeError):
        plan.values["due.grace_days"] = plan.raw("qa.final_minutes")
    for getter in (plan.int, plan.bool, plan.str, plan.seq, plan.map, plan.decimal, plan.raw):
        with refused("POLICY_UNKNOWN_KEY"):
            getter("unknown.key")
    for getter, key in [
        (plan.int, "optimizer.first_pass_budget_share"),
        (plan.int, "scope.all_wip"),
        (plan.decimal, "due.grace_days"),
        (plan.decimal, "duration.default_statistic"),
        (plan.str, "scope.fixed_line_cap"),
        (plan.bool, "due.grace_days"),
        (plan.seq, "shift.start_local"),
        (plan.map, "shift.numbers"),
    ]:
        with refused("POLICY_TYPE_MISMATCH"):
            getter(key)


@pytest.mark.parametrize("name", BUNDLES)
def test_open_decision_keys_are_labeled(name):
    policy = load_policy(ROOT, name)
    listed = Counter(key for d in policy.open_decisions for key in d.keys)
    if name == LEAGUE:
        # P01-01. OD-20 requires a separate live confirmation of the fixture switch.
        decision = next(d for d in policy.open_decisions if d.id == "OD-20")
        assert decision.keys == ("gridiron.enabled",)
        assert policy.raw("gridiron.enabled").authority == "fixture_default"
        assert listed.pop("gridiron.enabled") == 1
    assert listed == {
        key: 1 for key, entry in policy.values.items() if entry.authority == "open_decision"
    }


@pytest.mark.parametrize("fault", ["duplicate", "unlisted", "wrong_authority", "wrong_exception"])
def test_open_decision_coverage_enforced(sandbox, fault):
    doc = read(LEAGUE)
    decisions = doc["open_decisions"]
    if fault == "duplicate":
        decisions[1]["keys"].extend(decisions[0]["keys"])
    elif fault == "unlisted":
        decisions.pop(0)
    elif fault == "wrong_authority":
        doc["values"]["gridiron.player_cards.enabled"]["authority"] = "fixture_default"
    else:
        doc["values"]["gridiron.enabled"]["authority"] = "owner_decision"
    save(sandbox, LEAGUE, doc)
    with refused():
        load_policy(sandbox, LEAGUE)


@pytest.mark.parametrize("name", BUNDLES)
def test_live_gaps_one_per_open_decision(name):
    gaps = load_policy(ROOT, name).live_gaps()
    decisions = {row["id"]: row["live_effect"] for row in read(name)["open_decisions"]}
    assert len(gaps) == len(decisions)
    assert {gap.code: gap.detail for gap in gaps} == decisions
    for gap in gaps:
        assert gap.scope == "POLICY"
        assert gap.effect == ("INFO" if "INFO)" in decisions[gap.code] else "BLOCKS_EXECUTABLE")


def test_policy_set_reports_each_distinct_decision_once():
    # SO-07. The two DEC-31 details remain distinct in a single combined gap.
    policies = load_policy_set(load_settings({"FOCUS_APP_ROOT": str(ROOT)}))
    gaps = policies.live_gaps()
    by_code = {gap.code: gap for gap in gaps}
    assert len(gaps) == len(by_code) == 24
    assert by_code.keys() == {d["id"] for name in BUNDLES for d in read(name)["open_decisions"]}
    assert all(gap.scope == "POLICY" for gap in gaps)
    assert {gap.code for gap in gaps if gap.effect == "BLOCKS_EXECUTABLE"} == {
        "OD-02",
        "OD-03",
        "OD-04",
        "OD-05",
        "OD-07",
        "OD-08",
        "OD-09",
        "OD-10",
        "OD-13",
        "OD-15",
        "OD-17",
    }
    shared = by_code["DEC-31"]
    assert shared.effect == "INFO"
    grading, gridiron = [
        d["live_effect"]
        for name in (GRADE, LEAGUE)
        for d in read(name)["open_decisions"]
        if d["id"] == "DEC-31"
    ]
    assert shared.detail.index(grading) < shared.detail.index(gridiron)


def test_fixture_policy_set_cannot_start_live():
    settings = load_settings({"FOCUS_APP_ROOT": str(ROOT), "FOCUS_MODE": "live"})
    with refused("POLICY_MODE_MISMATCH"):
        load_policy_set(settings)


def test_engine_constants_are_not_policy_keys():
    constants = ("LONG_WAIT_MINUTES", "LONG_WAIT_FOCUS", "SPECULATION", "RESOURCE_REASONS")
    for name in BUNDLES:
        for key in load_policy(ROOT, name).values:
            assert not key.upper().replace(".", "_").endswith(constants)
    # WB-01. The two cost-of-delay constants are specification-fixed policy inputs.
    plan = load_policy(ROOT, PLAN)
    assert plan.int("economics.cod_step_minutes") == 360
    assert plan.str("economics.cod_decay_table") == "ROUND_EXP_MINUS_I_OVER_4_MILLIONTHS_I_0_TO_58"


def test_owner_values_exact():
    plan = load_policy(ROOT, PLAN)
    grading = load_policy(ROOT, GRADE)
    for bundle, key, value, ref in [
        (plan, "pipeline.pre_shift_budget_minutes", 20, "D-28"),
        (grading, "score.attainment_weight", "0.80", "D-27"),
        (plan, "due.grace_days", 2, "OD-06; D-31"),
        (plan, "economics.cap_policy", "EXPLICIT_ONLY", "D-31"),
    ]:
        entry = bundle.raw(key)
        assert entry.value == value
        assert entry.authority == "owner_decision"
        assert ref in entry.ref
    assert plan.seq("objective.order") == (
        "FEASIBILITY",
        "COMMITMENT_DEFENSE",
        "CONTROLLABLE_COST",
        "NVA_MINUTES",
        "OT_AND_CHURN",
        "SCARCITY_AFFINITY_GATE",
    )


def test_open_decisions_raise_named_live_gaps():
    """P01-20. Exercise admission against a synthetic cut with live gap semantics."""
    from datetime import UTC, datetime

    from focus.contracts.runs import SourceRun
    from focus.data.datasets import CaptureResult
    from focus.data.snapshot_builder import AdmissionContext, admit
    from focus.data.sourcetime import TimezonePolicy
    from focus.ids import digest_id

    cfg = load_settings({})
    policies = load_policy_set(cfg)
    cut = datetime(2026, 10, 26, 10, tzinfo=UTC)
    run = SourceRun(
        digest_id("RUN", (cfg.scope_key, "test")),
        cfg.scope_key,
        "test",
        "LIVE",
        "CAPTURING",
        cut,
        cut,
        None,
        (),
        None,
    )
    master = CaptureResult("master_task_list", "CERTIFIED_EMPTY", captured_at_utc=cut)
    tz = TimezonePolicy.from_settings({"*": "UTC"}, "America/New_York")
    ctx = AdmissionContext(
        run, {master.dataset: master}, policies.planning, policies, cfg, tz, cut, "LIVE"
    )
    gaps = [gap for gap in admit(ctx, steps=()).gaps if gap.scope == "POLICY"]
    assert len(gaps) == 24
    assert {gap.code: gap.detail for gap in gaps} == {
        gap.code: gap.detail for gap in policies.live_gaps()
    }
    assert all(gap.decision_ref == gap.code for gap in gaps)


def test_criticality_cannot_weight_grades(sandbox):
    doc = read(GRADE)
    doc["values"]["criticality.weights_scores"]["value"] = True
    save(sandbox, GRADE, doc)
    with refused("POLICY_VALUE_FORBIDDEN"):
        load_policy(sandbox, GRADE)
