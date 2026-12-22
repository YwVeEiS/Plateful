"""Direction of the imports between the backend modules (code audit E2), see app/hooks.py:

    infrastructure (config, db, auth, settings_schema, live, hooks, net, background)
    ←  engine/, printers/ (adapters, manager)  ←  services
    ←  printing, importer, dispatch, orders, printers/api, main

No module-level import cycles, no imports of app modules inside functions (they hid the cycles), engine and
printers don't import services, services don't import the top layer. A module that has to react to one above
it uses a hook (app/hooks.py) or a callback it is given.
"""

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
INFRA = {
    "app",
    "app.config",
    "app.db",
    "app.auth",
    "app.settings_schema",
    "app.live",
    "app.hooks",
    "app.net",
    "app.background",
}
TOP = {"app.printing", "app.importer", "app.dispatch", "app.orders", "app.printers.api", "app.main"}


def _name(path: Path) -> str:
    parts = list(path.relative_to(APP.parent).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


MODULES = {_name(p): p for p in APP.rglob("*.py") if "migrations" not in p.parts}


def _target(mod: str, node: ast.ImportFrom, alias: str) -> str | None:
    if not node.level:
        base = node.module or ""
        if not base.startswith("app"):
            return None
    else:
        pkg = mod.split(".") if MODULES[mod].name == "__init__.py" else mod.split(".")[:-1]
        pkg = pkg[: len(pkg) - (node.level - 1)]
        base = ".".join(pkg + ([node.module] if node.module else []))
    if f"{base}.{alias}" in MODULES:
        return f"{base}.{alias}"
    return base if base in MODULES else None


def _imports() -> tuple[dict[str, set[str]], list[str]]:
    """Module-level imports of app modules per module, and the app imports found inside functions."""
    graph: dict[str, set[str]] = {m: set() for m in MODULES}
    inside: list[str] = []
    for mod, path in MODULES.items():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        in_func = {
            id(n) for f in ast.walk(tree) if isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef) for n in ast.walk(f)
        }
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom):
                continue
            for a in node.names:
                t = _target(mod, node, a.name)
                if not t or t == mod:
                    continue
                if id(node) in in_func:
                    inside.append(f"{mod}:{node.lineno} → {t}")
                else:
                    graph[mod].add(t)
    return graph, inside


def _layer(mod: str) -> int:
    if mod in INFRA:
        return 0
    if mod in TOP or mod.startswith("app.printing."):
        return 3
    if mod.startswith(("app.engine.", "app.printers.")):
        return 1
    return 2


def test_no_app_imports_inside_functions():
    assert _imports()[1] == []


def test_imports_point_down():
    graph, _ = _imports()
    wrong = [f"{m} → {t}" for m, ts in graph.items() for t in ts if _layer(t) > _layer(m)]
    assert wrong == []


def test_no_import_cycles():
    graph, _ = _imports()
    state: dict[str, int] = {}
    cycles = []

    def visit(m: str, path: list[str]) -> None:
        state[m] = 1
        for t in sorted(graph[m]):
            if state.get(t) == 1:
                cycles.append(" → ".join(path[path.index(t) :] + [t]))
            elif not state.get(t):
                visit(t, path + [t])
        state[m] = 2

    for m in sorted(graph):
        if not state.get(m):
            visit(m, [m])
    assert cycles == []
