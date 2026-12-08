import re
from pathlib import Path

from ..evidence.weakcheck import changed_functions, run_checks
from ._util import engine, print_json

DEFAULT_TIMEOUT = 300       # seconds per test run (CLI and dashboard)
NAME, HELP, ORDER = "weakcheck", "find changed functions that tests execute but do not check (extreme mutation)", 35


def add_arguments(p) -> None:
    p.add_argument("--base", help="recorded commit to compare with (default: latest recorded)")
    p.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="seconds per test run")
    p.add_argument("--json", action="store_true", help="machine-readable output")


_KEYWORDS = {"if", "for", "while", "switch", "catch", "return", "else", "do", "try", "with", "elif", "match"}
_DEF = re.compile(r"\b(?:def|func|fn|function|fun|sub)\s+([A-Za-z_][\w.]*)|([A-Za-z_]\w*)\s*\([^;]*\)\s*\{")


def _name(root, file: str, start: int, end: int) -> str | None:
    """Fallback name from the definition line, for adapters without symbols (the check works on line ranges)."""
    try:
        # the first lines of the range hold the definition (decorators first); the body could match `if (x) {`
        lines = (Path(root) / file).read_text(encoding="utf-8", errors="replace").splitlines()[start - 1:min(end, start + 3)]
    except OSError:
        return None
    for line in lines:
        m = _DEF.search(line)
        name = (m.group(1) or m.group(2)) if m else None
        if name and name not in _KEYWORDS:
            return name
    return None


def _symbol(facts, file: str, start: int, end: int) -> str | None:
    """Name of the function or method the language adapter found at these lines (closest range), if any."""
    ff = facts.get(file)
    cands = [s for s in (ff.symbols if ff else []) if s[1] in ("function", "method") and s[2] <= end and s[3] >= start]
    best = min(cands, key=lambda s: abs(s[2] - start) + abs(s[3] - end), default=None)
    return best[0] if best else None


def check_weak(eng, base: str | None = None, timeout: int = DEFAULT_TIMEOUT) -> dict:
    """Extreme-mutation check of the functions changed since `base` (default: latest recorded run).
    Runs the tests that execute each function against a mutant; stores nothing. Used by the CLI and the API."""
    ch = eng.change(base)
    checks = changed_functions(ch.diff, ch.prev, ch.static_base, ch.facts_now, ch.is_source)
    run_checks(eng.root, eng.cfg.src_root, checks, ch.facts_now, timeout, eng.lang)
    base = ch.base
    res = [{"file": c.file, "line": c.start, "end": c.end, "name": _symbol(ch.facts_now, c.file, c.start, c.end) or _name(eng.root, c.file, c.start, c.end),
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
