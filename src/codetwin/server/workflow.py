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
import logging
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path

from ..engine import Engine

SAMPLE_FILE = "sample_change.json"
log = logging.getLogger(__name__)
SAMPLE_MARK = "pass  # CodeTwin sample change (undo it on the dashboard)"
_SELECT_LOCK = threading.Lock()        # one /api/select at a time, so a request reads the decision it just stored
_BUSY = threading.Lock()               # a test run and a sample change never overlap: neither works on a half-changed tree


class Busy(RuntimeError):
    """Another test run or sample change is in progress."""


class _exclusive:
    def __enter__(self) -> None:
        if not _BUSY.acquire(blocking=False):
            raise Busy("another test run or sample change is in progress; wait for it to finish")

    def __exit__(self, *exc: object) -> None:
        _BUSY.release()


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def current_change(eng: Engine) -> dict:
    """The working tree's change against the recorded commit: changed source and test files with line counts."""
    ch = eng.change()
    files = [{"path": f, "status": d.status, "lines": _changed_lines(d), "kind": "source" if eng.is_source(f)
              else "test" if eng.lang.is_test(f) else "other"} for f, d in sorted(ch.diff.items())]
    return {"base": ch.base, "files": files, "sample": sample_state(eng)}


def _changed_lines(d) -> int:
    """Lines changed in one file: the larger of the lines added and the lines removed (a replacement counts once)."""
    if d.hunks:
        return max(sum(h[3] for h in d.hunks), sum(h[1] for h in d.hunks))
    return len(d.new) or len(d.old)


def _write_atomic(file: Path, data: bytes) -> None:
    """Write through a temporary file next to the target: a write that fails half way leaves the target as it was."""
    target = file.resolve()
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".codetwin-")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
        shutil.copymode(target, tmp)
        os.replace(tmp, target)
    finally:
        Path(tmp).unlink(missing_ok=True)


def sample_state(eng: Engine) -> dict | None:
    p = Path(eng.cfg.state_dir) / SAMPLE_FILE
    if not p.is_file():
        return None
    try:
        s = json.loads(p.read_text())
        out = {"path": s["path"], "function": s["function"], "line": s["line"]}
        text = (Path(eng.root) / s["path"]).read_bytes().decode("utf-8", errors="replace")
    except (OSError, ValueError, KeyError, TypeError):
        return None                     # a record cut off by a crash must not break the whole page
    return out if SAMPLE_MARK in text else None     # the person took the line out themselves: nothing to undo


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
        by_line: dict[int, set[str]] = {}                       # line -> tests that ran it, built once per file
        for test, files in run.covered.items():
            for ln in files.get(path, []):
                by_line.setdefault(ln, set()).add(test)
        for name, kind, start, end in ff.symbols:
            if kind not in ("function", "method") or "." in name:
                continue
            n = len(set().union(*(by_line.get(ln, ()) for ln in range(start, end + 1))))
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


def apply_sample(eng: Engine) -> dict:
    with _exclusive():
        return _apply_sample(eng)


def _drop_stale_record(eng: Engine) -> None:
    """Remove a leftover record whose line is gone. One whose file cannot be read now is kept: it is the way back."""
    record = Path(eng.cfg.state_dir) / SAMPLE_FILE
    if not record.is_file():
        return
    try:
        target = Path(eng.root) / json.loads(record.read_text())["path"]
    except (ValueError, KeyError, TypeError):
        record.unlink()                                  # damaged: nothing could be restored from it
        return
    try:
        target.read_bytes()
    except OSError:
        raise ValueError(f"the file of the last sample change ({target.name}) cannot be read; bring it back, "
                         "then undo the sample") from None
    record.unlink()


def _apply_sample(eng: Engine) -> dict:
    """Add one harmless line to a tested Python function. Only on a checkout with no changed source file."""
    if sample_state(eng):
        raise ValueError("a sample change is already applied; undo it first")
    _drop_stale_record(eng)
    if any(eng.is_source(f) for f in eng.change().diff):
        raise ValueError("you already have changed source files: check your own change instead")
    for _, path, function in _targets(eng):
        file = Path(eng.root) / path
        try:
            text = file.read_bytes().decode("utf-8")             # bytes, not read_text: CRLF files stay CRLF
        except (OSError, UnicodeDecodeError):
            continue                                             # a file that is not UTF-8 is not a candidate
        made = _with_sample(text, function)
        if made is None:
            continue
        new, line = made
        state = {"path": path, "function": function, "line": line, "before": text, "after_sha": _sha(new)}
        state_file = Path(eng.cfg.state_dir) / SAMPLE_FILE
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps(state))               # the way back is saved before the source changes
        try:
            _write_atomic(file, new.encode("utf-8"))
        except Exception:
            state_file.unlink(missing_ok=True)                   # no undo record without a changed source
            raise
        return {"path": path, "function": function, "line": line}
    raise ValueError("no Python function that a recorded test runs was found (the sample change works on Python "
                     "projects only); run `codetwin record` first")


def undo_sample(eng: Engine) -> dict:
    with _exclusive():
        return _undo_sample(eng)


def _undo_sample(eng: Engine) -> dict:
    """Restore the file the sample changed, only if nobody edited it since (never discards other work)."""
    p = Path(eng.cfg.state_dir) / SAMPLE_FILE
    if not p.is_file():
        raise ValueError("no sample change to undo")
    try:
        s = json.loads(p.read_text())
        file = Path(eng.root) / s["path"]
        before, after_sha = s["before"], s["after_sha"]
        if not isinstance(before, str) or not isinstance(after_sha, str):
            raise TypeError("sample record has the wrong shape")
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError(f"the sample record {SAMPLE_FILE} cannot be read; take the line '{SAMPLE_MARK}' out by hand "
                         "and delete the record") from None
    if file.is_file() and SAMPLE_MARK not in file.read_bytes().decode("utf-8", errors="replace"):
        p.unlink()                      # the person already took the sample line out (git checkout, editor undo)
        return {"path": s["path"]}
    if not file.is_file() or _sha(file.read_bytes().decode("utf-8", errors="replace")) != after_sha:
        raise ValueError(f"{s['path']} was edited after the sample change; undo it yourself (remove the line "
                         f"'{SAMPLE_MARK}')")
    _write_atomic(file, before.encode("utf-8"))
    p.unlink()
    return {"path": s["path"]}


def select_for_change(eng: Engine) -> dict:
    """`codetwin select` for the current change (stored like the CLI's), with the numbers a person reads.
    `id` is the decision this call stored; it is None when the call stored none (nothing to judge), never an older one."""
    with _exclusive(), _SELECT_LOCK:         # never on a tree a sample change or a test run is half way through
        before = (eng.store.last_decision() or {}).get("id")
        d = eng.select()
        last = eng.store.last_decision() or {}
    stored = last.get("id") is not None and last.get("id") != before
    out = d.to_dict()
    out["id"] = last["id"] if stored else None
    candidates = eng.change().tests                      # every test the decision could choose, whatever was stored
    out["total"] = len(candidates)
    run = eng.store.get_run(eng.store.latest_run_sha() or "")
    dur = run.durations if run else {}
    out["seconds_selected"] = round(sum(dur.get(t, 0.0) for t in d.selected), 3)
    out["seconds_all"] = round(sum(dur.get(t, 0.0) for t in candidates), 3)
    return out


RUN_DEADLINE = 1800     # seconds for one /api/run request in all; files not reached are reported as not run


def _status(ok: bool, elapsed: float, limit: float) -> str:
    """passed, failed or timeout. `run_all` returns a bool, and a file that hit its time limit ran for all of it.
    The limit may be shorter than the usual one, when little of RUN_DEADLINE is left."""
    return "passed" if ok else "timeout" if elapsed >= limit else "failed"


def run_tests(eng: Engine, tests: list[str], timeout: int = 600) -> dict:
    with _exclusive():
        return _run_tests(eng, tests, timeout)


def _run_tests(eng: Engine, tests: list[str], timeout: int) -> dict:
    """Run test files that CodeTwin knows (never an arbitrary path or command) with the project's runner and its own
    options, as `codetwin run` does (one file at a time through `run_all`; the mutation helper `run_tests` clears the
    options). Each file has a status (passed, failed, timeout, not_run); files left when RUN_DEADLINE is used up are
    not run, and `complete` says whether every file was reached."""
    base = eng.store.latest_run_sha()
    run = eng.store.get_run(base) if base else None
    known = {k: k for k in set(eng.tests_now()) | (set(run.durations) if run else set())}
    unknown = [t for t in tests if t not in known]
    if unknown:
        raise ValueError(f"not a test file of this project: {', '.join(unknown[:3])}")
    tests = [known[t] for t in tests]           # from here on, only the project's own strings reach the file system
    missing = [t for t in tests if not (Path(eng.root) / t).exists()]       # recorded at the base, gone from the tree now
    if missing and len(missing) == len(set(tests)):
        raise ValueError(f"not in the working tree any more (deleted or renamed): {', '.join(missing[:3])}")
    start = time.monotonic()
    results: list[dict[str, str | bool | None]] = []
    for t in dict.fromkeys(tests):
        if t in missing:
            results.append({"test": t, "status": "missing", "passed": None})
            continue
        left = RUN_DEADLINE - (time.monotonic() - start)
        if left <= 0:
            results.append({"test": t, "status": "not_run", "passed": None})
            continue
        limit = min(timeout, max(1, int(left)))
        began = time.monotonic()
        try:
            ok = eng.lang.run_all(Path(eng.root), [t], limit)
        except Exception as e:           # the runner itself broke
            if not results:
                raise RuntimeError(f"the test runner could not run {t}: {e}") from e       # nothing ran: say why (400)
            log.exception("the test runner failed on %s", t)             # the detail stays on this machine's terminal
            results.append({"test": t, "status": "failed", "passed": False})   # keep what ran
            for rest in list(dict.fromkeys(tests))[len(results):]:
                results.append({"test": rest, "status": "not_run", "passed": None})
            break
        status = _status(ok, time.monotonic() - began, limit)
        results.append({"test": t, "status": status, "passed": ok})
    seconds = time.monotonic() - start
    complete = all(r["status"] not in ("not_run", "missing") for r in results)
    return {"results": results, "seconds": round(seconds, 2), "complete": complete,
            "passed": complete and all(r["status"] == "passed" for r in results),
            "full_suite_seconds": run.wall if run else None}
