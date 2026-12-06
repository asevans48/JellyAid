"""Enforces PLAN.md section 2. Fix failures by moving code, not by editing the allow-lists."""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "disc_extras_namer"
PKG_NAME = "disc_extras_namer"
MAX_LINES = 400

PACKAGE_DIRS = {"", "utils", "core", "services", "discs", "workflow", "ui", "ui/pages",
                "ui/dialogs", "ui/models", "resources"}
TOP_LEVEL_CODE_DIRS = {"disc_extras_namer", "tests", "tools"}
SKIP_DIRS = {".venv", "venv", ".git", "__pycache__", ".pytest_cache", "build", "dist"}

# layer -> package layers it may import
ALLOWED = {
    "utils": set(),
    "core": {"utils"},
    "services": {"core", "utils"},
    "discs": {"core", "utils"},
    "workflow": {"services", "discs", "core", "utils"},
    "ui": {"ui", "workflow", "services", "discs", "core", "utils", "resources"},
    "resources": set(),
}
SPECIAL_IMPORTS = {("discs/ffmpeg_disc.py", "services.media")}
TESTED_LAYERS = ("utils", "core", "services", "discs", "workflow")


def _package_files():
    return [p for p in PKG.rglob("*.py") if not SKIP_DIRS & set(p.parts)]


def _rel(p: Path) -> str:
    return p.relative_to(PKG).as_posix()


def _layer(rel: str) -> str:
    return rel.split("/")[0] if "/" in rel else ""


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.append(node.module)
            names += [f"{node.module}.{a.name}" for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level:
            raise AssertionError(f"{path}: use absolute imports")
    return names


def test_root_has_only_main_py():
    stray = [p.name for p in ROOT.glob("*.py") if p.name != "main.py"]
    assert not stray, f"Only main.py may live at the root: {stray}"
    assert (ROOT / "main.py").exists()


def test_no_python_outside_known_folders():
    bad = []
    for p in ROOT.rglob("*.py"):
        rel = p.relative_to(ROOT)
        if SKIP_DIRS & set(rel.parts) or len(rel.parts) == 1:
            continue
        if rel.parts[0] not in TOP_LEVEL_CODE_DIRS:
            bad.append(str(rel))
    assert not bad, f"Python files outside the planned folders: {bad}"


def test_package_files_in_planned_folders():
    def folder(p: Path) -> str:
        parent = Path(_rel(p)).parent.as_posix()
        return "" if parent == "." else parent

    bad = [_rel(p) for p in _package_files() if folder(p) not in PACKAGE_DIRS]
    assert not bad, f"Package files outside the planned folders: {bad}"


def test_dependency_direction_and_library_rules():
    errors = []
    for path in _package_files():
        rel = _rel(path)
        layer = _layer(rel)
        for name in _imports(path):
            top = name.split(".")[0]
            if top == "PySide6" and layer != "ui" and rel != "app.py":
                errors.append(f"{rel}: only ui/ and app.py may import PySide6")
            if top == "subprocess" and rel != "utils/proc.py":
                errors.append(f"{rel}: only utils/proc.py may import subprocess")
            if top == "httpx" and layer != "services":
                errors.append(f"{rel}: only services/ may import httpx")
            if top != PKG_NAME or name == PKG_NAME:
                continue
            target = name.split(".")[1]
            if rel in ("app.py",):
                continue
            if target not in ALLOWED and not (PKG / f"{target}.py").exists():
                continue  # an attribute of the package __init__ (the version string)
            if rel == "__init__.py" or target == "__init__":
                continue
            target_layer = target if target in ALLOWED else ""
            if (rel, ".".join(name.split(".")[1:3])) in SPECIAL_IMPORTS:
                continue
            if target_layer == layer:
                continue
            if target_layer not in ALLOWED.get(layer, set()):
                errors.append(f"{rel}: {layer or 'root'} may not import {name}")
    assert not errors, "\n".join(sorted(set(errors)))


def test_every_module_has_a_test_file():
    missing = []
    for path in _package_files():
        rel = _rel(path)
        layer = _layer(rel)
        if path.name == "__init__.py" or layer not in TESTED_LAYERS:
            continue
        expected = ROOT / "tests" / layer / f"test_{path.stem}.py"
        if not expected.exists():
            missing.append(str(expected.relative_to(ROOT)))
    if (PKG / "app.py").exists() and not (ROOT / "tests/ui/test_app.py").exists():
        missing.append("tests/ui/test_app.py")
    assert not missing, f"Missing test files: {missing}"


def test_file_length_limit():
    long = [f"{_rel(p)} ({n})" for p in _package_files()
            if (n := len(p.read_text(encoding="utf-8").splitlines())) > MAX_LINES]
    assert not long, f"Files over {MAX_LINES} lines: {long}"
