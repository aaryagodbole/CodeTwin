"""The "Check my change" flow behind the dashboard: see the change, get the tests to run, run them.

Same operations as the CLI (`git diff` against the recorded commit, `codetwin select`, `codetwin run`), plus a
sample change for demos on a clean checkout: one `pass` line added to a function that a recorded test runs, which
`undo_sample` removes again only if the file is still exactly as the sample left it.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from ..engine import Engine

SAMPLE_FILE = "sample_change.json"
SAMPLE_MARK = "pass  # CodeTwin sample change (undo it on the dashboard)"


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


def _target(eng: Engine) -> tuple[str, str, int] | None:
    """A function some recorded test runs, preferring one that few tests run (so the selection is small):
    (file, function, first body line)."""
    base = eng.store.latest_run_sha()
    run = eng.store.get_run(base) if base else None
    if run is None:
        return None
    facts = eng.facts_now()
    best: tuple[int, str, str, int] | None = None
    for path, ff in sorted(facts.items()):
        if not eng.is_source(path) or ff.dynamic or ff.dyn_lines:
            continue                    # a file with calls CodeTwin cannot follow would make the demo abstain
        body = {d[0]: d[2] for d in ff.defs}                       # def start line -> first body line
        for name, kind, start, end in ff.symbols:
            if kind not in ("function", "method") or "." in name or start not in body:
                continue
            span = set(range(start, end + 1))
            n = sum(1 for files in run.covered.values() if span & set(files.get(path, [])))
            if n and (best is None or n < best[0]):
                best = (n, path, name, body[start])
    return None if best is None else (best[1], best[2], best[3])


def apply_sample(eng: Engine) -> dict:
    """Add one harmless line to a tested function. Only on a checkout with no changed source file."""
    if sample_state(eng):
        raise ValueError("a sample change is already applied; undo it first")
    if any(eng.is_source(f) for f in eng.change().diff):
        raise ValueError("you already have changed source files: check your own change instead")
    target = _target(eng)
    if target is None:
        raise ValueError("no function that a recorded test runs was found; run `codetwin record` first")
    path, function, line = target
    file = Path(eng.root) / path
    text = file.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    indent = lines[line - 1][: len(lines[line - 1]) - len(lines[line - 1].lstrip())]
    lines.insert(line - 1, f"{indent}{SAMPLE_MARK}\n")
    new = "".join(lines)
    file.write_text(new, encoding="utf-8")
    state = {"path": path, "function": function, "line": line, "before": text, "after_sha": _sha(new)}
    Path(eng.cfg.state_dir).mkdir(parents=True, exist_ok=True)
    (Path(eng.cfg.state_dir) / SAMPLE_FILE).write_text(json.dumps(state))
    return {"path": path, "function": function, "line": line}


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
    """`codetwin select` for the current change (stored like the CLI's), with the numbers a person reads."""
    d = eng.select()
    out = d.to_dict()
    last = eng.store.last_decision() or {}
    out["id"] = last.get("id")
    candidates = sorted((last.get("scores") or {}).keys()) or sorted(d.selected)
    out["total"] = len(candidates)
    run = eng.store.get_run(eng.store.latest_run_sha() or "")
    dur = run.durations if run else {}
    out["seconds_selected"] = round(sum(dur.get(t, 0.0) for t in d.selected), 3)
    out["seconds_all"] = round(sum(dur.get(t, 0.0) for t in candidates), 3)
    return out


def run_tests(eng: Engine, tests: list[str], timeout: int = 600) -> dict:
    """Run test files that CodeTwin knows (never an arbitrary path or command) with the project's runner."""
    base = eng.store.latest_run_sha()
    run = eng.store.get_run(base) if base else None
    known = set(eng.tests_now()) | (set(run.durations) if run else set())
    unknown = [t for t in tests if t not in known]
    if unknown:
        raise ValueError(f"not a test file of this project: {', '.join(unknown[:3])}")
    start = time.monotonic()
    results = eng.lang.run_tests(Path(eng.root), list(dict.fromkeys(tests)), timeout)
    seconds = time.monotonic() - start
    return {"results": [{"test": t, "passed": ok} for t, ok in results.items()], "seconds": round(seconds, 2),
            "passed": all(ok is True for ok in results.values()), "full_suite_seconds": run.wall if run else None}
