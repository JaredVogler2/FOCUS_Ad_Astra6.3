"""A91/A101. Isolate the optional game from every manufacturing result."""

import ast
import re
import secrets
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _exercise(runtime, mode):
    """Fresh interpreter, independent runtime. Only the read-only input fixtures are shared."""
    from dataclasses import replace
    from fractions import Fraction
    from functools import partial
    from importlib.util import find_spec
    from itertools import count
    from unittest.mock import patch

    import focus
    from focus.analytics.recognition_worker import reconcile
    from focus.clock import FIXTURE_CLOCK, FixedClock
    from focus.codec import canonical_bytes, strict_loads
    from focus.config import load_settings
    from focus.data.eligibility_cli import eligibility
    from focus.data.recognition_store import RecognitionStore
    from focus.data.snapshot_store import Snapshots
    from focus.engine.max.optimizer.orchestrator import run_plan
    from focus.orchestration import Pipeline
    from focus.performance import history
    from focus.performance.collection import collect_observations
    from focus.performance.evaluation import evaluate_cut
    from focus.performance.registry import load_registry
    from focus.pipeline_source import create_request
    from focus.runtime import build_services
    from tests.integration.test_pipeline_flow import worker
    from tests.integration.test_shift_evaluation import AT, LATER, _late_void

    assert Path(focus.__file__).resolve().parent == Path.cwd() / "focus"
    assert (find_spec("focus.gridiron") is None) == (mode == "removed")
    env = {
        "FOCUS_RUNTIME_DIR": runtime,
        "FOCUS_ROLE": "source",
        "FOCUS_GRIDIRON_ENABLED": "false" if mode == "disabled" else "true",
    }
    cfg = load_settings(env)
    signer = load_settings(
        env
        | {
            "FOCUS_ROLE": "signer",
            "FOCUS_SIGN_KEY_ID": "TEST-a91",
            "FOCUS_SIGN_KEY_REF": "env:A91_FIXTURE_KEY",
            "A91_FIXTURE_KEY": sys.stdin.buffer.read().decode("ascii"),
        }
    )
    assert cfg.scenario_id == "manufacturing_demo" and cfg.gridiron_enabled == (mode != "disabled")
    svc = build_services(cfg, clock=FIXTURE_CLOCK)
    ctx = svc, create_request(svc, "a91", max_moves=0, solver_enabled=False)
    # Elapsed milliseconds are signed inputs to both the source manifest
    # and optimizer receipt. Supply the same clock ticks in all three runs
    # and compare the original payloads, without removing or rewriting fields.
    ticks = count(step=1_000_000).__next__
    with (
        patch("focus.data.acquisition.perf_counter_ns", ticks),
        patch("focus.engine.schedule_cli.run_plan", partial(run_plan, clock=ticks)),
    ):
        for role in (
            "source",
            "app",
            "stager",
            "signer",
            "app",
            "stager",
            "signer",
            "app",
            "retention",
        ):
            settings = signer if role == "signer" else replace(cfg, role=role)
            status = Pipeline(replace(svc, settings=settings), ctx[1]).run_role()
            assert status["status"] == "ok", status
    steps = {s.name: strict_loads(s.receipt) for s in worker(ctx, "app").steps() if s.receipt}
    plans, scope = svc.repositories.plans, cfg.scope_key
    result = {}
    for kind in ("executable", "forecast"):
        check = steps["validate_" + kind]
        stage = steps["stage_readback_" + kind]
        head = plans.head(scope, kind.upper())
        assert head is not None and head.plan_id == steps["sign_accept_" + kind]["plan_id"]
        receipts = [
            plans.validation(scope, key)
            for key in (
                steps["schedule_" + kind]["validation"]["id"],
                check["validation_id"],
                check["detached_validation_id"],
                stage["readback_validation_id"],
            )
        ]
        assert all(r.valid and not r.violations and not r.required_skips for r in receipts)
        result[kind] = {
            "candidate": plans.read_candidate(scope, check["candidate_id"]).decode(),
            "plan": plans.read_stage(scope, stage["stage_id"]).decode(),
            "head": head,
            "validations": receipts,
        }

    sid = steps["acquire_admit"]["snapshot_id"]
    # Include every frozen eligibility input as well as exercising all three
    # certificate decision outcomes through the public explanation path.
    snapshot = Snapshots(plans.store).get_scoped(scope, sid)
    result["qualifications"] = strict_loads(snapshot.payload.raw)["sections"]["qualifications"]
    args = [
        "--snapshot",
        sid,
        "--job",
        "1305/DEMO-1305-ROOT5",
        "--start",
        "2026-10-29T10:00:00Z",
        "--end",
        "2026-10-29T12:00:00Z",
    ]
    with patch("focus.data.eligibility_cli.load_settings", return_value=cfg):
        result["eligibility"] = [
            eligibility(["explain", "--person", p, *args]) for p in ("DEMO-A1-05", "DEMO-A1-08")
        ]
        args[3] = "1306/DEMO-1306-TST6B"
        result["eligibility"].append(eligibility(["explain", "--person", "DEMO-A1-08", *args]))
    assert [r["decision"] for r in result["eligibility"]] == ["allowed", "denied", "unknown"]

    evaluator = worker(ctx, "evaluator", clock=FixedClock(AT)).services
    req = create_request(evaluator, "a91eval", part="evaluate", cutoff=AT)
    assert Pipeline(evaluator, req).run_role()["status"] == "ok"
    store = RecognitionStore(plans.store, role="evaluator")

    def actuals(app):
        awards = store.snapshot(scope)
        rows = history.rows(app)
        assert len(rows) == 3 and awards.events
        return {"evaluations": rows, "recognition": awards}

    result["goals"] = load_registry(evaluator, AT).goals
    result["first"] = actuals(evaluator)
    assert result["first"]["recognition"].xp == {"PROD-A": 48, "PROD-B": Fraction(2, 5)}
    later = replace(evaluator, clock=FixedClock(LATER))
    collect_observations(later, LATER, reader=_late_void(later, Path(runtime) / "void"))
    saved, _ = evaluate_cut(later, LATER)
    assert [s.evaluation.team for s in saved if s.appended] == ["PROD-A"]
    assert reconcile(later, LATER)["events_appended"] == 2
    result["corrected"] = actuals(later)
    assert result["corrected"]["recognition"].xp == {"PROD-A": 0, "PROD-B": Fraction(2, 5)}
    assert load_registry(later, LATER).goals == result["goals"]
    for kind in ("executable", "forecast"):
        assert plans.head(scope, kind.upper()) == result[kind]["head"]
    if mode == "removed":
        assert "focus.gridiron" not in sys.modules
    sys.stdout.buffer.write(canonical_bytes(result))


def test_disable_or_delete_gridiron_changes_nothing(tmp_path):
    removed = tmp_path / "without"
    key = secrets.token_hex(32).encode("ascii")
    for package in ("focus", "tests", "schema", "queries", "sql"):
        shutil.copytree(
            ROOT / package,
            removed / package,
            ignore=shutil.ignore_patterns("gridiron", "__pycache__"),
        )
    fixtures = ROOT / "fixtures"
    for subdir in ("policies", "inputs/manufacturing_demo"):
        shutil.copytree(fixtures / subdir, removed / "fixtures" / subdir)
    assert not (removed / "focus/gridiron").exists()
    # Skip site initialization (a .pth editable install can silently satisfy
    # missing submodules from the original tree). Allow third-party packages.
    code = (
        "import runpy,sys;sys.path.append(sys.argv[1]);"
        "runpy.run_path(sys.argv[2])['_exercise'](*sys.argv[3:])"
    )

    def run(mode):
        return subprocess.run(
            [
                sys.executable,
                "-B",
                "-E",
                "-s",
                "-S",
                "-c",
                code,
                sysconfig.get_path("purelib"),
                str(Path(__file__).resolve()),
                str(tmp_path / mode),
                mode,
            ],
            cwd=removed if mode == "removed" else ROOT,
            stdout=subprocess.PIPE,
            input=key,
            timeout=240,
            check=True,
        ).stdout

    baseline = run("enabled")
    assert baseline and baseline == run("disabled")
    assert baseline == run("removed")


def test_import_boundary(tmp_path):
    from tools.check_imports import gridiron_violations

    assert not gridiron_violations()
    valid = {
        "focus/gridiron/team.py": """
from .contracts import WeekWindow
from focus.performance import score as canonical
from focus.data.repositories import GridironRepository
import focus.codec, focus.domain, fractions
""",
        "focus/cli.py": "def handler():\n    from focus.gridiron import team",
        "focus/orchestration.py": "def step():\n    from .gridiron import team",
        "focus/web/api_gridiron.py": "from ..gridiron import team",
    }
    invalid = {
        "focus/gridiron/ratings.py": """
from focus.performance import score
from focus.performance.score import pooled
from ..analytics import progression
from focus.data import gridiron_store
import requests
__import__('focus.engine')
importlib.import_module(name)
""",
        "focus/engine.py": """
if False:
    import focus.gridiron.ratings as ratings
from focus import gridiron
importlib.import_module("focus.gridiron.team")
__import__('focus.gridiron')
""",
        "focus/web/api.py": "from ..gridiron import team",
        "focus/cli.py": "from focus.gridiron import team",
    }
    for path, content in valid.items():
        file = tmp_path / path
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_text(content, encoding="utf-8")
    assert not gridiron_violations(tmp_path)
    for path, content in invalid.items():
        (tmp_path / path).write_text(content.strip(), encoding="utf-8")
    assert set(gridiron_violations(tmp_path)) == {
        f"gridiron_import:{path}:{n}"
        for path, lines in {
            "focus/gridiron/ratings.py": range(1, 8),
            "focus/engine.py": range(2, 6),
            "focus/web/api.py": (1,),
            "focus/cli.py": (1,),
        }.items()
        for n in lines
    }


_COMPONENTS = frozenset(("B0", "B", "E", "D", "Cp", "U", "Uc", "O", "oos_affected", "credited_minutes"))
_CANONICAL = {
    "pooled",
    "period_reasons",
    "status_and_score",
    "ratios",
    "personal_grade_refusal",
    "round_half_up",
}


def _component_read(node, aliases):
    if isinstance(node, ast.Name):
        return node.id in aliases
    if isinstance(node, ast.Attribute):
        return node.attr in _COMPONENTS
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
        return node.slice.value in _COMPONENTS
    if isinstance(node, ast.Call):
        if (
            isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "canonical"
            and node.func.attr in _CANONICAL
        ):
            return False
        if (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value in _COMPONENTS
        ):
            return True
    return any(_component_read(child, aliases) for child in ast.iter_child_nodes(node))


def _arithmetic(tree):
    for scope in (
        tree,
        *(n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))),
    ):
        nodes = []
        pending = list(scope.body)
        while pending:
            node = pending.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            nodes.append(node)
            pending.extend(ast.iter_child_nodes(node))
        aliases = set(_COMPONENTS)
        for node in sorted(nodes, key=lambda n: getattr(n, "lineno", 0)):
            if (
                isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr))
                and isinstance(node.value, (ast.Name, ast.Attribute, ast.Subscript))
                and _component_read(node.value, aliases)
            ):
                for t in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if isinstance(t, ast.Name):
                        aliases.add(t.id)
            func = getattr(node, "func", None)
            op = getattr(func, "id", getattr(func, "attr", None))
            arithmetic = (
                isinstance(node, (ast.BinOp, ast.AugAssign))
                or op
                in {
                    "sum",
                    "mean",
                    "fmean",
                    "average",
                    "prod",
                    "mul",
                    "truediv",
                    "floordiv",
                    "sub",
                    "divmod",
                }
                or (op == "add" and isinstance(func, ast.Attribute))
                or (op == "Fraction" and len(node.args) + len(node.keywords) > 1)
            )
            if arithmetic and _component_read(node, aliases):
                yield f"{node.lineno}:component arithmetic"


def _banned(text, forbidden):
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", text)
    return not forbidden.isdisjoint(re.findall("[a-z0-9]+", text.casefold()))


def _vocabulary(source, forbidden):
    tree = ast.parse(source)
    yield from _arithmetic(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "focus.performance":
            # Exact syntax/alias is checked by the dependency test.
            continue
        if isinstance(node, ast.alias) and (node.name, node.asname) == ("score", "canonical"):
            continue
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "canonical"
        ):
            if node.attr not in _CANONICAL:
                yield f"{node.lineno}:unknown canonical API"
            continue
        if isinstance(node, ast.Constant) and node.value == "official_employment_grade":
            continue
        for field, value in ast.iter_fields(node):
            if (
                field in {"names", "kwd_attrs"}
                and isinstance(value, list)
                and any(isinstance(k, str) and _banned(k, forbidden) for k in value)
            ):
                yield f"{node.lineno}:identifier"
            if isinstance(value, str) and _banned(value, forbidden):
                yield f"{node.lineno}:forbidden term"
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and re.fullmatch(r"[A-DF][+-]?", node.value)
        ):
            yield f"{node.lineno}:letter band"


def test_gridiron_vocabulary():
    from focus.gridiron.policy import GridironPolicy
    from focus.policy import load_policy

    forbidden = frozenset(GridironPolicy.from_policy(load_policy(ROOT, "gridiron-v1")).forbidden_terms)
    assert forbidden.issuperset({"score", "grade"})
    src = ROOT / "focus"
    api = src / "web/api_gridiron.py"
    files = list((src / "gridiron").rglob("*.py"))
    if api.is_file():
        files.append(api)
    assert files
    for path in files:
        assert not list(_vocabulary(path.read_text(encoding="utf-8"), forbidden)), path
    for path in (src / "web").rglob("*"):
        if path.suffix in {".js", ".css", ".html"} and "gridiron" in str(path.relative_to(src)):
            content = path.read_text(encoding="utf-8")
            assert not _banned(re.sub(r"\bofficial_employment_grade\b", "", content), forbidden), path
    for bad in (
        "def teamScore(): pass",
        "def f(*, league_grade): pass",
        "x = {'team_score': 2}",
        "x = 'Live SCORE!'",
        "x = 'TEAM_GRADE_UNAVAILABLE'",
        "x = 'XPGradeValue'",
        "x = ('A','B','C','D','F')",
        "canonical.formula(pool)",
        "canonical.round_half_up(pool.Cp / pool.D, 1)",
        "sum(item.Uc for item in facts)",
        "x = Fraction(entry['B0'],entry['B'])",
        "x = pool.Cp\nn = pool.D\nr = x / n",
        "total += facts.get('O')",
        "mean((B,E))",
    ):
        assert list(_vocabulary(bad, forbidden)), bad
