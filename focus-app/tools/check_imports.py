"""Exercise all package imports and the Flask factory in a fresh CPython process."""

import _signal
import _thread
import ast
import importlib
import importlib.util
import json
import os
import pkgutil
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGETS = ("focus", "app", "focus.cli")
LAZY = {"pyodbc", "pymssql", "teradatasql", "ortools", "playwright", "httpx", "requests", "aiohttp"}
# Flask, Werkzeug, Jinja and their runtime dependencies (including Windows).
WEB = {"flask", "werkzeug", "jinja2", "blinker", "click", "itsdangerous", "markupsafe", "colorama"}
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
BLOCKED_EVENTS = {
    "os.mkdir",
    "os.rename",
    "os.remove",
    "os.rmdir",
    "os.truncate",
    "os.link",
    "os.symlink",
    "os.chmod",
    "os.utime",
    "os.chown",
    "os.chdir",
    "os.system",
    "os.fork",
    "os.forkpty",
    "os.exec",
    "os.posix_spawn",
    "os.spawn",
    "os.startfile",
    "subprocess.Popen",
    "sqlite3.connect",
}


def allowed_origin(name: str, paths: dict[str, str]) -> bool:
    package = name.partition(".")[0]
    spec = getattr(sys.modules.get(name), "__spec__", None)
    origin = getattr(spec, "origin", None)
    if origin in {"built-in", "frozen"}:
        return package in sys.stdlib_module_names
    if package in WEB:
        if not {"flask", "werkzeug", "jinja2"}.intersection(sys.modules):
            return False
        # flask.sansio is a namespace package with no __file__.
        locations = [origin] if origin else getattr(spec, "submodule_search_locations", None)
        return bool(locations) and all(
            any(
                Path(source).resolve().is_relative_to(Path(paths[key]).resolve() / package)
                for key in ("purelib", "platlib")
            )
            for source in locations
        )
    if not origin:
        return False
    source = Path(origin).resolve()
    if package == "focus":
        return source.is_relative_to(ROOT / "focus")
    if name == "app":
        return source == ROOT / "app.py"
    if package in sys.stdlib_module_names:
        return (
            any(
                source.is_relative_to(path)
                for path in (
                    Path(paths["stdlib"]).resolve(),
                    Path(paths["platstdlib"]).resolve(),
                    Path(sys.base_prefix, "DLLs").resolve(),
                )
            )
            and "site-packages" not in source.parts
        )
    return False


def probe() -> None:
    """Install irreversible hooks only in the disposable child."""
    paths = sysconfig.get_paths()
    before = set(sys.modules)
    original_path = sys.path
    entries = sys.path.copy()
    violations = {f"already_imported:{name}" for name in TARGETS if name in before}
    read_roots = (
        ROOT / "focus",
        ROOT / "__pycache__",
        ROOT / "fixtures" / "policies",
        Path(sys.base_prefix, "DLLs").resolve(),
        *(Path(paths[key]).resolve() for key in ("purelib", "platlib", "stdlib", "platstdlib")),
    )

    def deny(reason: str) -> None:
        # Retain attempts even if imported code catches PermissionError/ImportError.
        violations.add(reason)
        raise PermissionError(reason)

    class LazyGuard:
        def find_spec(self, fullname, path, target=None) -> None:
            package = fullname.partition(".")[0]
            if package in LAZY:
                violations.add(f"eager_import:{package}")
                raise ImportError(package)

    def audit(event, args):
        if event == "open":
            filename, _, flags = args
            if flags & WRITE_FLAGS:
                deny("file_write")
            if not isinstance(filename, int):
                source = Path(os.fsdecode(filename)).resolve()
                if source != ROOT / "app.py" and not any(
                    source.is_relative_to(root) for root in read_roots
                ):
                    deny("external_read")
        if event in BLOCKED_EVENTS or event.startswith("socket."):
            deny(event)

    def profile(frame, event, arg):
        if event == "c_call" and arg in (_thread.start_new_thread, _thread.start_new):
            deny("thread_start")
        if event == "c_call" and arg is _signal.signal:
            deny("signal_handler")
        if sys.path is not original_path or sys.path != entries:
            deny("sys.path")

    sys.meta_path.insert(0, LazyGuard())
    sys.addaudithook(audit)
    sys.setprofile(profile)
    modules = []
    factory_checked = False
    try:
        for name in TARGETS:
            importlib.import_module(name)
        for info in pkgutil.walk_packages(sys.modules["focus"].__path__, "focus."):
            name = info.name
            importlib.import_module(name)
            modules.append(name)
        name = "focus.web.app.create_app"
        importlib.import_module("focus.web.app").create_app()
        factory_checked = True
    except (ImportError, OSError, RuntimeError, SyntaxError, SystemExit, ValueError) as exc:
        # Do not echo exception details, connection strings or application output.
        if not violations:
            violations.add(f"import_failed:{name}:{type(exc).__name__}")
    finally:
        sys.setprofile(None)

    for name in sys.modules.keys() - before:
        if not allowed_origin(name, paths):
            violations.add(f"unexpected_module:{name}")
    for name in LAZY & sys.modules.keys():
        violations.add(f"eager_import:{name}")
    print(
        json.dumps(
            {"violations": sorted(violations), "modules": modules, "factory_checked": factory_checked}
        )
    )


def _imports(tree, package):
    """Resolve absolute, relative and literal dynamic imports without loading code."""
    loaders = {"__import__", "import_module"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name in loaders and alias.asname:
                    loaders.add(alias.asname)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node, alias.name
        elif isinstance(node, ast.ImportFrom):
            relative = "." * node.level + (node.module or "")
            base = importlib.util.resolve_name(relative, package)
            for alias in node.names:
                if (
                    base == "focus.performance"
                    and (alias.name, alias.asname) == ("score", "canonical")
                    and not node.level
                ):
                    yield node, "canonical"
                else:
                    yield node, base + "." + alias.name
        elif isinstance(node, ast.Call):
            target = node.func
            if getattr(target, "id", getattr(target, "attr", None)) not in loaders:
                continue
            name = (
                node.args[0]
                if node.args
                else next((k.value for k in node.keywords if k.arg == "name"), None)
            )
            if isinstance(name, ast.Constant) and isinstance(name.value, str):
                base = package
                if (
                    len(node.args) > 1
                    and isinstance(node.args[1], ast.Constant)
                    and isinstance(node.args[1].value, str)
                ):
                    base = node.args[1].value
                yield node, importlib.util.resolve_name(name.value, base)
            else:
                yield node, ""


def gridiron_violations(root=ROOT):
    """C61. Enforce the optional dependency boundary even for never-taken branches."""
    violations = set()
    for path in sorted((root / "focus").rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        internal = rel.startswith("focus/gridiron/")
        source = path.read_text(encoding="utf-8")
        if not internal and not any(x in source for x in ("gridiron", "__import__", "import_module")):
            continue
        tree = ast.parse(source)
        package = ".".join(path.parent.relative_to(root).parts)
        lazy = set()
        if rel in {"focus/cli.py", "focus/orchestration.py"}:
            for fn in ast.walk(tree):
                if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    lazy.update(n for body in fn.body for n in ast.walk(body))
        try:
            for node, name in _imports(tree, package):
                game = name == "focus.gridiron" or name.startswith("focus.gridiron.")
                if internal:
                    if game or name.partition(".")[0] in sys.stdlib_module_names:
                        continue
                    if (
                        name == "canonical"
                        and isinstance(node, ast.ImportFrom)
                        and node.module == "focus.performance"
                    ):
                        continue
                    if any(
                        name == p or name.startswith(p + ".")
                        for p in ("focus.domain", "focus.codec", "focus.data.repositories")
                    ):
                        continue
                elif (name and not game) or node in lazy or rel == "focus/web/api_gridiron.py":
                    continue
                violations.add(f"gridiron_import:{rel}:{node.lineno}")
        except ImportError:
            violations.add(f"gridiron_import:{rel}:relative")
    return sorted(violations)


def check() -> dict:
    import subprocess

    # -B suppresses the interpreter's own bytecode writes. -E/-s keep user
    # PYTHONPATH and user-site packages from replacing the checked application.
    code = "import runpy; runpy.run_path('tools/check_imports.py')['probe']()"
    try:
        child = subprocess.run(
            [sys.executable, "-B", "-E", "-s", "-X", "importtime", "-c", code],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=30,
            check=True,
        )
        report = json.loads(child.stdout)
        if (
            isinstance(report, dict)
            and isinstance(report.get("violations"), list)
            and (report["violations"] or report.get("factory_checked") is True)
        ):
            report["violations"].extend(gridiron_violations())
            return report
    except (OSError, subprocess.SubprocessError, ValueError, SyntaxError):
        pass
    return {"violations": ["probe_failed"]}


def main() -> int:
    report = check() if len(sys.argv) == 1 else {"violations": ["unexpected_arguments"]}
    result = {
        "schema_version": 1,
        "command": "check_imports",
        "status": "error" if report["violations"] else "ok",
        "targets": TARGETS,
        **report,
    }
    print(json.dumps(result, sort_keys=True))
    return int(bool(report["violations"]))


if __name__ == "__main__":
    raise SystemExit(main())
