import re
from pathlib import Path

from ..evidence.weakcheck import changed_functions, run_checks
from ._util import engine, print_json

NAME, HELP, ORDER = "weakcheck", "find changed functions that tests execute but do not check (extreme mutation)", 35


def add_arguments(p) -> None:
    p.add_argument("--base", help="recorded commit to compare with (default: latest recorded)")
    p.add_argument("--timeout", type=int, default=300, help="seconds per test run")
    p.add_argument("--json", action="store_true", help="machine-readable output")


_DEF = re.compile(r"\b(?:def|func|fn|function|fun|sub)\s+([A-Za-z_][\w.]*)|([A-Za-z_]\w*)\s*\([^;]*\)\s*\{")


def _name(root, file: str, start: int, end: int) -> str | None:
    """The function's name, for people reading the result (the check itself works on line ranges)."""
    try:
        lines = (Path(root) / file).read_text(encoding="utf-8", errors="replace").splitlines()[start - 1:end]
    except OSError:
        return None
    for line in lines:
        m = _DEF.search(line)
        if m:
            return m.group(1) or m.group(2)
    return None


def check_weak(eng, base: str | None = None, timeout: int = 300) -> dict:
    """Extreme-mutation check of the functions changed since `base` (default: latest recorded run).
    Runs the tests that execute each function against a mutant; stores nothing. Used by the CLI and the API."""
    base = base or eng.store.latest_run_sha()
    if not base:
        raise RuntimeError("no recorded run yet; run `codetwin record` first")
    prev = eng.store.get_run(base)
    if prev is None:
        raise RuntimeError(f"no recorded run for {base}; run `codetwin record` at that commit first")
    diff = eng.changed(base)
    now = eng.facts_now()
    checks = changed_functions(diff, prev, eng.store.get_static(base), now, eng.is_source)
    run_checks(eng.root, eng.cfg.src_root, checks, now, timeout, eng.lang)
    res = [{"file": c.file, "line": c.start, "end": c.end, "name": _name(eng.root, c.file, c.start, c.end),
            "status": c.status, "tests": c.tests, "killers": c.killers, "baseline_failures": c.baseline_failures}
           for c in checks]
    return {"base": base, "functions": res, "unchecked": sum(c.status == "unchecked" for c in checks)}


def run(args) -> int:
    with engine(args) as eng:
        try:
            out = check_weak(eng, args.base, args.timeout)
        except RuntimeError as e:
            raise SystemExit(str(e)) from None
    res = out["functions"]
    if args.json:
        print_json({"functions": res, "unchecked": out["unchecked"]})
        return 0
    if not res:
        print("no changed functions")
    for c in res:
        print(f"{c['status']:9} {c['file']}:{c['line']}  ({len(c['tests'])} test files execute it)")
        if c["baseline_failures"]:
            print(f"          ignored {len(c['baseline_failures'])} test file(s) that already fail without the mutation")
    n = out["unchecked"]
    if n:
        print(f"{n} changed function(s) are executed but not checked by any test: coverage overstates safety here")
    return 0
