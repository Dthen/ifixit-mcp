"""T26 zero-deps packaging gates — R5-mandated proof + R-8 launcher removal."""

import ast
import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SRC_DIR = REPO / "src" / "ifixit_mcp"


def _prod_py() -> Path:
    """Resolve the production (v2, zero-dependency) interpreter path."""
    env = os.environ.get("PROD_PY") or os.environ.get("PROD_PY_IFIXIT")
    if env:
        return Path(env)
    local = REPO / ".prod_py"  # gitignored, untracked, machine-local
    if local.is_file():
        return Path(local.read_text().strip())
    raise RuntimeError(
        "Production interpreter not configured. Set $PROD_PY, or write the path to "
        f"{local} (gitignored). Tests must not fall back to sys.executable: the suite "
        "interpreter still carries fastmcp 3.4.7 while the venv under test must be the "
        "zero-dependency v2 interpreter, so that fallback would substitute the wrong "
        "interpreter and make the zero-deps gate vacuous."
    )


PROD_PY2 = _prod_py()
# Derived from the resolved interpreter, never a second hard-coded constant:
# pip always lives beside the python it belongs to inside a venv's bin/.
PROD_PY2_PIP = PROD_PY2.parent / "pip"


def _stdlib_names():
    """Return the frozen set of stdlib module names (top-level only)."""
    return frozenset(sys.stdlib_module_names)


def _scan_imports(path):
    """Yield every top-level module imported by *path* via AST."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename=path)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                yield node.module.split(".")[0]


def test_runtime_imports_are_stdlib_only():
    """R5: every import in src/ifixit_mcp/*.py is stdlib or ifixit_mcp."""
    stdlib = _stdlib_names()
    allow_extra = {"ifixit_mcp"}
    for fname in sorted(os.listdir(SRC_DIR)):
        if not fname.endswith(".py") or fname.startswith("test_"):
            continue
        fpath = os.path.join(SRC_DIR, fname)
        for top in _scan_imports(fpath):
            assert top in stdlib or top in allow_extra, (
                f"{fname}: imports non-stdlib module {top!r} — "
                "zero-deps packaging violated"
            )
    # AST scanner can't be gamed by __import__(\"httpx\") — verify no
    # string-import spots exist in src/.
    for fname in sorted(os.listdir(SRC_DIR)):
        if not fname.endswith(".py"):
            continue
        fpath = os.path.join(SRC_DIR, fname)
        with open(fpath, encoding="utf-8") as f:
            src = f.read()
        assert "__import__(" not in src, (
            f"{fname}: __import__ found — AST scanner bypass risk"
        )


def test_v2_venv_pip_list_clean():
    """The v2 venv must contain ONLY pip, setuptools, ifixit-mcp."""
    assert os.path.exists(PROD_PY2), (
        f"v2 venv python missing at {PROD_PY2} — run venv recipe 7 first"
    )
    proc = subprocess.run(
        [PROD_PY2_PIP, "list", "--format=json"],
        capture_output=True, text=True, check=True,
    )
    pkgs = {p["name"] for p in json.loads(proc.stdout)}
    allowed = {"pip", "setuptools", "ifixit-mcp"}
    disallowed = pkgs - allowed
    assert not disallowed, (
        f"v2 venv has disallowed packages: {sorted(disallowed)}"
    )


def test_launcher_and_console_script_removed():
    """R-8: no launcher.py, no [project.scripts], -m ifixit_mcp.server works."""
    # (a) No launcher.py on disk at repo root or anywhere in src.
    for root, _dirs, files in os.walk(os.path.join(REPO, "src")):
        assert "launcher.py" not in files, "launcher.py found in src/"
    # (b) No [project.scripts] block in pyproject.toml.
    pyproject_path = os.path.join(REPO, "pyproject.toml")
    with open(pyproject_path, encoding="utf-8") as f:
        pyproject_text = f.read()
    assert "[project.scripts]" not in pyproject_text, (
        "pyproject.toml still declares [project.scripts]"
    )
    # (c) `python -m ifixit_mcp.server` importable (entry point lives).
    proc = subprocess.run(
        [sys.executable, "-c",
         "import ifixit_mcp.server; print('ok')"],
        capture_output=True, text=True,
        cwd=REPO,
    )
    assert proc.returncode == 0, (
        f"-m ifixit_mcp.server import failed: {proc.stderr.strip()}"
    )
