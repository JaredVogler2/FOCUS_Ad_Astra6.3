"""Reproduce synthetic canonical inputs independently of any Gridiron ratings."""

import gzip
import secrets
from collections import Counter
from datetime import date
from fractions import Fraction
from hashlib import sha256

import pytest

from focus.codec import content_sha256, strict_loads
from focus.config import Secret
from focus.data.fixture_store import FixtureStore
from focus.data.history_store import History, _projection, _write_row
from focus.data.plan_store import Plans
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.ids import PersonKey
from focus.performance.score import adherence_weight, attainment_weight
from focus.policy import load_policy
from tools import build_gridiron_demo as generator
from tools import gridiron_seed

SEED = 2601027


@pytest.fixture(scope="module")
def history():
    league = strict_loads((generator.FIXTURE / "demo_league.json").read_bytes())
    demo = generator.Demo(league, SEED, sql=True)
    return demo, demo.generate()


def test_splitmix64_vectors():
    rng = generator.SplitMix64(0)
    assert [rng.next_u64() for _ in range(3)] == [
        0xE220A8397B1DCDAF,
        0x6E789E6AA1B965F4,
        0x06C45D188009454F,
    ]
    assert generator.SplitMix64(-1).next_u64() == generator.SplitMix64(2**64 - 1).next_u64()


def test_demo_history_byte_identical(history):
    demo, expected = history
    directory = generator.FIXTURE / "demo_history"
    assert generator._check(directory, expected)
    assert expected == strict_loads((directory / "manifest.json").read_bytes())
    for name, stream in demo.out.buffers.items():
        encoded = stream.getvalue()
        assert encoded[:3] == b"\x1f\x8b\x08"
        assert encoded[3:8] == bytes(5)  # no filename, no creation timestamp
        assert sha256(gzip.decompress(encoded)).hexdigest() == expected[name + ".jsonl.gz"]


def test_grading_replay_binds_current_inputs_and_preserves_historical_policy(history):
    demo, manifest = history
    pins = strict_loads((generator.ROOT / "evidence/25/grading_replay.json").read_bytes())
    historical = load_policy(generator.ROOT, "grading-demo-v1")
    assert pins[historical.policy_key]["grading_sha"] == historical.semantic_sha
    assert demo.grading.policy_key == "grading-demo-v2"
    assert (attainment_weight(demo.grading), adherence_weight(demo.grading)) == (
        Fraction(3, 5),
        Fraction(2, 5),
    )
    current = pins[demo.grading.policy_key]
    assert current["manifest_sha"] == content_sha256(manifest)
    assert {e.policy_sha for e, _ in demo.out.evaluations} == {current["grading_sha"]}
    assert current["game_headers_sha"] != pins[historical.policy_key]["game_headers_sha"]


def test_history_canonical_and_correction_retained(history):
    demo, _ = history
    assert len(demo.plans) == 12
    records = {}
    previous = {}
    states = Counter()
    for evaluation, evidence in demo.out.evaluations:
        assert content_sha256(evidence) == evaluation.evidence_sha
        shift = evidence["shift"]
        states[evaluation.status] += 1
        assert shift.production_day.isocalendar().week in range(33, 45)
        # SQL's job-sum guard is mirrored here. Steel's negative control
        # belongs to the fixture reader, never to the canonical seed.
        row, jobs = _projection(evaluation, shift, evaluation.knowledge_time_utc)
        result, count = _write_row(records, row, jobs)
        assert count == len(shift.jobs)
        if evaluation.revision == 1:
            assert result == "INSERTED"
        else:
            old = previous[evaluation.series_key]
            assert result == "UPDATED"
            assert evaluation.team == "DEMO-RIV" and shift.production_day == date.fromisocalendar(
                2026, 40, 1
            )
            assert evaluation.supersedes == old.evaluation_id
            assert old.goal_set_sha == evaluation.goal_set_sha
            assert old.knowledge_time_utc < evaluation.knowledge_time_utc
            assert old.components.Cp < evaluation.components.Cp
        if evaluation.status == "neutral":
            assert evaluation.team == "DEMO-TRQ" and shift.production_day.isocalendar().week == 36
        if evaluation.status == "unknown":
            assert evaluation.team == "DEMO-VLT" and shift.production_day.isocalendar().week == 38
        previous[evaluation.series_key] = evaluation
    assert states == {"demonstration": 770, "neutral": 10, "unknown": 1}
    assert len(records["shifts"]) == len(previous) == 780
    assert len(records["jobs"]) == 781


def test_synthetic_memberships(history):
    demo, _ = history
    people = demo.league["people"]
    assert len(people) == 156
    assert Counter(p["franchise"] for p in people if p["decisions"]) == {
        f["code"]: 24 for f in demo.league["franchises"]
    }
    for person in people:
        assert PersonKey("DEMO-GR-" + person["code"], "fixture-demo").id == person["person_id"]
    (transferred,) = (p for p in people if p["transfer"])
    (ended,) = (p for p in people if len(p["decisions"]) == 2)
    assert ended["decisions"][-1] == {"week": 6, "decision": "OPT_OUT"}
    teams = {
        (a["person_id"], a["week"]): a["effective_team"]
        for a in demo.out.tables["SnapshotTeamAuthority"]
    }
    assert teams[transferred["person_id"], 4] == "DEMO-FLT"
    assert teams[transferred["person_id"], 5] == "DEMO-WNG"
    assert len(teams) == len(people) * 12
    for week, (plan, *_) in demo.plans.items():
        goals = [g for g in demo.out.tables["FrozenGoal"] if g.plan_id == plan]
        projection = gridiron_seed._projection(demo, plan, goals)
        assignments = {a["AssignmentId"]: a["Team"] for a in projection["PlanAssignment"]}
        limited = set()
        for member in projection["PlanCrewMember"]:
            team = assignments[member["AssignmentId"]]
            person = member["PersonId"]
            assert teams[person, week] == team
            if team == "DEMO-TRQ" and week == 1:
                limited.add(person)
        if week == 1:
            assert len(limited) == 10


def test_fixture_plan_prerequisites(history, tmp_path):
    demo, _ = history
    store = FixtureStore(tmp_path)
    sources = Sources(store)
    sources.register(demo.planning)
    sources.register(demo.grading)
    gridiron_seed._plan(store, demo, 1, Secret(secrets.token_hex(32)))
    assert Plans(store).head(demo.scope, "EXECUTABLE").plan_id == demo.plans[1][0]
    e, evidence = demo.out.evaluations[0]
    result = History(store).append_evaluation(
        e, 0, evidence, 30, e.knowledge_time_utc, evidence["shift"]
    )
    assert result.appended and result.jobs_inserted == len(evidence["shift"].jobs)


def test_check_detects_drift_without_writing(history, monkeypatch, tmp_path):
    demo, expected = history
    directory = tmp_path / "demo_history"
    directory.mkdir()
    (tmp_path / "demo_league.json").write_bytes((generator.FIXTURE / "demo_league.json").read_bytes())
    for name in {*expected, "manifest.json"}:
        original = generator.FIXTURE / "demo_history" / name
        (directory / name).write_bytes(original.read_bytes())
    monkeypatch.setenv("FOCUS_MODE", "fixture")
    monkeypatch.setattr(generator, "FIXTURE", tmp_path)
    monkeypatch.setattr(generator.Demo, "generate", lambda _: expected)
    assert generator.main(["--seed", str(demo.seed), "--check"]) == 0
    sample = directory / "EvaluateWatermark.jsonl.gz"
    sample.write_bytes(gzip.compress(b"{}\n"))
    before = {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in directory.iterdir()}
    assert generator.main(["--check"]) == 1
    assert {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in directory.iterdir()} == before


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("FOCUS_VERIFY_DB", "shared"),
        ("FOCUS_VERIFY_PORT", "1433"),
        ("FOCUS_CONTRACT_SQL", "0"),
        ("FOCUS_MODE", "live"),
    ],
)
def test_sql_requires_disposable_fixture(monkeypatch, key, bad):
    for name, value in {
        "FOCUS_MODE": "fixture",
        "FOCUS_CONTRACT_SQL": "1",
        "FOCUS_VERIFY_DB": "FOCUS_VERIFY",
        "FOCUS_VERIFY_PORT": "16393",
        "FOCUS_VERIFY_PASSWORD": "test-only",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv(key, bad)
    with pytest.raises(SqlError, match="DISPOSABLE_REPLICA_REQUIRED"):
        generator.main(["--emit-sql-seed"])
