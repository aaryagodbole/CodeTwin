"""Python: syntax trees from `ast`, per-test coverage from pytest + coverage.py dynamic contexts.

This adapter wraps the original evidence code (evidence/static.py, coverage.py, noop.py, weakcheck.py)
unchanged, so results on Python projects are the same as before languages became pluggable.
"""
from __future__ import annotations

import ast
import os
import posixpath
import subprocess
import sys
from pathlib import Path

from ..evidence import coverage, static
from ..evidence.model import FileFacts, TestRun
from ..evidence.noop import classify_source
from ..proc import run_tree
from .base import Language, repo_files, under


def import_roots(root: Path) -> list[str]:
    """Folders that hold top-level Python packages (`backend/src` for `backend/src/shop/__init__.py`), for
    repositories where Python is one part among others and no package list is configured."""
    roots: set[str] = set()
    for f in repo_files(root, (".py",)):
        if f.endswith("__init__.py"):
            pkg = posixpath.dirname(f)
            parent = posixpath.dirname(pkg)
            if not (root / parent / "__init__.py").exists() or parent == "":
                roots.add(parent or ".")
    return sorted(roots) or ["."]


def resolve_deps(files: dict[str, FileFacts], src_root: str, extra_roots: list[str] | None = None) -> None:
    """Fill `deps` from dotted imports: the longest known module prefix of each import (as before). With
    `extra_roots`, a file is also known under its module name relative to each root that contains it."""
    known = {static.module_of(f, src_root): f for f in files}
    for r in extra_roots or []:
        for f in files:
            if r in (".", "") or f.startswith(r.rstrip("/") + "/"):
                known.setdefault(static.module_of(f, r), f)
    for f, facts in files.items():
        deps: list[str] = []
        for imp in facts.imports:
            parts = imp.split(".")
            for k in range(len(parts), 0, -1):
                tgt = known.get(".".join(parts[:k]))
                if tgt:
                    if tgt != f and tgt not in deps:
                        deps.append(tgt)
                    break
        facts.deps = deps


SAMPLE_MARK = "pass  # CodeTwin sample change (undo it on the dashboard)"


def _insertion(text: str, function: str) -> tuple[int, str] | None:
    """Where the sample line goes in a top-level function: (1-based line to insert before, indent). It goes after a
    leading docstring, so the docstring stays the function's `__doc__`. None when the function is not found or its
    body starts on the `def` line."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    lines = text.splitlines()
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or node.name != function:
            continue
        first = node.body[0]
        if first.lineno == node.lineno:
            return None                 # `def f(): return x`: no line of its own to insert before
        row = lines[first.lineno - 1]
        indent = row[: len(row) - len(row.lstrip())]
        is_doc = isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str)
        return ((first.end_lineno or first.lineno) + 1 if is_doc else first.lineno), indent
    return None


def _with_sample(text: str, function: str) -> tuple[str, int] | None:
    """The file text with the sample line added to `function`, and the line it went to. The result is parsed again and
    must hold the `pass` as a statement of that function, so an insertion that would land in a signature or between
    a decorator and its `def` is refused (None) before anything is written. Line endings of the file are kept."""
    spot = _insertion(text, function)
    if spot is None:
        return None
    line, indent = spot
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    if line - 1 >= len(lines) and lines and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += nl                                  # the file ends without a newline right after the docstring
    lines.insert(line - 1, f"{indent}{SAMPLE_MARK}{nl}")
    new = "".join(lines)
    try:
        tree = ast.parse(new)
    except SyntaxError:
        return None
    fn = next((n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == function), None)
    if fn is None or not any(isinstance(s, ast.Pass) and s.lineno == line for s in fn.body):
        return None
    return new, line


class Python(Language):
    name = "python"
    extensions = (".py",)
    uses_packages = True
    mutates_every_function = True
    noop_description = ("semantic no-op (AST unchanged apart from docstrings/comments/formatting): only added or "
                        "changed tests are needed, unless code reads docstrings at run time (__doc__, help(), "
                        "doctest, docstring parsers)")

    copy_ignore = (".git", ".codetwin", "node_modules", "__pycache__", ".venv", "venv", ".tox", "*.pyc")
    link_dirs = ()

    def __init__(self, cfg, spec=None):
        super().__init__(cfg)
        self.spec = spec
        # A configuration with packages is a Python project as before. Without packages (Python as one part of
        # a larger repository), import roots are found from the package folders and tests anywhere.
        self.discovered = not cfg.packages
        self.roots = import_roots(self.root) if self.discovered else [cfg.src_root]

    def _tests_dir_used(self) -> bool:
        td = self.cfg.tests_dir.strip("/")
        return td not in ("", ".") and (self.root / td).is_dir()

    def is_test(self, path: str) -> bool:
        name = path.rsplit("/", 1)[-1]
        if self.discovered and not self._tests_dir_used():
            return name.startswith("test_") or name.endswith("_test.py") or "/tests/" in "/" + path
        return path.startswith(self.cfg.tests_dir.rstrip("/") + "/") or name.startswith("test_")

    def is_source(self, path: str) -> bool:
        return not self.is_test(path) and path.endswith(".py") and under(path, self.cfg.source_dirs) \
            and (bool(self.cfg.source_dirs) or self.discovered)

    def list_tests(self) -> list[str]:
        if self.discovered and not self._tests_dir_used():
            return [f for f in repo_files(self.root, (".py",))
                    if posixpath.basename(f).startswith("test_") or f.endswith("_test.py")]
        d = self.root / self.cfg.tests_dir
        return sorted(p.relative_to(self.root).as_posix() for p in d.rglob("test_*.py")) if d.exists() else []

    def stem(self, path: str) -> str:
        return path.rsplit("/", 1)[-1][:-3]

    def facts(self) -> dict[str, FileFacts]:
        if not self.discovered:
            files = static.snapshot(self.root, self.cfg.src_root, self.cfg.packages,
                                    self.cfg.source_dirs + [self.cfg.tests_dir])
            resolve_deps(files, self.cfg.src_root)
            return files
        dirs = [*self.cfg.source_dirs, self.cfg.tests_dir] if self.cfg.source_dirs else ["."]
        # repo_files skips virtual environments, node_modules and build folders
        files = {f: static.analyse_file(self.root / f, self.root, []) for f in repo_files(self.root, (".py",), dirs)}
        resolve_deps(files, ".", self.roots)
        return files

    def run_suite(self, sha: str, tests: list[str] | None = None, timeout: int = 3600) -> TestRun:
        if not self.discovered:
            return coverage.run_suite(self.root, sha, self.cfg.tests_dir, self.cfg.packages, self.cfg.src_root,
                                      tests, timeout)
        return coverage.run_suite(self.root, sha, self.cfg.tests_dir, [], os.pathsep.join(self.roots),
                                  tests if tests is not None else self.list_tests(), timeout, rootdir=True)

    def _env(self, work: Path) -> dict:
        # no bytecode cache: two mutants of one file can have equal size and mtime, and a stale .pyc would be run
        return dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
                    PYTHONPATH=os.pathsep.join([*(str(work / r) for r in self.roots), os.environ.get("PYTHONPATH", "")]))

    def run_tests(self, work: Path, tests: list[str], timeout: int) -> dict[str, bool | None]:
        res: dict[str, bool | None] = {}
        for t in tests:
            try:
                r = run_tree([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "addopts=",
                                    *([f"--rootdir={work}"] if self.discovered else []), t],
                                   cwd=work, env=self._env(work), capture_output=True, text=True, timeout=timeout)
                res[t] = True if r.returncode == 0 else (False if r.returncode == 1 else None)
            except subprocess.TimeoutExpired:
                res[t] = None
        return res

    def run_all(self, work: Path, tests: list[str], timeout: int, cap: int | None = None) -> bool:
        """One pytest run for all files (faster than one run per file)."""
        try:
            r = run_tree([sys.executable, "-m", "pytest", "-q", *([f"--rootdir={work}"] if self.discovered else []),
                                *tests], cwd=work, env=self._env(work),
                         timeout=timeout if cap is None else min(timeout, cap))
        except subprocess.TimeoutExpired:
            return False
        return r.returncode == 0

    def classify_source(self, old: str, new: str, path: str) -> str:
        return classify_source(old, new)

    def sample_edit(self, text: str, function: str, path: str) -> tuple[str, int] | None:
        return _with_sample(text, function) if path.endswith(".py") else None

    def extreme_mutant(self, text: str, fn: list[int], path: str) -> str | None:
        return _mutate(text, fn[0], fn[2], fn[1])

    def guess_config(self) -> dict:
        from ..config import guess
        return guess(self.root)

    def config_table(self) -> str:
        from ..config_templates import toml_list as _toml_list
        g = self.guess_config()
        return (f'[lang.python]\nsrc_root = "{g["src_root"]}"\npackages = {_toml_list(g["packages"])}\n'
                f'source_dirs = {_toml_list(g["source_dirs"] or ["."])}\ntests_dir = "{g["tests_dir"]}"\n')

    def config_file(self) -> str:
        from ..config_templates import TEMPLATE
        from ..config_templates import toml_list as _toml_list
        g = self.guess_config()
        return TEMPLATE.format(src_root=g["src_root"], packages=_toml_list(g["packages"]),
                               source_dirs=_toml_list(g["source_dirs"]), tests_dir=g["tests_dir"])


def _mutate(src: str, def_start: int, body_first: int, end: int) -> str | None:
    """Replace the body of the function at lines def_start..end with `return None`.

    Uses the AST rather than line numbers alone: for a one-line function (`def f(): return x`) the body
    starts on the `def` line, so the header is kept and only the part after its colon is replaced.
    Returns None when the function cannot be located (the caller reports it as an error).
    """
    lines = src.splitlines(keepends=True)
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None
    fn = next((n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
               and n.body and n.body[0].lineno == body_first and n.lineno >= def_start
               and (n.end_lineno or n.lineno) <= end), None)
    if fn is None:
        return None
    first, stop = fn.body[0], fn.end_lineno or end
    line = lines[first.lineno - 1]
    head = line[: _col_to_char(line, first.col_offset)]
    # `head` is the indentation, or for `def f(): return x` the whole header up to the body
    return "".join(lines[: first.lineno - 1] + [f"{head}return None\n"] + lines[stop:])


def _col_to_char(line: str, col: int) -> int:
    """AST column offsets count UTF-8 bytes; convert to a character index."""
    return len(line.encode("utf-8")[:col].decode("utf-8", errors="ignore"))
