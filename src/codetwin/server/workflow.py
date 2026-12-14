"""The "Check my change" flow behind the dashboard: see the change, get the tests to run, run them.

Same operations as the CLI (`git diff` against the recorded commit, `codetwin select`, `codetwin run`), plus a
sample change for demos on a clean checkout: one `pass` line added to a Python function that a recorded test runs
(after its docstring, so `__doc__` does not change), which `undo_sample` removes again only if the file is still
exactly as the sample left it. The sample works on Python projects only; the mark is Python syntax.
"""
from __future__ import annotations

import ast
import hashlib
import json
import threading
import time
from pathlib import Path

from ..engine import Engine

SAMPLE_FILE = "sample_change.json"
SAMPLE_MARK = "pass  # CodeTwin sample change (undo it on the dashboard)"
_SELECT_LOCK = threading.Lock()        # one /api/select at a time, so a request reads the decision it just stored


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def current_change(eng: Engine) -> dict:
    """The working tree's change against the recorded commit: changed source and test files with line counts."""
    ch = eng.change()
    files = [{"path": f, "status": d.status, "lines": len(d.new) or len(d.old), "kind": "source" if eng.is_source(f)
              else "test" if eng.lang.is_test(f) else "other"} for f, d in sorted(ch.diff.items())]
    return {"base": ch.base, "files": files, "sample": sample_state(eng)}


def sample_state(eng: Engine) -> dict | None:
    p = Path(eng.cfg.state_dir) / SAMPLE_FILE
    if not p.is_file():
        return None
    s = json.loads(p.read_text())
    return {"path": s["path"], "function": s["function"], "line": s["line"]}


def _targets(eng: Engine) -> list[tuple[int, str, str]]:
    """Python functions some recorded test runs, those that few tests run first (so the selection is small):
    (tests that run it, file, function)."""
    base = eng.store.latest_run_sha()
    run = eng.store.get_run(base) if base else None
    if run is None:
        return []
    facts = eng.facts_now()
    found: list[tuple[int, str, str]] = []
    for path, ff in sorted(facts.items()):
        if not path.endswith(".py") or not eng.is_source(path) or ff.dynamic or ff.dyn_lines:
            continue                    # a file with calls CodeTwin cannot follow would make the demo abstain
        for name, kind, start, end in ff.symbols:
            if kind not in ("function", "method") or "." in name:
                continue
            span = set(range(start, end + 1))
            n = sum(1 for files in run.covered.values() if span & set(files.get(path, [])))
            if n:
                found.append((n, path, name))
    return sorted(found)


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


def apply_sample(eng: Engine) -> dict:
    """Add one harmless line to a tested Python function. Only on a checkout with no changed source file."""
    if sample_state(eng):
        raise ValueError("a sample change is already applied; undo it first")
    if any(eng.is_source(f) for f in eng.change().diff):
        raise ValueError("you already have changed source files: check your own change instead")
    for _, path, function in _targets(eng):
        file = Path(eng.root) / path
        text = file.read_text(encoding="utf-8")
        spot = _insertion(text, function)
        if spot is None:
            continue
        line, indent = spot
        lines = text.splitlines(keepends=True)
        lines.insert(line - 1, f"{indent}{SAMPLE_MARK}\n")
        new = "".join(lines)
        file.write_text(new, encoding="utf-8")
        state = {"path": path, "function": function, "line": line, "before": text, "after_sha": _sha(new)}
        Path(eng.cfg.state_dir).mkdir(parents=True, exist_ok=True)
        (Path(eng.cfg.state_dir) / SAMPLE_FILE).write_text(json.dumps(state))
        return {"path": path, "function": function, "line": line}
    raise ValueError("no Python function that a recorded test runs was found (the sample change works on Python "
                     "projects only); run `codetwin record` first")


def undo_sample(eng: Engine) -> dict:
    """Restore the file the sample changed, only if nobody edited it since (never discards other work)."""
    p = Path(eng.cfg.state_dir) / SAMPLE_FILE
    if not p.is_file():
        raise ValueError("no sample change to undo")
    s = json.loads(p.read_text())
    file = Path(eng.root) / s["path"]
    if not file.is_file() or _sha(file.read_text(encoding="utf-8")) != s["after_sha"]:
        raise ValueError(f"{s['path']} was edited after the sample change; undo it yourself (remove the line "
                         f"'{SAMPLE_MARK}')")
    file.write_text(s["before"], encoding="utf-8")
    p.unlink()
    return {"path": s["path"]}


def select_for_change(eng: Engine) -> dict:
    """`codetwin select` for the current change (stored like the CLI's), with the numbers a person reads.
    `id` is the decision this call stored; it is None when the call stored none (nothing to judge), never an older one."""
    with _SELECT_LOCK:
        before = (eng.store.last_decision() or {}).get("id")
        d = eng.select()
        last = eng.store.last_decision() or {}
    stored = last.get("id") is not None and last.get("id") != before
    out = d.to_dict()
    out["id"] = last["id"] if stored else None
    candidates = (sorted((last.get("scores") or {}).keys()) if stored else []) or sorted(d.selected)
    out["total"] = len(candidates)
    run = eng.store.get_run(eng.store.latest_run_sha() or "")
    dur = run.durations if run else {}
    out["seconds_selected"] = round(sum(dur.get(t, 0.0) for t in d.selected), 3)
    out["seconds_all"] = round(sum(dur.get(t, 0.0) for t in candidates), 3)
    return out


def run_tests(eng: Engine, tests: list[str], timeout: int = 600) -> dict:
    """Run test files that CodeTwin knows (never an arbitrary path or command) with the project's runner and its own
    options, as `codetwin run` does (`run_each`; the mutation helper `run_tests` clears the options)."""
    base = eng.store.latest_run_sha()
    run = eng.store.get_run(base) if base else None
    known = set(eng.tests_now()) | (set(run.durations) if run else set())
    unknown = [t for t in tests if t not in known]
    if unknown:
        raise ValueError(f"not a test file of this project: {', '.join(unknown[:3])}")
    start = time.monotonic()
    results = eng.lang.run_each(Path(eng.root), list(dict.fromkeys(tests)), timeout)
    seconds = time.monotonic() - start
    return {"results": [{"test": t, "passed": ok} for t, ok in results.items()], "seconds": round(seconds, 2),
            "passed": all(ok is True for ok in results.values()), "full_suite_seconds": run.wall if run else None}
